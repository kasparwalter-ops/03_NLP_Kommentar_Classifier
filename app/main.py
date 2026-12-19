"""HTTP-Service: POST /classify, GET /healthz, GET /metrics."""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from prometheus_client import make_asgi_app
from typing import Annotated

from pydantic import BaseModel, StringConstraints
from starlette.routing import Route

from app import metrics
from app.batcher import BATCH_WINDOW_MS, MAX_BATCH_SIZE, QueueFullError, batcher
from app.model import CANDIDATE_LABELS, MODEL_ID, classifier

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Modell beim Start laden (erster Start: Download ~1.6 GB ins Volume hf-cache),
    # damit der erste Request nicht die Ladezeit trägt.
    await asyncio.to_thread(classifier.load)
    batcher.start()
    yield
    await batcher.stop()


app = FastAPI(title="30Sekunden Kommentar-Classifier", lifespan=lifespan)

# Prometheus-Export als ASGI-App aus prometheus_client (Hint der Aufgabenstellung).
metrics_app = make_asgi_app()
app.mount("/metrics", metrics_app)


class _MetricsWithoutSlash:
    """GET /metrics ohne Slash direkt bedienen statt 307-Redirect auf /metrics/.

    Als Klasseninstanz übergeben, damit Starlette sie als rohe ASGI-App behandelt.
    """

    async def __call__(self, scope, receive, send):
        await metrics_app(scope, receive, send)


app.router.routes.insert(0, Route("/metrics", endpoint=_MetricsWithoutSlash(), include_in_schema=False))


class ClassifyRequest(BaseModel):
    # strip_whitespace: Kommentar nur aus Leerzeichen -> 422 statt Modell-Aufruf
    comment: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ClassifyResponse(BaseModel):
    comment: str
    label: str
    score: float


@app.get("/healthz")
def healthz():
    ready = classifier.ready and batcher.running
    status = {
        "status": "ok" if ready else ("loading" if not classifier.ready else "worker stopped"),
        "model": MODEL_ID,
        "labels": CANDIDATE_LABELS,
        "batch_window_ms": BATCH_WINDOW_MS,
        "max_batch_size": MAX_BATCH_SIZE,
    }
    return JSONResponse(status, status_code=200 if ready else 503)


@app.post("/classify", response_model=ClassifyResponse)
async def classify(req: ClassifyRequest) -> ClassifyResponse:
    start = time.monotonic()
    try:
        result = await batcher.submit(req.comment)
    except QueueFullError:
        raise HTTPException(status_code=503, detail="Microbatch-Queue voll, bitte spaeter erneut versuchen")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Klassifikation fehlgeschlagen: {exc}")
    finally:
        metrics.REQUEST_DURATION.observe(time.monotonic() - start)
    return ClassifyResponse(comment=req.comment, label=result.label, score=round(result.score, 4))
