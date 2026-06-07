# Phase 4 — Jobs, Init Containers, Full App Deploy

## Problem Statement

After Phase 3, the infrastructure runs (Postgres, Redis, MinIO). But the API is still crashing:

1. `alembic upgrade head` has never run — the database schema doesn't exist
2. Workers (parser, summarizer, vectorizer) aren't deployed
3. The API might start before Postgres is fully ready — race condition

In Docker Compose this was handled by `depends_on: condition: service_healthy`. Kubernetes has no `depends_on`.

**The goal of this phase:** Deploy the full Papyrus stack, solve startup ordering with `initContainers`, and run database migrations exactly once via a Kubernetes `Job`.

---

## Concepts Introduced

### 1. Kubernetes Job

A `Job` runs a Pod to **completion** — it keeps retrying until the container exits with code 0.

Used for: one-off tasks that must complete before ongoing services start.

```mermaid
graph TD
    Job["📋 Job: papyrus-migrate\nbackoffLimit: 4"]
    P1["🟦 Pod attempt 1\nalembic upgrade head\nExits 0 ✅"]
    P2["🟦 Pod attempt 1\nalembic upgrade head\nExits 1 ❌"]
    P3["🟦 Pod attempt 2\nalembic upgrade head\nExits 0 ✅"]

    Job -->|"creates"| P1
    Job -->|"if fails"| P2
    P2 -->|"retry"| P3
    P1 -->|"Job Complete"| Job
```

Key difference from a Deployment:
- **Deployment:** Pod must stay running forever
- **Job:** Pod must run once and exit successfully

```yaml
spec:
  backoffLimit: 4       # retry up to 4 times
  template:
    spec:
      restartPolicy: OnFailure    # NOT "Always" — Job pods don't restart in a loop
```

---

### 2. Init Containers

An `initContainer` runs **before** the main container starts. The main container only starts when ALL initContainers have exited successfully.

```mermaid
sequenceDiagram
    participant K8s as Kubernetes
    participant IC1 as initContainer: wait-for-postgres
    participant IC2 as initContainer: wait-for-redis
    participant Main as Container: api (uvicorn)

    K8s->>IC1: start
    IC1->>IC1: nc -z postgres 5432 (retry until open)
    IC1-->>K8s: exits 0 ✅
    K8s->>IC2: start
    IC2->>IC2: nc -z redis 6379 (retry until open)
    IC2-->>K8s: exits 0 ✅
    K8s->>Main: start uvicorn
    Note over Main: postgres and redis are guaranteed up
```

This replaces `depends_on: condition: service_healthy` from Docker Compose:

| Docker Compose | Kubernetes |
|---|---|
| `depends_on: postgres: condition: service_healthy` | `initContainer` with `nc -z postgres 5432` |
| `depends_on: migrate: condition: service_completed_successfully` | Apply Job before Deployment; Job completes first |

---

### 3. Init Container Pattern — Wait for Dependency

```yaml
initContainers:
  - name: wait-for-postgres
    image: busybox:1.36       # tiny image with networking tools
    command:
      - sh
      - -c
      - until nc -z postgres 5432; do sleep 2; done
```

`nc -z` (netcat zero-I/O) just checks if TCP port is open — it doesn't authenticate. Returns 0 when reachable, 1 otherwise. The shell loop retries every 2 seconds until postgres accepts connections.

---

### 4. Full Deployment Order

```mermaid
graph TD
    CM["ConfigMap + Secret\n(Phase 2)"]
    PG["postgres StatefulSet\n(Phase 3)"]
    RD["redis StatefulSet\n(Phase 3)"]
    MN["minio StatefulSet\n(Phase 3)"]
    MIG["Job: papyrus-migrate\n(this phase)"]
    API["Deployment: papyrus-api\n(this phase)"]
    PAR["Deployment: papyrus-parser\n(this phase)"]
    SUM["Deployment: papyrus-summarizer\n(this phase)"]
    VEC["Deployment: papyrus-vectorizer\n(this phase)"]
    DASH["Deployment: papyrus-dashboard\n(this phase)"]

    CM --> PG
    CM --> RD
    CM --> MN
    PG --> MIG
    MIG --> API
    RD --> API
    MN --> API
    API --> PAR
    API --> SUM
    API --> VEC
    API --> DASH
```

