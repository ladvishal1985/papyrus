# Phase 3 — Troubleshooting Log

A real session of problems encountered applying Phase 3, with root cause analysis and reasoning for each fix.

---

## Problem 1: minio-0 OOMKilled immediately after apply

**Symptom:**
```
minio-0   0/1   OOMKilled   1 (92s ago)   2m1s
```

**How we discovered the root cause:**
```bash
kubectl describe pod minio-0 | grep -A5 "Last State"
# Last State: Terminated
#   Reason:    OOMKilled
#   Exit Code: 137
```

Then checked actual node memory:
```bash
minikube ssh -- free -m
# available: 51 MB
```

**Root cause:** The minikube node had only **51 MB free** out of 2 GB total. MinIO needs at least 400–500 MB to start. The node was saturated because old Phase 1 bare pods (`postgres-pod`, `redis-pod`), an nginx Deployment, and multiple papyrus-api pods were all still running alongside the new StatefulSet pods.

**Why applying Phase 3 doesn't clean up Phase 1/2 resources:** `kubectl apply` is additive — it creates or updates what you point it at. It does not delete resources from other directories. Phase 1 bare pods were still alive after 9 days because nothing deleted them.

**Fix:**
```bash
kubectl delete pod postgres-pod redis-pod
kubectl delete deployment papyrus-api
kubectl delete deployment nginx
```

**Result:** 99 MB free — still not enough. MinIO was still OOMKilled.

---

## Problem 2: Node still too tight after cleanup

**Symptom:** minio-0 continued CrashLoopBackOff even after freeing memory from old pods.

**Memory after cleanup:**
```bash
minikube ssh -- free -m
# available: 99 MB
```

**Root cause:** minikube was started with only 2 GB RAM — the hard ceiling for the entire node. Even with all non-essential pods deleted, Postgres + Redis + system processes consumed ~1.9 GB, leaving less than 100 MB for MinIO.

**Lesson:** 2 GB is insufficient for this stack (Postgres + Redis + MinIO + system). MinIO alone recommends 512 MB minimum. Always size your minikube node for the full workload you intend to run.

---

## Problem 3: Can't increase minikube memory — Docker Desktop constraint

**Symptom:**
```
minikube start --memory=4096
❌ Docker Desktop has only 1959MB memory but you specified 4096MB
```

**Root cause:** minikube's Docker driver does not run its own VM — it runs as a Docker container inside Docker Desktop's Linux VM. Docker Desktop's VM memory allocation is the hard ceiling. minikube cannot use more memory than Docker Desktop's VM has.

**How to verify what Docker sees:**
```bash
docker system info | grep -i memory
```

**Fix:** Docker Desktop → Settings → Resources → increase Memory slider → Apply & Restart.

**Important nuance:** Just moving the slider is not enough — you must click **Apply & Restart**. Docker Desktop restarts its internal Linux VM to apply the new memory allocation.

---

## Problem 4: Docker Desktop had a pending update blocking the restart

**Symptom:** After changing the memory slider and clicking Apply & Restart, `docker ps` still returned "cannot connect to Docker daemon."

**Discovery:** The Docker Desktop menu bar icon showed **"Install and restart"** — a pending update was waiting to be applied.

**Root cause:** Docker Desktop queues updates and won't fully restart with new resource settings until the pending update is installed.

**Fix:** Clicked **"Install and restart"** from the Docker Desktop menu bar icon. Docker Desktop installed the update and restarted with the new memory allocation.

---

## Problem 5: minikube refuses to resize an existing cluster

**Symptom:**
```
minikube start --memory=4096
❌ You cannot change the memory size for an existing minikube cluster.
   Please first delete the cluster.
```

**Root cause:** When minikube creates a cluster with the Docker driver, it creates a Docker container with a fixed `--memory` limit. Docker containers cannot be resized after creation — you must delete and recreate the container. minikube stores the original memory setting in its profile and enforces it on subsequent starts.

**Fix:**
```bash
minikube delete
minikube start --memory=4096 --cpus=2
```

**Trade-off:** `minikube delete` wipes all cluster state — PVCs, StatefulSets, ConfigMaps, Secrets, Deployments. Everything must be reapplied. This is why understanding apply order matters.

---

## Problem 6: Must reapply phases in dependency order

**Symptom:** After `minikube delete` + fresh start, Phase 3 StatefulSets would fail if applied first because they reference `papyrus-config` and `papyrus-secrets`.

**Root cause:** StatefulSet manifests reference ConfigMap and Secret objects by name:
```yaml
env:
  - name: POSTGRES_DB
    valueFrom:
      configMapKeyRef:
        name: papyrus-config   # must exist before the pod starts
        key: POSTGRES_DB
```

If the ConfigMap doesn't exist when the pod starts, Kubernetes marks the pod as failed.

**Fix — apply in dependency order:**
```bash
kubectl apply -f k8s/phase-2/configmap.yaml
kubectl apply -f k8s/phase-2/secret.yaml
kubectl apply -f k8s/phase-3/
```

**Result after fresh start with 4096 MB:**
```
minio-0      1/1   Running   0   37s   ✅
postgres-0   1/1   Running   0   55s   ✅
redis-0      1/1   Running   0   37s   ✅
```

---

## Key Diagnostics Reference

| Symptom | Command to run | What to look for |
|---|---|---|
| Pod crashing repeatedly | `kubectl describe pod <name>` | `Last State.Reason`, `Exit Code` |
| OOMKilled suspected | `kubectl describe pod <name> \| grep -A5 "Last State"` | `Reason: OOMKilled`, `Exit Code: 137` |
| Node memory pressure | `minikube ssh -- free -m` | `available` column |
| Docker memory limit | `docker system info \| grep -i memory` | `Total Memory` |
| Logs from crashed container | `kubectl logs <pod> --previous` | Application error before crash |
| What's consuming memory | `kubectl get pods -A` | Count all running pods across namespaces |

---

## Exit Code Cheat Sheet

| Exit Code | Meaning |
|---|---|
| `0` | Clean exit |
| `1` | Application error (check logs) |
| `137` | OOMKilled (128 + SIGKILL signal 9) |
| `143` | SIGTERM — graceful shutdown requested |
