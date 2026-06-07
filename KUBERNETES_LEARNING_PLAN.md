# Kubernetes Learning Plan — Papyrus Stack

Each phase is a self-contained chat session. By the end you will have
transformed the entire Docker Compose project into a production-grade
Kubernetes deployment — learning every major concept hands-on.

---

## Current Stack (Docker Compose)

```
docker-compose.yml
├── postgres          → StatefulSet + PVC
├── redis             → StatefulSet + PVC
├── minio             → StatefulSet + PVC  (or MinIO Operator)
├── migrate           → Kubernetes Job
├── api               → Deployment + Service
├── parser            → Deployment (scaled by queue depth)
├── summarizer        → Deployment (scaled by queue depth)
├── vectorizer        → Deployment (scaled by queue depth)
├── dashboard         → Deployment + Service
├── adminer           → Deployment + Service
└── redisinsight      → Deployment + Service
```

**Already have:** minikube running locally — no setup needed in Phase 1.

---

## Docker Compose → Kubernetes Mapping

| Docker Compose concept     | Kubernetes equivalent                        |
|----------------------------|----------------------------------------------|
| `image:`                   | `spec.containers[].image`                    |
| `build: .`                 | Build + push to registry; reference by tag   |
| `environment:`             | `ConfigMap` / `Secret`                       |
| `ports:`                   | `Service` (ClusterIP / NodePort / LB)        |
| `volumes:`                 | `PersistentVolume` + `PersistentVolumeClaim` |
| `depends_on: healthy`      | `initContainers` + readiness probes          |
| `healthcheck:`             | `livenessProbe` + `readinessProbe`           |
| `restart: always`          | `Deployment` restartPolicy                   |
| `deploy.replicas:`         | `spec.replicas`                              |
| `networks:` (implicit)     | Namespace DNS (`service.namespace.svc`)      |
| One-shot service (migrate) | `Job`                                        |

---

## Phase 1 — kubectl Basics + First Deployment

**Concepts:** Pod, Deployment, ReplicaSet, Service (ClusterIP, NodePort), kubectl

**What you build:**
- Deploy the Papyrus `api` as a Deployment with 2 replicas
- Expose it with a NodePort Service
- Access it from the browser via minikube

**Key kubectl commands learned:**
```bash
kubectl apply -f
kubectl get pods / deployments / services
kubectl describe pod <name>
kubectl logs <pod> -f
kubectl exec -it <pod> -- bash
kubectl port-forward svc/api 8000:8000
kubectl delete -f
```

**Files created:**
```
k8s/
└── phase-1/
    ├── api-deployment.yaml
    └── api-service.yaml
```

**Why this component:** The API is stateless — perfect first Deployment.
No volumes, no secrets, just a pod running uvicorn.

---

## Phase 2 — ConfigMaps and Secrets

**Concepts:** ConfigMap, Secret, env vars vs volume mounts, base64 encoding

**What you build:**
- Extract all `x-common-env` from docker-compose into a ConfigMap
- Move passwords (`POSTGRES_PASSWORD`, `MINIO_SECRET_KEY`, `MINIO_ACCESS_KEY`)
  into a Secret
- Update the API Deployment to consume them
- Never hardcode credentials in a manifest again

**Before (docker-compose):**
```yaml
environment:
  POSTGRES_HOST: postgres
  POSTGRES_PASSWORD: papyrus   # plaintext — bad
```

**After (Kubernetes):**
```yaml
envFrom:
  - configMapRef:
      name: papyrus-config
  - secretRef:
      name: papyrus-secrets
```

**Files created:**
```
k8s/phase-2/
├── configmap.yaml
└── secret.yaml
```

**Key insight:** Secrets are base64-encoded, not encrypted by default.
Learn why that matters and how to use Sealed Secrets or Vault later.

---

## Phase 3 — Persistent Storage (PV, PVC, StatefulSets)

**Concepts:** PersistentVolume, PersistentVolumeClaim, StorageClass,
StatefulSet, headless Service, stable pod identity

**What you build:**
- Deploy PostgreSQL as a StatefulSet with a PVC (data survives pod restarts)
- Deploy Redis as a StatefulSet with a PVC
- Deploy MinIO as a StatefulSet with a PVC
- Understand why StatefulSet is used instead of Deployment for these

**Key difference — Deployment vs StatefulSet:**

