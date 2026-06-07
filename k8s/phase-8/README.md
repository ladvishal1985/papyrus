# Phase 8 — Helm Charts

## Problem Statement

Every time you apply a change to Kubernetes, you run `kubectl apply` on individual files. If you have 20 files, you touch 20 files. There's no concept of version, no easy rollback, and you can't parameterise the same manifests for dev vs prod.

**The problem:** Deploying to dev requires 1 replica of each service and 500Mi of storage. Deploying to prod requires 3 replicas and 50Gi. Right now you'd need two complete copies of every YAML file.

**The goal of this phase:** Package the entire Papyrus stack as a Helm chart with:
- One command to install or upgrade the whole application
- `values.yaml` to control every tunable (replicas, image tag, storage)
- Separate dev/prod values files
- One-command rollback if a deploy goes wrong

---

## Concepts Introduced

### 1. Helm Chart Structure

A Helm chart is a directory with a specific layout:

```
helm/papyrus/
├── Chart.yaml          ← chart metadata (name, version)
├── values.yaml         ← default values (tunable parameters)
├── values-dev.yaml     ← dev overrides
├── values-prod.yaml    ← prod overrides
└── templates/          ← Kubernetes YAML with {{ template syntax }}
    ├── _helpers.tpl    ← reusable template snippets
    ├── configmap.yaml
    ├── secret.yaml
    ├── api-deployment.yaml
    ├── migrate-job.yaml
    └── ingress.yaml
```

Templates are regular YAML files with Go template expressions injected:

```yaml
# In templates/api-deployment.yaml
spec:
  replicas: {{ .Values.api.replicas }}    ← filled in from values.yaml

# In values.yaml
api:
  replicas: 2
```

---

### 2. Release Management

When you `helm install`, Helm creates a **release** — a named, versioned snapshot of what's deployed:

```mermaid
graph TD
    A["helm install papyrus ./helm/papyrus"]
    B["Release: papyrus v1\nAll resources created"]
    C["helm upgrade papyrus ./helm/papyrus\n--set api.replicas=3"]
    D["Release: papyrus v2\nDeployment updated"]
    E["helm rollback papyrus 1"]
    F["Release: papyrus v3\nRolled back to v1 state"]

    A --> B --> C --> D --> E --> F
```

Rollback creates a new release (v3) that reinstates v1's state — it's always forward-moving in release number.

---

### 3. Template Functions

Helm templates use Go's `text/template` with Sprig functions added:

```yaml
# toYaml + nindent — embed a nested YAML structure
resources:
  {{- toYaml .Values.api.resources | nindent 12 }}

# quote — safely wrap a string in quotes
LOG_LEVEL: {{ .Values.config.logLevel | quote }}

# if block — conditional resources
{{- if .Values.ingress.enabled }}
apiVersion: networking.k8s.io/v1
kind: Ingress
...
{{- end }}
```

---

### 4. Helm Hooks — Running Migrations

The `migrate` Job must run **before** Deployments start. Helm hooks solve this:

```yaml
metadata:
  annotations:
    "helm.sh/hook": pre-install,pre-upgrade    ← runs before resources are created
    "helm.sh/hook-delete-policy": hook-succeeded  ← clean up after success
```

Order of execution:
```
helm upgrade papyrus ...
  1. pre-install/pre-upgrade hooks (migrate Job)
  2. All other resources (Deployments, Services, etc.)
  3. post-install/post-upgrade hooks (optional)
```

---

## Chart Layout

```
helm/papyrus/             ← chart lives at repo root, NOT inside k8s/
```

The chart is in [helm/papyrus/](../../helm/papyrus/) — separate from the per-phase learning files.

---

## Commands

```bash
# Lint the chart (catch YAML + template errors)
helm lint ./helm/papyrus

# Preview what would be applied (dry run)
helm template papyrus ./helm/papyrus -f helm/papyrus/values-dev.yaml

# Install for the first time
helm install papyrus ./helm/papyrus \
  -f helm/papyrus/values-dev.yaml \
  --create-namespace \
  --namespace papyrus

# Upgrade (apply changes)
helm upgrade papyrus ./helm/papyrus \
  -f helm/papyrus/values-dev.yaml \
  --namespace papyrus

# Install if not present, upgrade if it is (idempotent — use this in CI)
helm upgrade --install papyrus ./helm/papyrus \
  -f helm/papyrus/values-dev.yaml \
  --namespace papyrus

# List releases
helm list -n papyrus

# See release history
helm history papyrus -n papyrus

# Rollback to previous version
helm rollback papyrus -n papyrus

# Uninstall (removes all chart resources)
helm uninstall papyrus -n papyrus
```

---

## Dev vs Prod

```bash
# Dev — 1 replica each, small storage
helm upgrade --install papyrus ./helm/papyrus \
  -f helm/papyrus/values-dev.yaml \
  --namespace papyrus

# Prod — 3 replicas, large storage, pinned image tag
helm upgrade --install papyrus ./helm/papyrus \
  -f helm/papyrus/values-prod.yaml \
  --namespace papyrus
```

The same chart, different values. No duplicate YAML files.

---

## Key kubectl Commands

```bash
# What's deployed in this release?
helm get manifest papyrus -n papyrus

# What values are active?
helm get values papyrus -n papyrus

# What would change with this upgrade?
helm diff upgrade papyrus ./helm/papyrus -f values-dev.yaml   # needs helm-diff plugin
```

---

## What Is NOT Solved Yet

| Problem | Solved in |
|---|---|
| Secrets visible in values.yaml as base64 | Phase 11 — Sealed Secrets |
| No automated deployment from git | Phase 10 — ArgoCD |
| No metrics or alerting | Phase 9 — Prometheus + Grafana |

---

## Summary

| Concept | What it did for Papyrus |
|---|---|
| **Chart** | Packaged all 20+ YAML files as a single deployable unit |
| **values.yaml** | Made replicas, storage, image tag configurable without editing YAML |
| **values-dev/prod.yaml** | One chart, two environments, zero duplication |
| **Helm hooks** | Ran alembic migrations before workers started |
| **helm upgrade --install** | Idempotent deploy command — works for first install and all updates |
| **helm rollback** | One command to revert any bad deploy |
