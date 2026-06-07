# Phase 2 — ConfigMaps and Secrets

## Problem Statement

In Phase 1, every environment variable was hardcoded directly in the Deployment manifest:

```yaml
env:
  - name: POSTGRES_HOST
    value: "localhost"
  - name: POSTGRES_PASSWORD
    value: "papyrus"    # password in plain text, committed to git — very bad
```

**The problems:**
1. Passwords in the YAML file → committed to git → visible to everyone with repo access
2. Same value repeated across 5 different Deployment files (API, parser, summarizer, vectorizer, dashboard)
3. Changing `POSTGRES_HOST` requires editing and redeploying every Deployment

**The goal of this phase:** Centralise all config in a ConfigMap. Move credentials to a Secret. Every Deployment reads from them — change one ConfigMap, all services pick it up.

---

## Concepts Introduced

### 1. ConfigMap

A ConfigMap stores **non-sensitive** key-value pairs that Pods can consume as environment variables or mounted files.

```mermaid
graph TD
    CM["📋 ConfigMap: papyrus-config\nPOSTGRES_HOST: postgres\nREDIS_HOST: redis\nLOG_LEVEL: INFO\n...14 more keys"]
    API["🟦 Pod: papyrus-api"]
    Parser["🟦 Pod: papyrus-parser"]
    Summarizer["🟦 Pod: papyrus-summarizer"]

    CM -->|"envFrom: configMapRef"| API
    CM -->|"envFrom: configMapRef"| Parser
    CM -->|"envFrom: configMapRef"| Summarizer
```

One ConfigMap, many Pods. Update it once → all Pods see the new value on next restart.

---

### 2. Secret

A Secret stores **sensitive** values. Values are **base64-encoded**, not encrypted by default.

```mermaid
graph TD
    S["🔐 Secret: papyrus-secrets\nPOSTGRES_PASSWORD: cGFweXJ1cw==\nMINIO_ACCESS_KEY: bWluaW9hZG1pbg==\nMINIO_SECRET_KEY: bWluaW9hZG1pbg=="]
    API["🟦 Pod: papyrus-api"]
    Postgres["🟦 Pod: postgres StatefulSet"]

    S -->|"envFrom: secretRef"| API
    S -->|"env: secretKeyRef"| Postgres
```

**Important:** base64 is encoding, not encryption. `echo cGFweXJ1cw== | base64 -d` → `papyrus`. Anyone with access to the Secret object can read the values. In production, use Sealed Secrets or Vault (Phase 11).

---

### 3. How base64 encoding works

```bash
# Encode
echo -n "papyrus" | base64
# → cGFweXJ1cw==

# Decode
echo "cGFweXJ1cw==" | base64 -d
# → papyrus
```

The `-n` flag is required — without it, `echo` adds a newline character that gets encoded too, producing a different (wrong) value.

---

### 4. envFrom vs env

**`envFrom`** — inject all keys from a ConfigMap/Secret as environment variables:

```yaml
envFrom:
  - configMapRef:
      name: papyrus-config    # POSTGRES_HOST, REDIS_HOST, etc. all injected
  - secretRef:
      name: papyrus-secrets   # POSTGRES_PASSWORD, MINIO_ACCESS_KEY injected
```

**`env` with `valueFrom`** — inject a single specific key:

```yaml
env:
  - name: POSTGRES_PASSWORD
    valueFrom:
      secretKeyRef:
        name: papyrus-secrets
        key: POSTGRES_PASSWORD
```

Use `envFrom` for bulk injection (API, workers). Use `valueFrom` when a container only needs one or two specific values (e.g., the postgres container only needs `POSTGRES_PASSWORD`).

---

### 5. ConfigMap vs Secret — Decision Table

| What to store | ConfigMap | Secret |
|---|---|---|
| Database hostname | ✅ | |
| Log level | ✅ | |
| Stream names | ✅ | |
| Database password | | ✅ |
| API keys | | ✅ |
| TLS certificates | | ✅ |

---

## Files

```
k8s/phase-2/
├── configmap.yaml        ← all non-sensitive env vars
├── secret.yaml           ← passwords only
└── api-deployment.yaml   ← updated: uses envFrom instead of hardcoded env
```

The phase-2 `api-deployment.yaml` replaces the phase-1 one. The only change is the env section.

---

## Implementation

### configmap.yaml (key excerpt)

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: papyrus-config
data:
  POSTGRES_HOST: "postgres"    # Kubernetes DNS — resolves to postgres Service
  REDIS_HOST: "redis"
  MINIO_ENDPOINT: "http://minio:9000"
  LOG_LEVEL: "INFO"
  # ... more keys
```

### secret.yaml

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: papyrus-secrets
type: Opaque
data:
  POSTGRES_PASSWORD: cGFweXJ1cw==     # "papyrus" base64-encoded
  MINIO_ACCESS_KEY: bWluaW9hZG1pbg==  # "minioadmin" base64-encoded
  MINIO_SECRET_KEY: bWluaW9hZG1pbg==
```

### Deployment (updated env section)

```yaml
# Before (Phase 1) — hardcoded, repeated in every file
env:
  - name: POSTGRES_HOST
    value: "localhost"
  - name: POSTGRES_PASSWORD
    value: "papyrus"

# After (Phase 2) — reads from ConfigMap + Secret
envFrom:
  - configMapRef:
      name: papyrus-config
  - secretRef:
      name: papyrus-secrets
```

---

## Apply and Verify

```bash
# Apply ConfigMap and Secret first — Deployments reference them at startup
kubectl apply -f k8s/phase-2/configmap.yaml
kubectl apply -f k8s/phase-2/secret.yaml

# Apply updated Deployment
kubectl apply -f k8s/phase-2/api-deployment.yaml

# Confirm ConfigMap exists
kubectl get configmap papyrus-config

# Inspect all values (non-sensitive)
kubectl describe configmap papyrus-config

# Inspect Secret (values will show as base64)
kubectl describe secret papyrus-secrets

# Decode a secret value manually
kubectl get secret papyrus-secrets -o jsonpath='{.data.POSTGRES_PASSWORD}' | base64 -d

# Confirm the pod picks up env vars
kubectl exec -it <pod-name> -- env | grep POSTGRES
```

---

## Hands-on Exercise: Update a Config Value

Change the log level without editing the Deployment:

```bash
# Edit the ConfigMap
kubectl edit configmap papyrus-config
# Change LOG_LEVEL: INFO → LOG_LEVEL: DEBUG
# Save and exit

# Restart Deployment to pick up the change
kubectl rollout restart deployment/papyrus-api

# Watch pods cycle
kubectl get pods -w
```

> **Why restart?** Pods read environment variables at startup — they don't detect ConfigMap changes live. If you need live config reloading, mount the ConfigMap as a file and watch the file.

---

## What Is NOT Solved Yet

| Problem | Solved in |
|---|---|
| Secrets are base64, not encrypted | Phase 11 — Sealed Secrets |
| API still crashes (no postgres in cluster) | Phase 3 — StatefulSets |
| Configs still applied manually per file | Phase 8 — Helm |

---

## Summary

| Concept | What it did for Papyrus |
|---|---|
| **ConfigMap** | Centralised 16 env vars shared across 5 services |
| **Secret** | Moved 3 credentials out of YAML files |
| **envFrom** | Injected all vars in one line per source, no duplication |
| **base64** | Required encoding for Secret values (not encryption) |
