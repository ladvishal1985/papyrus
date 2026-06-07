# Phase 9 — Observability (Prometheus + Grafana)

## Problem Statement

After Phase 8, the full Papyrus stack deploys with one Helm command. But when something goes wrong, you're running `kubectl logs` and `kubectl describe` manually, with no historical data, no alerts, no dashboards.

**The problems:**
1. No visibility into Redis stream lag over time — you can't tell if the parser is keeping up
2. No alerting when a pod OOMKills repeatedly
3. No CPU/memory trend data to inform resource request sizing
4. The Streamlit dashboard only shows document status — not infrastructure health

**The goal of this phase:** Install the kube-prometheus-stack (Prometheus + Grafana + Alertmanager) and expose a `/metrics` endpoint from the FastAPI app, so you can see document throughput, stream lag, and pod health in real time.

---

## Concepts Introduced

### 1. The Prometheus Stack

```mermaid
graph TD
    Prom["📊 Prometheus\nScrapes metrics every 15s\nStores time-series data"]
    Grafana["📈 Grafana\nDashboards and visualisation"]
    Alert["🔔 Alertmanager\nRoutes alerts to Slack/PagerDuty"]
    KSM["kube-state-metrics\nExposes Deployment/Pod/PVC state as metrics"]
    NE["node-exporter\nExposes CPU/memory/disk per node"]
    APP["Papyrus FastAPI\n/metrics endpoint"]
    SM["ServiceMonitor\ntells Prometheus about /metrics"]

    APP -->|"scraped via"| SM
    SM --> Prom
    KSM --> Prom
    NE --> Prom
    Prom --> Grafana
    Prom --> Alert
```

**kube-prometheus-stack** installs all of this with one Helm command.

---

### 2. Metrics Endpoint in FastAPI

Add `prometheus-fastapi-instrumentator` to the API:

```python
# In api/main.py
from prometheus_fastapi_instrumentator import Instrumentator

@asynccontextmanager
async def lifespan(app):
    Instrumentator().instrument(app).expose(app)  # adds /metrics endpoint
    yield
```

This exposes at `http://papyrus-api-svc:8000/metrics`:
```
# HTTP request count by endpoint and status code
http_requests_total{method="POST",handler="/upload",status="201"} 47

# HTTP request latency histogram
http_request_duration_seconds_bucket{handler="/upload",le="0.1"} 12

# Active connections
http_requests_in_progress{method="GET",handler="/documents"} 2
```

---

### 3. ServiceMonitor

Prometheus doesn't know about your app by default. A `ServiceMonitor` (a CRD from the kube-prometheus-stack) tells Prometheus to scrape a specific Service:

```mermaid
graph LR
    SM["ServiceMonitor\nselects: app=papyrus-api\npath: /metrics\ninterval: 15s"]
    Prom["Prometheus Operator\nwatches ServiceMonitors"]
    APP["papyrus-api-svc:8000/metrics"]

    SM -->|"discovered by"| Prom
    Prom -->|"scrapes every 15s"| APP
```

---

### 4. Key Metrics to Watch for Papyrus

| Metric | Source | What to alert on |
|---|---|---|
| `http_requests_total{handler="/upload"}` | FastAPI | Upload rate (documents/min) |
| `http_requests_total{status=~"5.."}` | FastAPI | 5xx error rate > 1% |
| `redis_stream_lag` (custom) | Papyrus app | Lag > 100 for > 5 min |
| `kube_pod_container_status_restarts_total` | kube-state-metrics | Any pod restarting > 3 times/hour |
| `container_memory_usage_bytes` | node-exporter | Parser memory > 800Mi |
| `kube_deployment_spec_replicas` | kube-state-metrics | Replicas differ from desired |

---

### 5. Custom Application Metric (Redis Lag)

Add a custom Prometheus gauge to expose stream lag:

```python
# In workers/stream_consumer.py or api/metrics.py
from prometheus_client import Gauge

STREAM_LAG = Gauge(
    "papyrus_stream_lag",
    "Number of unprocessed messages in Redis stream",
    ["stream", "consumer_group"]
)

# Call periodically:
STREAM_LAG.labels(stream="docs:parse", consumer_group="parser-workers").set(lag)
```

This creates a metric like:
```
papyrus_stream_lag{stream="docs:parse",consumer_group="parser-workers"} 12
```

KEDA already reads this lag to scale workers. Prometheus now records it historically.

---

## Files

```
k8s/phase-9/
├── prometheus-install.sh    ← helm install kube-prometheus-stack
├── servicemonitor.yaml      ← tells Prometheus to scrape the API
└── grafana-dashboard.json   ← import this into Grafana (see below)
```

---

## Setup

```bash
# Install the full Prometheus stack (takes ~2 minutes)
chmod +x k8s/phase-9/prometheus-install.sh
./k8s/phase-9/prometheus-install.sh

# Apply the ServiceMonitor (Prometheus must be running first)
kubectl apply -f k8s/phase-9/servicemonitor.yaml

# Access Grafana
kubectl port-forward svc/kube-prometheus-stack-grafana 3000:80 -n monitoring
# Open: http://localhost:3000  (admin / admin)

# Access Prometheus directly (useful for debugging queries)
kubectl port-forward svc/kube-prometheus-stack-prometheus 9090:9090 -n monitoring
# Open: http://localhost:9090
```

---

## Useful Prometheus Queries (PromQL)

```promql
# Documents uploaded per minute (rate over last 5 min)
rate(http_requests_total{handler="/upload", status="201"}[5m]) * 60

# API error rate (5xx per minute)
rate(http_requests_total{status=~"5.."}[5m]) * 60

# p99 upload latency
histogram_quantile(0.99, rate(http_request_duration_seconds_bucket{handler="/upload"}[5m]))

# Parser pod memory usage
container_memory_usage_bytes{pod=~"papyrus-parser.*"}

# Pod restart count
increase(kube_pod_container_status_restarts_total{namespace="papyrus"}[1h])
```

---

## What Is NOT Solved Yet

| Problem | Solved in |
|---|---|
| Deploys still require git + kubectl | Phase 10 — ArgoCD |
| No network-level traffic enforcement | Phase 11 — NetworkPolicy |
| Secrets still not encrypted | Phase 11 — Sealed Secrets |

---

## Summary

| Concept | What it did for Papyrus |
|---|---|
| **Prometheus** | Scraped and stored metrics from the API and the cluster |
| **ServiceMonitor** | Told Prometheus to scrape `papyrus-api-svc:8000/metrics` |
| **Grafana** | Visualised document throughput, stream lag, pod restarts |
| **kube-state-metrics** | Exposed Deployment/Pod state as queryable metrics |
| **Custom metric** | Exposed Redis stream lag as a Prometheus gauge |
| **PromQL** | Queried historical metrics to find latency regressions |