| | Deployment | StatefulSet |
|---|---|---|
| Pod names | `api-7f4b-xyz` (random) | `postgres-0`, `postgres-1` (stable) |
| Storage | Shared or ephemeral | Each pod gets its own PVC |
| Restart order | Any order | Ordered (0 → 1 → 2) |
| Use for | Stateless apps | Databases, queues |

**Files created:**
```
k8s/phase-3/
├── postgres-statefulset.yaml
├── postgres-service.yaml
├── redis-statefulset.yaml
├── redis-service.yaml
├── minio-statefulset.yaml
└── minio-service.yaml
```

---

## Phase 4 — Jobs, Init Containers, Full App Deploy

**Concepts:** Job, initContainers, pod lifecycle, multi-container patterns,
readiness vs liveness probes

**What you build:**
- Kubernetes `Job` for `alembic upgrade head` (replaces the `migrate` service)
- `initContainers` on each worker to wait for postgres + redis to be ready
  (replaces `depends_on: condition: service_healthy`)
- Deploy all workers (parser, summarizer, vectorizer) and dashboard
- Wire liveness + readiness probes for the API

**Job pattern (migrate):**
```yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: papyrus-migrate
spec:
  template:
    spec:
      restartPolicy: OnFailure
      containers:
        - name: migrate
          image: papyrus:latest
          command: ["alembic", "upgrade", "head"]
```

**Init container pattern (worker waits for redis):**
```yaml
initContainers:
  - name: wait-for-redis
    image: busybox
    command: ['sh', '-c', 'until nc -z redis 6379; do sleep 2; done']
```

**Files created:**
```
k8s/phase-4/
├── migrate-job.yaml
├── parser-deployment.yaml
├── summarizer-deployment.yaml
├── vectorizer-deployment.yaml
└── dashboard-deployment.yaml
```

---

## Phase 5 — Scaling Workers with KEDA

**Concepts:** HorizontalPodAutoscaler (HPA), resource requests/limits,
KEDA (Kubernetes Event Driven Autoscaler), custom metrics

**What you build:**
- Set CPU/memory `requests` and `limits` on every container
- HPA on the API (scale on CPU)
- KEDA ScaledObject on parser/summarizer/vectorizer — scale based on
  **Redis stream lag** (how many unprocessed messages are waiting)

**Why KEDA is perfect for Papyrus:**
The workers already consume Redis Streams. KEDA has a native Redis Streams
scaler — when `docs:parse` lag > 0, spin up more parsers. When lag = 0,
scale back to 1 (or 0).

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata:
  name: parser-scaler
spec:
  scaleTargetRef:
    name: parser
  triggers:
    - type: redis-streams
      metadata:
        address: redis:6379
        stream: docs:parse
        consumerGroup: parser-workers
        lagCount: "5"        # scale up when lag > 5
```

**Key insight:** This is exactly how production ML pipelines scale —
workers scale to 0 when idle, burst to N when a batch of documents arrives.

**Files created:**
```
k8s/phase-5/
├── hpa-api.yaml
└── keda-scaledobjects.yaml
```

---

## Phase 6 — Ingress and External Access

**Concepts:** Ingress, IngressController (nginx), path-based routing,
host-based routing, TLS termination

**What you build:**
- Install nginx Ingress Controller in minikube
- Single entry point routing:
  - `/` → dashboard (Streamlit :8501)
  - `/api` → FastAPI (:8000)
  - `/minio` → MinIO console (:9001)
- Add TLS with a self-signed cert (learn cert-manager in a later phase)

**Before (docker-compose ports):**
```yaml
ports:
  - "8000:8000"   # api
  - "8501:8501"   # dashboard
```

**After (one Ingress):**
```yaml
rules:
  - host: papyrus.local
    http:
      paths:
        - path: /api
          backend: api-service:8000
        - path: /
          backend: dashboard-service:8501
