"""Prometheus-Metriken des Classifier-Services (prometheus_client)."""

from prometheus_client import Counter, Gauge, Histogram

from app.model import CANDIDATE_LABELS

COMMENTS_CLASSIFIED = Counter(
    "comments_classified_total",
    "Anzahl klassifizierter Kommentare",
)

BATCHES_PROCESSED = Counter(
    "batches_processed_total",
    "Anzahl verarbeiteter Microbatches, nach Ausloeser (window = Zeitfenster abgelaufen, max_size = Batch voll)",
    ["trigger"],
)

BATCH_SIZE = Histogram(
    "batch_size",
    "Groesse der verarbeiteten Microbatches (Anzahl Kommentare)",
    buckets=(1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 32),
)

BATCH_INFERENCE_DURATION = Histogram(
    "batch_inference_duration_seconds",
    "Dauer der Modell-Inference pro Microbatch",
    buckets=(0.05, 0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 5, 7.5, 10, 15, 30, 60),
)

BATCH_WAIT_TIME = Histogram(
    "batch_wait_time_seconds",
    "Wartezeit eines Kommentars vom Eingang bis zum Start der Batch-Inference",
    buckets=(0.01, 0.05, 0.1, 0.15, 0.2, 0.25, 0.5, 1, 2, 5, 10, 20, 30, 60),
)

QUEUE_SIZE = Gauge(
    "microbatch_queue_size",
    "Aktuelle Anzahl Kommentare, die auf ihren Microbatch warten",
)

COMMENTS_BY_LABEL = Counter(
    "comments_classified_by_label_total",
    "Verteilung der vorhergesagten Labels",
    ["label"],
)

REQUEST_DURATION = Histogram(
    "classify_request_duration_seconds",
    "End-to-End-Dauer eines POST /classify (Warten + Inference)",
    buckets=(0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 5, 7.5, 10, 15, 30, 60),
)

CLASSIFY_ERRORS = Counter(
    "classify_errors_total",
    "Fehlgeschlagene Klassifikationen",
)

# Alle Label- und Trigger-Zeitreihen mit 0 vorbelegen, damit sie in Prometheus
# und Grafana von Anfang an existieren (rate() braucht einen Startwert).
for _label in CANDIDATE_LABELS:
    COMMENTS_BY_LABEL.labels(label=_label)
for _trigger in ("window", "max_size"):
    BATCHES_PROCESSED.labels(trigger=_trigger)
