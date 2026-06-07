# Phase 3 — Persistent Storage (PV, PVC, StatefulSets)

## Problem Statement

Postgres, Redis, and MinIO all store data on disk. In Phase 1 and 2, if a pod restarts, it starts with a fresh empty disk — all data is gone.

**The problem:** In Kubernetes, a Pod's filesystem is **ephemeral** — it exists only as long as the Pod does. When the ReplicaSet replaces a crashed Postgres Pod, the new Pod has an empty database. All documents in the processing queue are lost.

**The goal of this phase:** Give Postgres, Redis, and MinIO **persistent disks** that survive pod restarts. Also understand why these services use `StatefulSet` instead of `Deployment`.

---

## Concepts Introduced

### 1. Ephemeral vs Persistent Storage

```mermaid
graph TD
    subgraph "Without PVC — data is lost"
        P1["Pod: postgres-abc\n/var/lib/postgresql/data\n(500 documents stored)"]
        P2["Pod: postgres-xyz (new)\n/var/lib/postgresql/data\n(empty — started fresh)"]
        P1 -->|"crashes"| P2
    end

    subgraph "With PVC — data survives"
        PV["💾 PersistentVolume\n(actual disk on host)"]
        PVC["📋 PVC: postgres-data\n(claim on that disk)"]
        PA["Pod: postgres-abc\nmounts /data from PVC"]
        PB["Pod: postgres-xyz (new)\nmounts SAME PVC → same data"]

        PV --> PVC
        PVC --> PA
        PA -->|"crashes"| PB
        PVC --> PB
    end
```

---

### 2. PersistentVolume (PV) and PersistentVolumeClaim (PVC)

Think of it like renting storage:

