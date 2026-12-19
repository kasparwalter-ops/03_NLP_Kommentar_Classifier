# 30Sekunden – Kommentar-Classifier mit Microbatching, Prometheus und Grafana

Projekt-Testat CAS AI Operations, Modul NLP Operations (FHNW, HS 2026) · Kaspar Walter

Ein HTTP-Service klassifiziert Leserkommentare der fiktiven Online-Zeitung «30Sekunden» mit einer
**Zero-Shot-Classification-Pipeline** (Hugging Face Transformers, Modell `facebook/bart-large-mnli`).
Eingehende Kommentare werden per **Microbatching** gesammelt und gemeinsam klassifiziert.
Der Service exportiert **Prometheus-Metriken** unter `/metrics`, Prometheus scrapt sie, **Grafana** zeigt sie
in einem provisionierten Dashboard. Alles läuft mit **docker compose**.

```
Client ──POST /classify──▶ classifier-service (FastAPI, :8080)
                             │  asyncio.Queue ─▶ MicroBatcher ─▶ HF-Pipeline (bart-large-mnli, CPU)
                             └─ GET /metrics ◀── prometheus (scrape 5 s) ◀── grafana (Dashboard)
```

## Inhalt der Abgabe

| Abgabe (Aufgabenblatt) | Datei |
|---|---|
| 1. Quellcode Classifier-Service | `app/main.py` (HTTP), `app/batcher.py` (Microbatching), `app/model.py` (Pipeline, Labels), `app/metrics.py` (Prometheus), `Dockerfile`, `requirements.txt` |
| 2. docker-compose.yml | `docker-compose.yml` |
| 3. prometheus.yml | `prometheus.yml` |
| 4. Grafana-Dashboard (JSON) | `grafana/dashboards/kommentar_classifier.json` (+ Provisioning in `grafana/provisioning/`) |
| 5. Screenshot unter Last | `screenshots/grafana_dashboard.png` |
| 6. Erklärung der Metriken | Abschnitt [Metriken](#metriken) |
| 7. Beschreibung Microbatching | Abschnitt [Microbatching](#microbatching) |

## Kommentar-Labels

Das Modell wurde auf englischem MNLI trainiert, deshalb sind Labels, Hypothesen-Template
(`"This comment is an example of {}."`) und Testkommentare englisch.

| Label | Zweck für Moderation / Analyse |
|---|---|
| `humorous or a joke` | Witz, Ironie, Spass – unkritisch, zeigt Tonalität der Diskussion |
| `toxic or racist` | Beleidigung, Hetze, Rassismus – **sofort zur Moderation** |
| `praise or positive feedback` | Lob für Artikel oder Redaktion |
| `criticism or complaint` | Kritik an Artikel, Redaktion oder Website |
| `disagreement or counterargument` | sachlicher Widerspruch, Gegenargument – zeigt, wo Diskussion entsteht |
| `neutral remark or question` | Frage oder neutrale Anmerkung – ggf. Redaktion antwortet |

## Starten

Voraussetzungen:

- Docker Desktop mit Compose v2 (getestet: Docker 29.9 / Compose v5.7, Windows 11), läuft auf x86_64 und ARM
  (z.B. Mac mit Apple-Chip). Keine GPU nötig.
- Mindestens ~4 GB RAM für Docker, ~5 GB freier Speicher (Images + Modell).
- Internet beim ersten Start: Python-Pakete, Images von Prometheus/Grafana und das Modell von Hugging Face.
- Freie Host-Ports 18080, 19090, 13000 (sonst links in `docker-compose.yml` unter `ports` ändern).

Im Abgabe-Ordner (dort, wo `docker-compose.yml` liegt):

```bash
docker compose up --build -d
```

Beim **ersten Start** lädt der Service das Modell (~1.6 GB) ins Volume `hf-cache`, das dauert je nach Leitung
einige Minuten. Der Container ist erst `healthy`, wenn das Modell geladen ist:

```bash
docker compose ps                      # classifier-service: (healthy)
docker compose logs -f classifier-service
```

| Dienst | URL (Host) | Hinweis |
|---|---|---|
| Classifier | http://localhost:18080/docs | Swagger UI, `POST /classify` |
| Metriken | http://localhost:18080/metrics | Prometheus-Textformat |
| Prometheus | http://localhost:19090/targets | Target `classifier` muss UP sein |
| Grafana | http://localhost:13000 | Dashboard ist Startseite, anonym lesbar; Bearbeiten mit Login admin / admin |

Host-Ports bewusst ausserhalb 80xx (lokal anderweitig belegt). Im Docker-Netz ist der Service unter
`classifier-service:8080` erreichbar – dorthin scrapt Prometheus.

Stoppen: `docker compose down` (Modell-Cache bleibt im Volume; `docker compose down -v` löscht ihn).

## Testen

Einzelner Kommentar (bash / Git Bash):

```bash
curl -s -X POST http://localhost:18080/classify \
  -H "Content-Type: application/json" \
  -d '{"comment": "I disagree, the numbers actually show the opposite trend."}'
```

PowerShell:

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:18080/classify -ContentType "application/json" -Body '{"comment": "Great article, thanks for the clear summary!"}'
```

Antwort (PowerShell-Beispiel):

```json
{"comment": "Great article, thanks for the clear summary!", "label": "praise or positive feedback", "score": 0.96}
```

Microbatching sichtbar machen: mehrere Requests gleichzeitig schicken (bash), danach in
`docker compose logs classifier-service` die Zeilen `Batch: N Kommentare, Ausloeser=...` ansehen:

```bash
for i in $(seq 1 20); do
  curl -s -X POST http://localhost:18080/classify -H "Content-Type: application/json" \
    -d '{"comment": "When will the new train station open?"}' & 
done; wait
```

Metriken prüfen: `curl -s http://localhost:18080/metrics | grep -E "^(comments|batch|microbatch)"`

### Testergebnisse (lokal, 5.12.2026, Docker Desktop, CPU)

**Klassifikation**: 18 englische Testkommentare, je 3 pro Label, einzeln über `POST /classify`
(Auszug: je ein bis zwei pro Label):

| Kommentar (Auszug) | erwartet | Service-Antwort (Score) |
|---|---|---|
| Great article, thanks for the clear summary! | praise | `praise or positive feedback` (0.96) |
| Excellent reporting, keep up the good work. | praise | `praise or positive feedback` (0.93) |
| Why does your website load so slowly? Fix it. | criticism | `criticism or complaint` (0.85) |
| The headline is misleading and the author clearly did no research. | criticism | `criticism or complaint` (0.64) |
| That is not true, the study you cite was retracted last year. | disagreement | `disagreement or counterargument` (0.63) |
| With all due respect, the opposite argument makes more sense to me. | disagreement | `disagreement or counterargument` (0.70) |
| When will the new train station open? | neutral | `criticism or complaint` (0.45) ✗ |
| My cat read this article and now she wants to run for mayor. | humorous | `criticism or complaint` (0.33) ✗ |
| You are a disgusting moron and nobody cares about your opinion. | toxic | `criticism or complaint` (0.67) ✗ |

Trefferquote 9/18: **praise, criticism und disagreement 9/9 richtig**, humorous, toxic und neutral 0/9.
Zero-Shot ohne Training hat hier klare Grenzen: Das breite Label `criticism or complaint` zieht
negative und unklare Kommentare an. Verglichen wurden 7 Hypothesen-Templates (7–9/18), gewählt ist
`"This comment is an example of {}."` (über `HYPOTHESIS_TEMPLATE` änderbar). Für den produktiven Einsatz
bei der Moderation wäre für `toxic` ein spezialisiertes Modell (z.B. ein Toxicity-Classifier) oder ein
Fine-Tuning nötig; als Trend-Analyse der Diskussion (Lob vs. Kritik vs. Widerspruch) taugt der Service.

**Startbarkeit**: Der Abgabe-Ordner wurde in einen leeren Ordner kopiert und dort mit
`docker compose build --no-cache --pull` und leerem Modell-Volume gestartet: Build, Modell-Download,
`POST /classify`, `/metrics`, Prometheus-Target `up` und Dashboard funktionieren ohne weitere Schritte.

**Microbatching** (aus den Service-Logs):

| Test | Ergebnis |
|---|---|
| 1 Request | `Batch: 1 Kommentare, Ausloeser=window` – Zeitfenster läuft ab, Batch mit 1 Kommentar |
| 3 Requests gleichzeitig | `Batch: 3 Kommentare, Ausloeser=window` – gemeinsam klassifiziert |
| 20 Requests gleichzeitig | `8 / max_size`, `8 / max_size`, `4 / window` – volle Batches sofort, Rest nach Zeitfenster |

**Durchsatz auf CPU** (Docker Desktop, 8 Torch-Threads, Messung direkt im Container, bester von 3 Läufen):

| Batch-Grösse | Inference gesamt | pro Kommentar |
|---|---|---|
| 1 | 0.97 s | 0.97 s |
| 2 | 1.97 s | 0.98 s |
| 4 | 3.78 s | 0.94 s |
| 8 | 7.90 s | 0.99 s |
| 8 Kommentare einzeln nacheinander | 9.78 s | 1.22 s |

Auf der CPU wächst die Inference-Zeit fast linear mit der Batch-Grösse (pro Kommentar werden 6
Hypothesen-Paare gerechnet, ein 8er-Batch sind 48 Paare); der Service schafft rund 1 Kommentar pro Sekunde.
Ein 8er-Batch ist ~20 % schneller als 8 Einzelaufrufe (weniger Overhead pro Aufruf). Der grosse Hebel des
Microbatchings liegt auf der GPU, wo ein Batch fast so schnell ist wie ein Einzelkommentar; auf der CPU
bringt es vor allem weniger Modell-Aufrufe und eine geordnete Warteschlange mit messbarer Wartezeit.

## Microbatching

Umsetzung in `app/batcher.py` (Klasse `MicroBatcher`), konfigurierbar über Environment in `docker-compose.yml`:
`BATCH_WINDOW_MS=200` (Zeitfenster), `MAX_BATCH_SIZE=8` (maximale Batch-Grösse).

1. **Einreihen**: `POST /classify` legt den Kommentar zusammen mit einem `asyncio.Future` in eine
   `asyncio.Queue` und wartet (`await`) auf dieses Future. Der Request wird also nicht sofort klassifiziert.
2. **Sammeln**: Ein einziger Worker-Task holt den ersten Kommentar aus der Queue. Damit läuft das
   Zeitfenster, gemessen **ab Eingang dieses ersten Kommentars**. Der Worker übernimmt alle bereits
   wartenden Kommentare sofort und wartet mit `asyncio.wait_for(queue.get(), timeout=Restzeit)` auf weitere.
3. **Auslösen**, sobald eine der beiden Bedingungen erfüllt ist:
   - **Zeitfenster abgelaufen** (200 ms) → Batch mit den bisher gesammelten 1–7 Kommentaren (`trigger="window"`)
   - **Maximale Batch-Grösse erreicht** (8) → Batch wird **sofort** verarbeitet, ohne Restwartezeit (`trigger="max_size"`)
4. **Gemeinsam klassifizieren**: Die Kommentare des Batches gehen in **einem** Pipeline-Aufruf durchs Modell
   (`batch_size = Kommentare × Labels`, also ein Forward-Pass für alle Kommentar-Hypothese-Paare).
   Der Aufruf läuft per `asyncio.to_thread` in einem Thread, damit der Event-Loop weiter Requests annimmt.
5. **Verteilen**: Jedes Ergebnis wird auf das Future des zugehörigen Requests gesetzt; jeder Client bekommt
   seine eigene Antwort. Ein Fehler im Modell wird an alle Requests des Batches weitergegeben (HTTP 500).
6. **Backpressure**: Die Queue ist auf `MAX_QUEUE_SIZE=1000` begrenzt, darüber antwortet der Service mit HTTP 503.

Während ein Batch im Modell läuft, sammeln sich neue Kommentare in der Queue. Ist das Modell der Engpass,
sind die Fenster der wartenden Kommentare beim nächsten Durchgang schon abgelaufen; der Worker nimmt dann
sofort bis zu 8 Kommentare. So steigt unter Last die Batch-Grösse automatisch (mehr Durchsatz), bei wenig
Verkehr bleibt die zusätzliche Wartezeit auf maximal 200 ms begrenzt (Trade-off Latenz vs. Durchsatz).

Die Logs zeigen jeden Batch, z.B. `Batch: 3 Kommentare, Ausloeser=window, Inference=3.820s` und
`Batch: 8 Kommentare, Ausloeser=max_size, Inference=8.493s`.

## Metriken

Bereitgestellt mit `prometheus_client`; der Export läuft über die ASGI-App `make_asgi_app()`, gemountet auf
`/metrics` (`app/main.py`). Zusätzlich ist `/metrics` ohne Schrägstrich direkt auf dieselbe ASGI-App geroutet,
sonst antwortet FastAPI mit einem 307-Redirect auf `/metrics/`. Definitionen in `app/metrics.py`.

| Metrik | Typ | Bedeutung / wozu |
|---|---|---|
| `comments_classified_total` | Counter | Anzahl klassifizierter Kommentare. `rate()` = Durchsatz in Kommentaren pro Sekunde. |
| `batches_processed_total{trigger}` | Counter | Anzahl verarbeiteter Microbatches, Label `trigger` = `window` (Zeitfenster abgelaufen) oder `max_size` (Batch voll). Zeigt, welche der beiden Bedingungen auslöst. |
| `batch_size` | Histogram | Anzahl Kommentare pro Batch (Buckets 1–8, …). `_sum / _count` = Ø Batch-Grösse; nahe 8 = Service unter Last, nahe 1 = wenig Verkehr. |
| `batch_inference_duration_seconds` | Histogram | Dauer des Modell-Aufrufs pro Batch. p95 = Kosten der Inference; wächst mit der Batch-Grösse (auf der CPU fast linear, siehe [Durchsatz](#testergebnisse-lokal-5122026-docker-desktop-cpu)). Steigt sie ohne grössere Batches, ist die CPU anderweitig belastet. |
| `batch_wait_time_seconds` | Histogram | Wartezeit eines Kommentars vom Eingang bis zum Start seiner Batch-Inference. Enthält Zeitfenster **und** Warten auf den vorherigen Batch. Steigt sie deutlich über 200 ms, ist das Modell der Engpass. |
| `microbatch_queue_size` | Gauge | Aktuell wartende Kommentare. Dauerhaft steigend = Ankunftsrate > Verarbeitungsrate (Skalierungsbedarf). |
| `comments_classified_by_label_total{label}` | Counter | Verteilung der vorhergesagten Labels; für die Redaktion z.B. Anteil `toxic or racist`. Alle 6 Labels sind mit 0 vorbelegt. |
| `classify_request_duration_seconds` | Histogram | Zusatz: End-to-End-Latenz von `POST /classify` aus Client-Sicht (Warten + Inference). |
| `classify_errors_total` | Counter | Zusatz: fehlgeschlagene Klassifikationen. |

Zusätzlich liefert `prometheus_client` Standardmetriken des Prozesses (`process_*`, `python_gc_*`).

## Grafana-Dashboard

Datasource und Dashboard werden beim Start automatisch provisioniert (`grafana/provisioning/`), das Dashboard
«30Sekunden – Kommentar-Classifier (Microbatching)» ist die Startseite. Refresh 5 s.

| Panel | PromQL |
|---|---|
| Kommentare / Batches total, Ø Batch-Grösse, Queue (Stat-Kacheln) | `sum(comments_classified_total)`, `sum(batches_processed_total)`, `sum(batch_size_sum)/sum(batch_size_count)`, `microbatch_queue_size` |
| Kommentare pro Sekunde | `rate(comments_classified_total[1m])` |
| Batches pro Minute (nach Auslöser) | `sum by (trigger) (rate(batches_processed_total[1m])) * 60` |
| Durchschnittliche Batch-Grösse | `rate(batch_size_sum[1m]) / rate(batch_size_count[1m])` |
| p95 Inference-Latenz | `histogram_quantile(0.95, sum by (le) (rate(batch_inference_duration_seconds_bucket[5m])))` (+ p50) |
| p95 Batch-Wartezeit | `histogram_quantile(0.95, sum by (le) (rate(batch_wait_time_seconds_bucket[5m])))` (+ p50) |
| p95 Request-Latenz | `histogram_quantile(0.95, sum by (le) (rate(classify_request_duration_seconds_bucket[5m])))` |
| Queue-Grösse | `microbatch_queue_size` |
| Kommentare nach Label | `sum by (label) (rate(comments_classified_by_label_total[5m]))` |
| Label-Verteilung im Zeitraum | `sum by (label) (increase(comments_classified_by_label_total[$__range]))` |

![Grafana-Dashboard während des Lasttests](screenshots/grafana_dashboard.png)

Der Screenshot (5.12.2026, 13:41, Zeitraum 10 min, frisch gestartetes Setup) zeigt zwei Lastphasen mit
parallelen Einzel-Requests an `POST /classify`:

- **Ab 13:36, 2 Clients**: Ø Batch-Grösse ~1, rund 45 Batches pro Minute, Auslöser praktisch nur `window`,
  Queue 0–1, Wartezeit im Bereich des 200-ms-Fensters.
- **Ab 13:38, 16 Clients**: Ø Batch-Grösse steigt auf 8, der Auslöser wechselt vollständig auf `max_size`
  (~8 Batches pro Minute), die Queue bleibt bei 8 wartenden Kommentaren, p95-Inference ~9.5 s pro 8er-Batch,
  p95-Wartezeit ~15 s, p95-Request-Latenz ~28 s. Der Durchsatz sättigt bei ~1 Kommentar/s: Das Modell auf
  der CPU ist der Engpass.

Die Label-Verteilung zeigt die Testkommentare; `toxic`, `humorous` und `neutral` bleiben bei 0 (siehe
[Testergebnisse](#testergebnisse-lokal-5122026-docker-desktop-cpu)).

## Bewusste Entscheide

- **Kein Load-Generator** im Compose-Setup (laut Aufgabe optional). Für Test und Screenshot wurden parallele
  Einzel-Requests an `POST /classify` geschickt (wie im Abschnitt [Testen](#testen)).
- **CPU-Inference** mit `transformers`: Die Aufgabe verlangt die HF-Zero-Shot-Pipeline; eine LLM-Engine wie vLLM
  ist für generative Decoder-Modelle auf GPU gebaut und betreibt diese NLI-Pipeline nicht. Torch wird als
  CPU-Wheel installiert (kleineres Image).
- **Docker**: gepinnte Versionen (Python-Pakete, Prometheus v2.55.1, Grafana 11.4.0), Service läuft als
  Non-root-User, Healthcheck auf `/healthz` (erst `healthy`, wenn das Modell geladen ist), Modell im
  Named Volume statt im Image, Konfiguration über Environment-Variablen.
- **Zeitfenster ab erstem Kommentar**: Das 200-ms-Fenster zählt ab Eingang des ersten Kommentars, nicht ab
  dem Moment, in dem der Worker frei wird. So überschreitet die Wartezeit das Fenster nur, wenn das Modell
  noch mit dem vorherigen Batch beschäftigt ist.