```

**Files created:**
```
k8s/phase-6/
├── ingress-controller-install.sh
└── papyrus-ingress.yaml
```

---

## Phase 7 — Namespaces and RBAC

**Concepts:** Namespace, ServiceAccount, Role, RoleBinding,
ClusterRole, ClusterRoleBinding

**What you build:**
- Move Papyrus into its own namespace (`papyrus`)
- Create a ServiceAccount for the API
- RBAC: API can only read Secrets in its own namespace
- Separate namespace for monitoring tools

**Why namespaces matter:**
```
default/          ← avoid putting production apps here
papyrus/          ← all Papyrus services
papyrus-infra/    ← postgres, redis, minio
monitoring/       ← prometheus, grafana
```

**Files created:**
```
k8s/phase-7/
├── namespaces.yaml
├── serviceaccount.yaml
├── role.yaml
└── rolebinding.yaml
```

---

## Phase 8 — Helm Charts

**Concepts:** Helm chart structure, templates, values.yaml,
release management, chart dependencies, `helm install/upgrade/rollback`

**What you build:**
- Package the entire Papyrus app as a Helm chart
- `values.yaml` controls image tags, replica counts, resource limits
- Separate values files for dev vs prod:
  - `values-dev.yaml` → 1 replica each, small resource limits
  - `values-prod.yaml` → 3 replicas, larger limits, PVC size

**Chart structure:**
```
helm/papyrus/
├── Chart.yaml
├── values.yaml
├── values-dev.yaml
├── values-prod.yaml
└── templates/
    ├── configmap.yaml
    ├── secret.yaml
    ├── api-deployment.yaml
    ├── api-service.yaml
    ├── parser-deployment.yaml
    ├── migrate-job.yaml
    ├── ingress.yaml
    └── _helpers.tpl
```

**Key insight:** This is how real teams deploy — `helm upgrade --install papyrus ./helm/papyrus -f values-prod.yaml`.
One command to deploy or update the entire stack.

---

## Phase 9 — Observability (Prometheus + Grafana)

**Concepts:** ServiceMonitor, PrometheusRule, Grafana dashboards,
kube-state-metrics, custom application metrics

**What you build:**
- Install kube-prometheus-stack via Helm
- Expose a `/metrics` endpoint from FastAPI (prometheus-fastapi-instrumentator)
- ServiceMonitor to scrape the API
- Grafana dashboard showing:
  - Documents processed per minute
  - Redis stream lag per worker
  - Pod restarts
  - CPU/memory per service

**Application metric added to API:**
```python
from prometheus_fastapi_instrumentator import Instrumentator
Instrumentator().instrument(app).expose(app)
```

**Files created:**
```
k8s/phase-9/
├── prometheus-install.sh
├── servicemonitor.yaml
└── grafana-dashboard.json
```

---

## Phase 10 — GitOps with ArgoCD

**Concepts:** GitOps, ArgoCD Application, sync policies,
self-healing, rollback, multi-environment promotion

**What you build:**
- Install ArgoCD in minikube
- Point ArgoCD at the `k8s/` directory in this repo
- ArgoCD watches git — any commit automatically syncs to the cluster
- Promote changes: dev → staging → prod by merging branches

**ArgoCD Application:**
```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: papyrus
spec:
  source:
    repoURL: https://github.com/you/papyrus
    path: helm/papyrus
    targetRevision: main
  destination:
    server: https://kubernetes.default.svc
    namespace: papyrus
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
```

**Key insight:** This closes the loop — infrastructure as code, version-controlled,
auditable, and automatically reconciled. This is how modern teams ship.

---

## Phase 11 — Production Hardening (Bonus)

**Concepts:** PodDisruptionBudget, NetworkPolicy, resource quotas,
pod anti-affinity, cert-manager, Sealed Secrets

**What you build:**
- `PodDisruptionBudget` — ensure at least 1 API pod is always running during upgrades
- `NetworkPolicy` — workers can only talk to Redis/MinIO, not the internet
- `cert-manager` — auto-renewing TLS certs for Ingress
- `Sealed Secrets` — encrypt secrets so they can be committed to git safely
- Pod anti-affinity — spread API replicas across different nodes

---

## Learning Progression Summary

```
Phase 1  → Run something in Kubernetes            (Pod, Deployment, Service)
Phase 2  → Configure it properly                  (ConfigMap, Secret)
Phase 3  → Give it persistent storage             (PV, PVC, StatefulSet)
Phase 4  → Deploy the full app                    (Job, initContainers, probes)
Phase 5  → Make it scale automatically            (HPA, KEDA)
Phase 6  → Expose it to the world                 (Ingress)
Phase 7  → Secure it                              (RBAC, Namespaces)
Phase 8  → Package and release it                 (Helm)
Phase 9  → Observe it                             (Prometheus, Grafana)
Phase 10 → Automate deployments from git          (ArgoCD)
Phase 11 → Harden for production                  (PDB, NetworkPolicy, TLS)
```

Every concept is taught using a real service from Papyrus — nothing is a toy example.
