# Phase 7 — Namespaces and RBAC

## Problem Statement

Everything so far has deployed to the `default` namespace. This means:
- The API, workers, Postgres, Redis, MinIO, and monitoring tools all share the same flat space
- Any pod can talk to any other pod by default
- There's no isolation between infrastructure and application layers
- A rogue pod could read Secrets from other services

**The goal of this phase:** Move Papyrus into dedicated namespaces, create a ServiceAccount for the API, and apply RBAC so each component only has the permissions it actually needs.

---

## Concepts Introduced

### 1. Namespaces

A namespace is a virtual cluster inside a physical cluster — a way to divide resources.

```mermaid
graph TD
    Cluster["☸️ minikube Cluster"]

    subgraph "Namespace: papyrus"
        API["papyrus-api"]
        Parser["papyrus-parser"]
        Dashboard["papyrus-dashboard"]
    end

    subgraph "Namespace: papyrus-infra"
        PG["postgres StatefulSet"]
        RD["redis StatefulSet"]
        MN["minio StatefulSet"]
    end

    subgraph "Namespace: monitoring"
        Prom["Prometheus"]
        Grafana["Grafana"]
    end

    subgraph "Namespace: keda"
        K["KEDA Operator"]
    end

    Cluster --> papyrus
    Cluster --> papyrus-infra
    Cluster --> monitoring
    Cluster --> keda
```

**Why namespaces matter:**
- `kubectl get pods` only shows pods in your current namespace
- RBAC rules are scoped to a namespace — you can give a team access to `papyrus` without giving them access to `monitoring`
- ResourceQuotas are per-namespace — cap how much CPU/memory one team can use
- NetworkPolicies are namespace-scoped

**Namespace DNS:**

Services in other namespaces are reachable via full DNS:
```
postgres.papyrus-infra.svc.cluster.local:5432
```
Within the same namespace, short names work:
```
postgres:5432
```

---

### 2. ServiceAccount

Every Pod runs as a ServiceAccount. By default, pods use the `default` ServiceAccount which has no permissions. You create a dedicated ServiceAccount for each app:

```mermaid
graph TD
    SA["ServiceAccount: papyrus-api\n(in namespace: papyrus)"]
    Pod["🟦 Pod: papyrus-api\nspec.serviceAccountName: papyrus-api"]
    Token["🔑 Token auto-mounted at\n/var/run/secrets/kubernetes.io/serviceaccount/token"]

    SA -->|"assigned to"| Pod
    Pod -->|"uses token to"| Token
    Token -->|"authenticate API calls to"| K8S["Kubernetes API Server"]
```

---

### 3. RBAC — Role, RoleBinding

RBAC (Role-Based Access Control) defines who can do what.

| Resource | Scope | What it does |
|---|---|---|
| `Role` | Namespace | Defines permissions within one namespace |
| `ClusterRole` | Cluster-wide | Defines permissions across all namespaces |
| `RoleBinding` | Namespace | Grants a Role to a ServiceAccount |
| `ClusterRoleBinding` | Cluster-wide | Grants a ClusterRole to a ServiceAccount |

```mermaid
graph LR
    SA["ServiceAccount\npapyrus-api"]
    RB["RoleBinding\npapyrus-api-rolebinding"]
    R["Role\npapyrus-api-role\n✅ get/list ConfigMaps\n✅ get/list Pods\n❌ delete Pods\n❌ read Secrets in other namespaces"]

    SA -->|"subject of"| RB
    RB -->|"binds"| R
```

**Principle of least privilege:** Grant only what's needed. The API can read its own ConfigMap but cannot delete pods or read Secrets from other namespaces.

---

### 4. Verbs and Resources

A `Role` specifies `verbs` (actions) on `resources`:

```yaml
rules:
  - apiGroups: [""]          # "" = core API group (pods, services, secrets...)
    resources: ["configmaps"]
    verbs: ["get", "list"]   # read-only
  
  - apiGroups: ["apps"]      # apps group = deployments, statefulsets...
    resources: ["deployments"]
    verbs: ["get", "list", "update"]
```

Common verbs: `get`, `list`, `watch`, `create`, `update`, `patch`, `delete`

---

## Files

```
k8s/phase-7/
├── namespaces.yaml       ← create papyrus, papyrus-infra, monitoring namespaces
├── serviceaccount.yaml   ← ServiceAccount for the API pod
├── role.yaml             ← what the API is allowed to do
└── rolebinding.yaml      ← link ServiceAccount to Role
```

---

## Apply

```bash
# 1. Create namespaces first
kubectl apply -f k8s/phase-7/namespaces.yaml

# 2. Switch context to papyrus namespace
kubectl config set-context --current --namespace=papyrus

# 3. Apply RBAC resources (in the papyrus namespace)
kubectl apply -f k8s/phase-7/serviceaccount.yaml
kubectl apply -f k8s/phase-7/role.yaml
kubectl apply -f k8s/phase-7/rolebinding.yaml

# 4. Re-apply all Papyrus services with namespace set
# (You would add "namespace: papyrus" to all manifests in practice)
kubectl apply -f k8s/phase-2/ -n papyrus
kubectl apply -f k8s/phase-3/ -n papyrus-infra
kubectl apply -f k8s/phase-4/ -n papyrus

# 5. Verify RBAC
kubectl auth can-i get configmaps \
  --as=system:serviceaccount:papyrus:papyrus-api \
  -n papyrus
# → yes

kubectl auth can-i delete pods \
  --as=system:serviceaccount:papyrus:papyrus-api \
  -n papyrus
# → no
```

---

## Hands-on: Explore Namespace Isolation

```bash
# List everything in papyrus namespace
kubectl get all -n papyrus

# Switch back to default
kubectl config set-context --current --namespace=default

# From papyrus namespace, try reaching papyrus-infra postgres
# (this works because network isolation isn't enforced yet — Phase 11 adds NetworkPolicy)
kubectl exec -it papyrus-api-xxx -n papyrus -- nc -z postgres.papyrus-infra 5432

# Check who a ServiceAccount can impersonate
kubectl auth can-i --list \
  --as=system:serviceaccount:papyrus:papyrus-api \
  -n papyrus
```

---

## What Is NOT Solved Yet

| Problem | Solved in |
|---|---|
| Network traffic not enforced by namespace | Phase 11 — NetworkPolicy |
| 20+ separate kubectl apply commands | Phase 8 — Helm |
| Secrets still visible in base64 | Phase 11 — Sealed Secrets |

---

## Summary

| Concept | What it did for Papyrus |
|---|---|
| **Namespace** | Separated application, infrastructure, and monitoring into isolated groups |
| **ServiceAccount** | Gave the API pod its own identity when talking to the Kubernetes API |
| **Role** | Defined read-only access to ConfigMaps and Pods in the papyrus namespace |
| **RoleBinding** | Connected the ServiceAccount to the Role |
| **Principle of least privilege** | API can read its config but cannot delete pods or access other namespaces |