In practice, Kubernetes doesn't enforce this ordering automatically — that's what initContainers do. The migrate Job waits for postgres before running. The API waits for postgres + redis + minio via initContainers.

---

### 5. Resource Requests and Limits

Every container should declare `resources`:

```yaml
resources:
  requests:              # minimum guaranteed allocation
    cpu: "100m"          # 100 millicores = 0.1 CPU
    memory: "256Mi"
  limits:                # maximum allowed — process killed if exceeded
    cpu: "500m"
    memory: "512Mi"
```

**Why this matters:**
- `requests` → used by the scheduler to decide which node has room
- `limits` → enforced by the kernel; memory limit breach → OOMKilled

For Papyrus workers, the parser needs more memory (PyMuPDF loads entire PDFs) than the summarizer/vectorizer.

---

## Files

```
k8s/phase-4/
├── migrate-job.yaml          ← alembic upgrade head
├── api-deployment.yaml       ← API + Service (with initContainers + resources)
├── parser-deployment.yaml
├── summarizer-deployment.yaml
├── vectorizer-deployment.yaml
└── dashboard-deployment.yaml ← Streamlit + NodePort Service
```

---

## Apply — Full Stack Sequence

```bash
# 1. Infrastructure (Phase 2 + 3 — if not already applied)
kubectl apply -f k8s/phase-2/
kubectl apply -f k8s/phase-3/

# Wait for StatefulSets to be ready
kubectl wait --for=condition=ready pod/postgres-0 --timeout=60s
kubectl wait --for=condition=ready pod/redis-0 --timeout=60s
kubectl wait --for=condition=ready pod/minio-0 --timeout=60s

# 2. Run migrations
kubectl apply -f k8s/phase-4/migrate-job.yaml

# Wait for Job to complete
kubectl wait --for=condition=complete job/papyrus-migrate --timeout=120s

# Check logs if it fails
kubectl logs job/papyrus-migrate

# 3. Deploy all app services
kubectl apply -f k8s/phase-4/api-deployment.yaml
kubectl apply -f k8s/phase-4/parser-deployment.yaml
kubectl apply -f k8s/phase-4/summarizer-deployment.yaml
kubectl apply -f k8s/phase-4/vectorizer-deployment.yaml
kubectl apply -f k8s/phase-4/dashboard-deployment.yaml

# 4. Watch everything come up
kubectl get pods -w
```

---

## Verify the Full Stack

```bash
# API health check
curl $(minikube service papyrus-api-svc --url)/health
# → {"status":"ok","postgres":true,"redis":true,"minio":true}

# Upload a test PDF
curl -X POST $(minikube service papyrus-api-svc --url)/upload \
  -F "files=@test.pdf"

# Watch document status change
watch -n2 "kubectl exec -it postgres-0 -- psql -U papyrus -c 'SELECT id, status FROM documents;'"

# Dashboard
minikube service papyrus-dashboard-svc --url
```

---

## Debugging Init Containers

```bash
# If a pod is stuck in "Init:0/2", check the initContainer logs
kubectl describe pod <pod-name>         # shows Events + init container status
kubectl logs <pod-name> -c wait-for-postgres   # logs from specific initContainer

# Common issue: postgres not ready → initContainer keeps looping
# Fix: ensure postgres-0 pod is Running and Ready before applying workers
kubectl get pods | grep postgres
```

---

## What Is NOT Solved Yet

| Problem | Solved in |
|---|---|
| Workers scale only by editing replicas manually | Phase 5 — HPA + KEDA |
| All services accessible via separate NodePorts | Phase 6 — Ingress |
| Everything in the default namespace | Phase 7 — Namespaces + RBAC |

---

## Summary

| Concept | What it did for Papyrus |
|---|---|
| **Job** | Ran alembic migrations exactly once, retried on failure |
| **initContainers** | Replaced `depends_on` — blocked worker startup until dependencies ready |
| **Resource requests** | Guaranteed scheduler places parser on nodes with enough memory |
| **Resource limits** | Prevented one runaway worker from OOMKilling the entire node |
| **restartPolicy: OnFailure** | Job retries on crash but doesn't restart forever like a Deployment |
