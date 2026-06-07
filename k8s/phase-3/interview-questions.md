# Phase 3 — Interview Questions: Persistent Storage and StatefulSets

---

## Conceptual

**Q: What is the difference between a PersistentVolume (PV) and a PersistentVolumeClaim (PVC)?**

A PV is the actual storage unit — a disk on the host, an NFS share, a cloud volume. It's a cluster-level resource provisioned by an admin or a StorageClass. A PVC is a request for storage — "I need 2 Gi with ReadWriteOnce access." Kubernetes binds a PVC to a suitable PV. The Pod mounts the PVC, not the PV directly. The separation means developers write PVCs (what they need) without knowing the underlying infrastructure.

---

**Q: What is a StorageClass and what does "dynamic provisioning" mean?**

A StorageClass defines a storage provider and its parameters. When a PVC references a StorageClass, Kubernetes automatically provisions a PV to satisfy the claim — you never manually create PVs. In minikube, the `standard` StorageClass provisions PVs on the host disk. In AWS, you'd use `gp2` or `gp3` to provision EBS volumes. Without dynamic provisioning, an admin would need to manually pre-create PVs before any PVC could be bound.

---

**Q: What is the difference between a Deployment and a StatefulSet? When would you use each?**

| | Deployment | StatefulSet |
|---|---|---|
| Pod names | Random suffix (`postgres-7f4b-abc`) | Stable, numbered (`postgres-0`) |
| Storage | Pods can share a PVC or have none | Each pod gets its own PVC |
| Restart order | Any order, in parallel | Ordered (0 → 1 → 2) |
| DNS | One Service name | Stable per-pod DNS (`postgres-0.postgres.svc`) |

Use Deployments for stateless workloads (APIs, workers). Use StatefulSets for anything with state — databases, caches, message queues — where pod identity and dedicated storage matter.

---

**Q: Why does a StatefulSet use a headless Service (`clusterIP: None`) instead of a regular Service?**

A regular ClusterIP Service load-balances requests across all matching pods — you never know which pod you hit. A headless Service skips the virtual IP entirely. DNS for a headless Service resolves directly to each pod's IP, giving each pod a stable DNS address like `postgres-0.postgres.default.svc.cluster.local`. For a database, you want to reach a specific pod (especially for replication), not a random one. For single-replica StatefulSets like Papyrus, it simplifies DNS — workers connect to `postgres:5432` and the headless Service resolves directly to `postgres-0`.

---

**Q: What is `volumeClaimTemplates` and how does it differ from mounting a regular PVC in a Pod?**

A regular `volumes` reference mounts a pre-existing, named PVC — every pod in the Deployment shares it. `volumeClaimTemplates` in a StatefulSet is a template: Kubernetes auto-creates one PVC per replica using the naming pattern `<template-name>-<pod-name>`. For example:

```yaml
volumeClaimTemplates:
  - metadata:
      name: postgres-data
```

Creates `postgres-data-postgres-0` for `postgres-0`, `postgres-data-postgres-1` for `postgres-1`, etc. Each pod gets dedicated storage with a predictable name, so the pod always remounts its own disk after a crash.

---

**Q: What happens to a PVC when a StatefulSet pod is deleted?**

Nothing — the PVC is not deleted. This is intentional. Kubernetes keeps the PVC (and the data on it) even after the pod is gone. When the StatefulSet recreates the pod with the same name (`postgres-0`), it remounts the same PVC automatically. This is what makes data survive pod restarts.

**What about when you delete the StatefulSet itself?** The PVCs are still not deleted by default — you must delete them manually. This is a safety net to prevent accidental data loss.

---

**Q: What does `accessModes: ["ReadWriteOnce"]` mean?**

ReadWriteOnce (RWO) means the volume can be mounted read-write by a single node at a time. It does not mean a single pod — multiple pods on the same node could theoretically mount it, but in practice StatefulSets use one pod per PVC. Other modes: `ReadOnlyMany` (ROX — many nodes, read-only), `ReadWriteMany` (RWX — many nodes, read-write; requires a network filesystem like NFS or CephFS).

---

## Debugging

**Q: What does exit code 137 mean and how do you detect it?**

Exit code 137 means the process was killed by signal 9 (SIGKILL), which Kubernetes uses when the OOM killer terminates a container for exceeding its memory limit. The formula is 128 + signal number = exit code (128 + 9 = 137). Detect it with:

```bash
kubectl describe pod <name> | grep -A5 "Last State"
# Reason:    OOMKilled
# Exit Code: 137
```

---

**Q: How do you troubleshoot a pod that keeps OOMKilling?**

