# Phase 5 — Scaling Workers with HPA and KEDA

## Problem Statement

In Phase 4, every worker has `replicas: 1` hardcoded. When a user uploads 100 PDFs, the single parser pod processes them one-by-one. The `docs:parse` Redis stream fills up, lag grows, and documents sit waiting.

**The problem:** The number of replicas is static — a human has to edit the YAML and run `kubectl apply` to scale. There's no awareness of actual queue depth.

**The goal of this phase:**
1. Scale the API automatically based on CPU (HorizontalPodAutoscaler)
2. Scale parser/summarizer/vectorizer based on **Redis stream lag** — the actual queue depth (KEDA)

---

## Concepts Introduced

### 1. HorizontalPodAutoscaler (HPA)

HPA watches a metric (CPU, memory) and automatically adjusts `spec.replicas` on a Deployment.

```mermaid
graph TD
    HPA["📈 HPA: papyrus-api-hpa\nmin: 2, max: 10\ntarget CPU: 60%"]
    MS["📊 Metrics Server\nreports CPU per pod"]
    D["📋 Deployment: papyrus-api\nreplicas: 2"]
    P1["🟦 Pod 1\nCPU: 80%"]
    P2["🟦 Pod 2\nCPU: 85%"]
    P3["🟦 Pod 3 (new)\nCPU: 30%"]

    MS -->|"avg CPU = 82% > 60%"| HPA
    HPA -->|"scale up to 3"| D
    D --> P1
    D --> P2
    D --> P3
```

**Requirement:** The pod must have a `resources.requests.cpu` set — HPA can't calculate utilisation percentage without a baseline.

---

### 2. KEDA — Kubernetes Event Driven Autoscaler

HPA only scales on CPU/memory. KEDA scales on **external event sources** — queue length, Redis stream lag, Kafka consumer lag, etc.

For Papyrus, this is exactly right: workers should scale based on how many messages are waiting in the Redis stream, not how busy the CPU is.

```mermaid
graph TD
    KEDA["⚡ KEDA Operator"]
    RS["📡 Redis Stream: docs:parse\nlag: 47 messages"]
    SO["📋 ScaledObject: papyrus-parser-scaler\nlagCount: 5 (scale 1 per 5 messages)"]
    D["📋 Deployment: papyrus-parser"]
    P1["🟦 Parser Pod 1"]
    P2["🟦 Parser Pod 2"]
    P3["🟦 Parser Pod 3"]
    IDLE["(scale to 0 when lag = 0)"]

    RS -->|"lag = 47"| KEDA
    KEDA -->|"47/5 = ~9 replicas needed"| SO
    SO -->|"sets replicas: 9"| D
    D --> P1
    D --> P2
    D --> P3

    RS2["📡 Redis Stream: docs:parse\nlag: 0"] -->|"lag = 0"| KEDA
    KEDA -->|"scale to minReplicaCount: 0"| IDLE
```

---

### 3. Scale to Zero

KEDA supports `minReplicaCount: 0` — workers are completely removed when idle. In production ML pipelines, this cuts costs dramatically: no documents uploading = no workers running.

```
lag = 0  →  0 parser pods (no cost)
lag = 1  →  1 parser pod (wakes up in ~30s)
lag = 50 →  10 parser pods (burst)
lag = 0  →  cooldown 30s → 0 pods again
```

HPA cannot scale to zero — minimum is always 1. KEDA can.

---

### 4. ScaledObject — KEDA's Resource

`ScaledObject` is a custom resource (CRD) installed by KEDA. It links a Deployment to a trigger:

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
spec:
  scaleTargetRef:
    name: papyrus-parser       # which Deployment to scale
  minReplicaCount: 0           # scale to zero when idle
  maxReplicaCount: 10
  cooldownPeriod: 30           # seconds before scaling down
  triggers:
    - type: redis-streams
      metadata:
        address: redis:6379
        stream: docs:parse
        consumerGroup: parser-workers
        lagCount: "5"          # scale up by 1 per 5 messages of lag
```

---

### 5. Why KEDA is Perfect for Papyrus

Papyrus already uses Redis Streams for work distribution. KEDA has a native Redis Streams scaler. The architecture already does the right thing — KEDA just reads the same lag metric that `XPENDING` reports.

```mermaid
graph LR
    Upload["User uploads\n100 PDFs"]
    API["FastAPI\npublishes 100 msgs\nto docs:parse"]
    Stream["Redis Stream\ndocs:parse\nlag: 100"]
    KEDA["KEDA reads lag\n→ scales parser\nto 10 replicas"]
    Parsers["10 Parser Pods\nprocess in parallel"]
    Done["lag: 0\nKEDA scales back to 0"]

    Upload --> API --> Stream --> KEDA --> Parsers --> Done
```

---

## Files

```
k8s/phase-5/
├── hpa-api.yaml              ← HPA for the API (CPU-based)
├── keda-scaledobjects.yaml   ← ScaledObjects for parser, summarizer, vectorizer
└── keda-install.sh           ← Install KEDA via Helm
```

---

## Setup — Install KEDA

```bash
# Install KEDA (once per cluster)
chmod +x k8s/phase-5/keda-install.sh
./k8s/phase-5/keda-install.sh

# Verify KEDA is running
kubectl get pods -n keda
kubectl get crds | grep keda
```

---

## Apply

```bash
# Enable metrics-server in minikube (required for HPA)
minikube addons enable metrics-server

# Apply HPA for the API
kubectl apply -f k8s/phase-5/hpa-api.yaml

# Apply KEDA ScaledObjects for workers
kubectl apply -f k8s/phase-5/keda-scaledobjects.yaml

# Check HPA status
kubectl get hpa

# Check ScaledObjects
kubectl get scaledobjects
kubectl get scaledjobs
```

---

## Hands-on: Watch KEDA Scale

**Terminal 1** — watch pods:
```bash
kubectl get pods -l app=papyrus-parser -w
```

**Terminal 2** — upload many PDFs:
```bash
for i in $(seq 1 20); do
  curl -s -X POST $(minikube service papyrus-api-svc --url)/upload \
    -F "files=@test.pdf" > /dev/null
done
```

**Expected output in Terminal 1:**
```
NAME                              READY   STATUS
papyrus-parser-abc123             0/1     Pending   ← KEDA woke it up
papyrus-parser-abc123             1/1     Running
papyrus-parser-def456             1/1     Running   ← scaled to 4
papyrus-parser-ghi789             1/1     Running
papyrus-parser-jkl012             1/1     Running
... (lag drains) ...
papyrus-parser-def456             1/1     Terminating  ← cooldown expired
papyrus-parser-ghi789             1/1     Terminating
```

---

## What Is NOT Solved Yet

| Problem | Solved in |
|---|---|
| Still using NodePort — one port per service | Phase 6 — Ingress |
| All in default namespace | Phase 7 — RBAC |
| No unified deploy command | Phase 8 — Helm |

---

## Summary

| Concept | What it did for Papyrus |
|---|---|
| **HPA** | Scaled API replicas when CPU > 60% under request load |
| **KEDA** | Scaled workers based on Redis stream lag — the real work metric |
| **Scale to zero** | Workers consume no resources when no documents are queued |
| **ScaledObject** | Connected KEDA to the Redis Streams Papyrus already used |
| **cooldownPeriod** | Prevented thrashing — waited 30s before scaling down |
