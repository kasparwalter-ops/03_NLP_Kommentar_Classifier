"""Zero-Shot-Classifier für Kommentare der Online-Zeitung «30Sekunden».

Nutzt die Hugging-Face-Pipeline ``zero-shot-classification`` mit
``facebook/bart-large-mnli``. Das Modell wurde auf MNLI (Natural Language
Inference) trainiert: Für jedes Label wird die Hypothese «This comment is an example of <label>.»
gegen den Kommentar geprüft. Das Label mit der höchsten Entailment-Wahrscheinlichkeit
gewinnt. Es braucht kein eigenes Training.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from typing import List

import torch
from transformers import pipeline

MODEL_ID = os.getenv("MODEL_ID", "facebook/bart-large-mnli")
MODEL_DEVICE = os.getenv("MODEL_DEVICE", "cpu")
TORCH_NUM_THREADS = int(os.getenv("TORCH_NUM_THREADS", "4"))
HYPOTHESIS_TEMPLATE = os.getenv("HYPOTHESIS_TEMPLATE", "This comment is an example of {}.")

# Englische Labels, weil bart-large-mnli auf englischem MNLI trainiert wurde.
CANDIDATE_LABELS: List[str] = [
    "humorous or a joke",
    "toxic or racist",
    "praise or positive feedback",
    "criticism or complaint",
    "disagreement or counterargument",
    "neutral remark or question",
]


@dataclass(frozen=True)
class Classification:
    label: str
    score: float


class ZeroShotCommentClassifier:
    """Lädt die Pipeline einmal und klassifiziert ganze Microbatches."""

    def __init__(self) -> None:
        self._pipe = None
        self._lock = threading.Lock()
        torch.set_num_threads(max(1, TORCH_NUM_THREADS))

    @property
    def ready(self) -> bool:
        return self._pipe is not None

    def load(self) -> None:
        with self._lock:
            if self._pipe is None:
                self._pipe = pipeline(
                    "zero-shot-classification",
                    model=MODEL_ID,
                    device=MODEL_DEVICE,
                )

    def classify_batch(self, comments: List[str]) -> List[Classification]:
        """Klassifiziert alle Kommentare eines Microbatches in einem Pipeline-Aufruf.

        ``batch_size`` = Kommentare x Labels: Die Pipeline bildet pro Kommentar
        ein (Kommentar, Hypothese)-Paar je Label. So läuft der ganze Microbatch
        in einem einzigen Forward-Pass durch das Modell.
        """
        self.load()
        with self._lock, torch.inference_mode():
            outputs = self._pipe(
                comments,
                candidate_labels=CANDIDATE_LABELS,
                hypothesis_template=HYPOTHESIS_TEMPLATE,
                multi_label=False,
                batch_size=len(comments) * len(CANDIDATE_LABELS),
            )
        if isinstance(outputs, dict):  # Einzelner Kommentar -> dict statt Liste
            outputs = [outputs]
        # Ergebnisse sind nach Score absteigend sortiert: Index 0 = bestes Label.
        return [Classification(label=o["labels"][0], score=float(o["scores"][0])) for o in outputs]


classifier = ZeroShotCommentClassifier()