1. Confirm it's OOMKilled: `kubectl describe pod <name>` → check `Last State.Reason`
2. Check node memory pressure: `kubectl top nodes` (requires metrics-server) or `minikube ssh -- free -m`
3. Check what else is consuming memory: `kubectl get pods -A`
4. Options to fix:
   - Delete unnecessary pods/deployments to free memory
   - Set `resources.limits.memory` on the container to prevent it from taking the whole node (and get a clearer OOM error)
   - Increase node resources (more minikube memory, larger cloud instance)
   - Use a smaller image or configure the app to use less memory

---

**Q: A pod is OOMKilled but `kubectl logs <pod>` shows nothing. Why, and how do you fix it?**

The container crashed so fast that the logs haven't been buffered, or you're looking at the currently-starting container (which hasn't crashed yet). Use `--previous` to get logs from the last terminated instance:

```bash
kubectl logs <pod> --previous
```

For OOMKilled specifically, the application rarely logs anything useful before being killed — the OS terminates it abruptly. The real signal is always in `kubectl describe pod`.

---

**Q: What is `kubectl get pods -w` and when would you use it?**

The `-w` flag puts `kubectl get pods` into watch mode — it prints the current state, then streams updates as pod statuses change, appending a new line for each change. Without `-w`, you get a one-shot snapshot and your prompt returns immediately.

Use `-w` when waiting for something to happen: a pod coming up, a rollout completing, a StatefulSet ordering its pods. Use without `-w` for a quick status check.

---

**Q: You delete a pod managed by a StatefulSet. What happens?**

The StatefulSet controller immediately notices the pod is missing and recreates it with the **exact same name** (`postgres-0`). Because the name is stable, Kubernetes knows which PVC to remount (`postgres-data-postgres-0`). The new pod comes up with the same identity and the same data — this is the core guarantee of StatefulSets.

---

## Practical / Scenario-based

**Q: Your Postgres pod restarts and all data is lost. What is the most likely cause and how do you fix it?**

The pod is running as a Deployment (or a bare Pod) without a PVC. Its filesystem is ephemeral — data lives only as long as the pod does. Fix: convert to a StatefulSet with a `volumeClaimTemplates` block that mounts the data directory (`/var/lib/postgresql/data`) to a PVC. After conversion, data survives pod restarts because the PVC is independent of the pod lifecycle.

---

**Q: You try `minikube start --memory=4096` and get "You cannot change the memory size for an existing minikube cluster." How do you fix it?**

minikube bakes the memory setting into the cluster at creation time (for the Docker driver, it sets the Docker container's memory limit, which cannot be changed after creation). The only fix is:

```bash
minikube delete
minikube start --memory=4096
```

Be aware that `minikube delete` wipes all cluster state — you must reapply all manifests in dependency order.

---

**Q: Why does the order of `kubectl apply` matter when there are dependencies between resources?**

Kubernetes objects can reference other objects by name (ConfigMap, Secret, PVC, Service). If a pod starts before its referenced ConfigMap exists, the pod fails with an error like `configmap "papyrus-config" not found`. Apply foundational resources first:

1. Namespace
2. ConfigMaps and Secrets
3. StatefulSets and Deployments (which reference the above)
4. Services (though these can usually be applied in any order relative to pods)

---

**Q: How would you verify that a StatefulSet's persistent storage is actually working?**

```bash
# Write data
kubectl exec -it redis-0 -- redis-cli SET test_key "hello"

# Simulate a pod crash
kubectl delete pod redis-0

# Wait for StatefulSet to recreate it
kubectl get pods -w

# Read the data — should still be there
kubectl exec -it redis-0 -- redis-cli GET test_key
# → "hello"
```

If the data is gone, the volume was not mounted correctly or the PVC was deleted.

---

**Q: What is the risk of running a Deployment with two replicas that both mount the same PVC?**

Data corruption. If both pods write to the same database files simultaneously, the filesystem state becomes inconsistent. This is why `accessModes: ReadWriteOnce` exists — it limits the volume to one node — but it doesn't prevent two pods on the same node from both mounting it. StatefulSets solve this correctly by giving each pod its own PVC via `volumeClaimTemplates`, so two replicas never share a disk.

---

**Q: What's the difference between a liveness probe and a readiness probe?**

- **Readiness probe:** Is this container ready to receive traffic? If it fails, the pod is removed from Service endpoints (traffic stops routing to it) but the container is NOT restarted.
- **Liveness probe:** Is this container still alive? If it fails, Kubernetes **restarts** the container.

In Phase 3, Postgres uses a readiness probe (`pg_isready`) — if Postgres is still initializing, traffic is held back but the container isn't killed. If you used a liveness probe with the same short timeout, Kubernetes would restart Postgres before it finished its first startup, causing a restart loop.