| Concept | Analogy | Who creates it |
|---|---|---|
| **PersistentVolume (PV)** | The actual storage unit (disk, NFS share, cloud volume) | Cluster admin or StorageClass |
| **PersistentVolumeClaim (PVC)** | A request to use storage ("I need 2Gi") | You (in the manifest) |
| **StorageClass** | The storage provider (minikube's local disk, AWS EBS, GCP PD) | Cluster admin |

In minikube, a `StorageClass` called `standard` is pre-installed. When you create a PVC, minikube automatically provisions a PV — you never touch PVs directly in dev.

```mermaid
graph LR
    PVC["📋 PVC\nrequests: 2Gi\naccessMode: ReadWriteOnce"]
    SC["🏭 StorageClass: standard\n(minikube)"]
    PV["💾 PV\n2Gi on host disk"]
    Pod["🟦 Pod\nmountPath: /var/lib/postgresql/data"]

    PVC -->|"triggers"| SC
    SC -->|"provisions"| PV
    PV -->|"bound to"| PVC
    PVC -->|"mounted in"| Pod
```

---

### 3. Deployment vs StatefulSet

This is the most important concept in this phase.

| | Deployment | StatefulSet |
|---|---|---|
| **Pod names** | `postgres-7f4b-abc` (random suffix) | `postgres-0`, `postgres-1` (stable, numbered) |
| **Pod identity** | Any pod is interchangeable | Each pod has a fixed identity |
| **Storage** | Pods share one PVC (or have none) | Each pod gets its **own** PVC |
| **Restart order** | Any order, all at once | Ordered: 0 → 1 → 2 |
| **DNS** | One stable Service name | `postgres-0.postgres.default.svc` per pod |
| **Use for** | Stateless apps (API, workers) | Databases, queues, anything with state |

**Why Postgres must be a StatefulSet:**

```mermaid
sequenceDiagram
    participant RS as ReplicaSet (Deployment)
    participant SS as StatefulSet
    participant PVC as PVC

    Note over RS: ❌ Wrong approach
    RS->>RS: creates postgres-abc12 → mounts shared PVC
    RS->>RS: postgres-abc12 crashes
    RS->>RS: creates postgres-xyz99 → mounts same shared PVC
    Note over RS: Two pods sharing one DB disk = corruption

    Note over SS: ✅ Correct approach
    SS->>SS: creates postgres-0 → gets PVC "postgres-data-postgres-0"
    SS->>SS: postgres-0 crashes
    SS->>SS: creates postgres-0 (same name) → mounts SAME PVC
    Note over SS: Stable identity + dedicated storage
```

---

### 4. Headless Service

StatefulSets use a **headless Service** (`clusterIP: None`) instead of a regular ClusterIP Service.

```mermaid
graph TD
    subgraph "Regular ClusterIP Service"
        R_SVC["Service: postgres\nIP: 10.96.45.1\nLoad balances → random pod"]
        R_P0["Pod: postgres-abc"]
        R_P1["Pod: postgres-xyz"]
        R_SVC --> R_P0
        R_SVC --> R_P1
    end

    subgraph "Headless Service (clusterIP: None)"
        H_SVC["Service: postgres\nIP: None\nDNS resolves → pod IP directly"]
        H_P0["Pod: postgres-0\nDNS: postgres-0.postgres.svc"]
        H_P1["Pod: postgres-1\nDNS: postgres-1.postgres.svc"]
        H_SVC -.->|"DNS record for each pod"| H_P0
        H_SVC -.->|"DNS record for each pod"| H_P1
    end
```

For Papyrus, workers connect to `postgres:5432` — the headless Service DNS resolves to `postgres-0`'s pod IP directly. This works because there's only one replica. In a multi-replica Postgres cluster, pods would use the individual DNS names for replication.

---

### 5. volumeClaimTemplates

The key StatefulSet feature — instead of mounting a pre-existing PVC, each pod gets its own PVC auto-created from a template:

```yaml
volumeClaimTemplates:
  - metadata:
      name: postgres-data        # PVC name prefix
    spec:
      accessModes: ["ReadWriteOnce"]
      resources:
        requests:
          storage: 2Gi

# StatefulSet auto-creates:
#   PVC: postgres-data-postgres-0  → used by postgres-0
#   PVC: postgres-data-postgres-1  → used by postgres-1
```

---

## Files

```
k8s/phase-3/
├── postgres-statefulset.yaml
├── postgres-service.yaml       ← headless
├── redis-statefulset.yaml
├── redis-service.yaml          ← headless
├── minio-statefulset.yaml
├── minio-service.yaml          ← headless + NodePort for console
```

---

## Apply and Verify

```bash
# Phase 2 must be applied first (ConfigMap + Secret must exist)
kubectl apply -f k8s/phase-2/configmap.yaml
kubectl apply -f k8s/phase-2/secret.yaml

# Apply storage layer
kubectl apply -f k8s/phase-3/

# Watch StatefulSets come up (ordered: postgres-0 first, then redis-0, then minio-0)
kubectl get pods -w

# Check PVCs were created
kubectl get pvc
# NAME                          STATUS   CAPACITY
# postgres-data-postgres-0      Bound    2Gi
# redis-data-redis-0            Bound    1Gi
# minio-data-minio-0            Bound    5Gi

# Verify postgres is ready
kubectl exec -it postgres-0 -- psql -U papyrus -c "\l"

# Verify redis is ready
kubectl exec -it redis-0 -- redis-cli ping

# Access MinIO console
minikube service minio-console --url
```

---

## Hands-on: Verify Data Persistence

```bash
# Write some data to Redis
kubectl exec -it redis-0 -- redis-cli SET papyrus_test "hello"

# Delete the pod — StatefulSet will recreate it
kubectl delete pod redis-0

# Wait for it to come back
kubectl get pods -w

# The data should still be there
kubectl exec -it redis-0 -- redis-cli GET papyrus_test
# → "hello"   (survived the pod restart because the PVC persisted)
```

---

## Now the Full Stack Can Connect

After Phase 3, the API from Phase 2 can actually start:
- `postgres` hostname resolves via headless Service DNS → `postgres-0` pod IP
- `redis` hostname resolves → `redis-0`
- `minio` hostname resolves → `minio-0`

```bash
# Apply the API (from phase 2)
kubectl apply -f k8s/phase-2/api-deployment.yaml
kubectl apply -f k8s/phase-1/api-service.yaml

# Watch it start — should reach Running (not CrashLoopBackOff)
kubectl get pods -w

# Test the health endpoint
curl $(minikube service papyrus-api-svc --url)/health
# Expected: {"status":"ok","postgres":true,"redis":true,"minio":true}
```

---

## What Is NOT Solved Yet

| Problem | Solved in |
|---|---|
| Alembic migrations not run | Phase 4 — Job |
| Workers not deployed | Phase 4 — full stack |
| Data not backed up | Out of scope (use Velero in production) |

---

## Summary

| Concept | What it did for Papyrus |
|---|---|
| **PersistentVolumeClaim** | Gave Postgres, Redis, MinIO disks that survive pod restarts |
| **StorageClass** | minikube auto-provisioned PVs from PVC requests |
| **StatefulSet** | Gave each DB pod a stable name and dedicated storage |
| **Headless Service** | Gave each StatefulSet pod a stable DNS name |
| **volumeClaimTemplates** | Auto-created one PVC per StatefulSet replica |
