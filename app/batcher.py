"""Microbatching für den Classifier.

Ablauf:
1. Jeder Request legt seinen Kommentar mit einem Future in eine asyncio.Queue und wartet.
2. Ein einzelner Worker-Task nimmt den ersten Kommentar aus der Queue. Damit startet
   das Batch-Zeitfenster (gemessen ab Eingang dieses ersten Kommentars).
3. Der Worker sammelt weitere Kommentare, bis entweder
   a) das Zeitfenster abgelaufen ist (BATCH_WINDOW_MS, Default 200 ms) oder
   b) die maximale Batch-Grösse erreicht ist (MAX_BATCH_SIZE, Default 8).
   Bei b) wird sofort klassifiziert, ohne auf das Fenster zu warten.
4. Der ganze Batch geht in einem Pipeline-Aufruf durchs Modell (in einem Thread,
   damit der Event-Loop weiter Requests annimmt).
5. Jedes Ergebnis wird auf das Future des passenden Requests gesetzt.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import List, Optional

from app import metrics
from app.model import Classification, classifier

BATCH_WINDOW_MS = int(os.getenv("BATCH_WINDOW_MS", "200"))
MAX_BATCH_SIZE = int(os.getenv("MAX_BATCH_SIZE", "8"))
MAX_QUEUE_SIZE = int(os.getenv("MAX_QUEUE_SIZE", "1000"))

log = logging.getLogger("microbatcher")


class QueueFullError(Exception):
    """Die Warteschlange ist voll (Backpressure -> HTTP 503)."""


@dataclass
class BatchItem:
    comment: str
    future: asyncio.Future
    enqueued_at: float = field(default_factory=time.monotonic)


class MicroBatcher:
    def __init__(self, window_ms: int = BATCH_WINDOW_MS, max_batch_size: int = MAX_BATCH_SIZE) -> None:
        self.window_s = window_ms / 1000
        self.max_batch_size = max_batch_size
        self.queue: asyncio.Queue[BatchItem] = asyncio.Queue(maxsize=MAX_QUEUE_SIZE)
        self._worker: Optional[asyncio.Task] = None

    @property
    def running(self) -> bool:
        """False, wenn der Worker nie gestartet wurde oder unerwartet beendet ist (-> /healthz 503)."""
        return self._worker is not None and not self._worker.done()

    def start(self) -> None:
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._run(), name="microbatch-worker")

    async def stop(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            try:
                await self._worker
            except asyncio.CancelledError:
                pass

    async def submit(self, comment: str) -> Classification:
        """Kommentar einreihen und warten, bis sein Microbatch klassifiziert ist."""
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        try:
            self.queue.put_nowait(BatchItem(comment=comment, future=future))
        except asyncio.QueueFull as exc:
            raise QueueFullError from exc
        metrics.QUEUE_SIZE.inc()
        return await future

    async def _collect(self, first: BatchItem) -> tuple[List[BatchItem], str]:
        """Sammelt bis Zeitfenster abgelaufen oder Batch voll. Gibt Batch und Auslöser zurück."""
        batch = [first]
        deadline = first.enqueued_at + self.window_s
        while len(batch) < self.max_batch_size:
            # Bereits wartende Kommentare sofort übernehmen (z.B. während der
            # vorherige Batch noch im Modell war, ist die Queue schon gefüllt).
            try:
                batch.append(self.queue.get_nowait())
                continue
            except asyncio.QueueEmpty:
                pass
            timeout = deadline - time.monotonic()
            if timeout <= 0:
                break
            try:
                batch.append(await asyncio.wait_for(self.queue.get(), timeout=timeout))
            except asyncio.TimeoutError:
                break
        trigger = "max_size" if len(batch) >= self.max_batch_size else "window"
        return batch, trigger

    async def _run(self) -> None:
        while True:
            first = await self.queue.get()
            batch, trigger = await self._collect(first)

            started = time.monotonic()
            metrics.QUEUE_SIZE.dec(len(batch))
            for item in batch:
                metrics.BATCH_WAIT_TIME.observe(started - item.enqueued_at)

            try:
                results = await asyncio.to_thread(
                    classifier.classify_batch, [item.comment for item in batch]
                )
            except Exception as exc:  # Fehler an alle wartenden Requests weitergeben
                log.exception("Batch-Inference fehlgeschlagen")
                metrics.CLASSIFY_ERRORS.inc(len(batch))
                for item in batch:
                    if not item.future.done():
                        item.future.set_exception(exc)
                continue

            duration = time.monotonic() - started
            metrics.BATCH_INFERENCE_DURATION.observe(duration)
            metrics.BATCH_SIZE.observe(len(batch))
            metrics.BATCHES_PROCESSED.labels(trigger=trigger).inc()
            metrics.COMMENTS_CLASSIFIED.inc(len(batch))
            for item, result in zip(batch, results):
                metrics.COMMENTS_BY_LABEL.labels(label=result.label).inc()
                if not item.future.done():
                    item.future.set_result(result)

            log.info(
                "Batch: %d Kommentare, Ausloeser=%s, Inference=%.3fs",
                len(batch), trigger, duration,
            )


batcher = MicroBatcher()
