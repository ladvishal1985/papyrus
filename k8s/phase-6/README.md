# Phase 6 — Ingress and External Access

## Problem Statement

After Phase 4, you access services via separate NodePorts:
- API → `localhost:30800`
- Dashboard → `localhost:30801`
- MinIO console → `localhost:30901`

**The problem:**
1. NodePorts require a separate port per service (30800, 30801, 30901...)
2. In a real cluster, you don't have direct access to node IPs — you need a single entry point
3. There's no path-based routing, no TLS termination, no single URL like `papyrus.example.com`

**The goal of this phase:** Install the nginx Ingress Controller and route all traffic through a single hostname with path-based routing.

---

## Concepts Introduced

### 1. What Ingress Is

An `Ingress` is a Kubernetes resource that defines routing rules. An **Ingress Controller** (a running Pod that reads those rules) implements them — nginx is the most common.

```mermaid
graph TD
    Browser["🌍 Browser\nhttp://papyrus.local/api/upload"]
    IC["⚙️ nginx Ingress Controller\nPort 80 (single entry point)"]
    API["Service: papyrus-api-svc\n:8000"]
    DASH["Service: papyrus-dashboard-svc\n:8501"]
    MINIO["Service: minio-console\n:9001"]

    Browser -->|"host: papyrus.local"| IC
    IC -->|"/api/*"| API
    IC -->|"/*"| DASH
    IC -->|"/minio/*"| MINIO
```

Before Ingress — every service needs its own NodePort:
```
Browser → :30800 → API
Browser → :30801 → Dashboard
Browser → :30901 → MinIO
```

After Ingress — one entry point:
```
Browser → :80 (Ingress) → /api  → API
                        → /     → Dashboard
                        → /minio → MinIO
```

---

### 2. Ingress vs Service

| | Service (NodePort) | Ingress |
|---|---|---|
| Entry points | One port per service | One port for all services |
| Routing | No path routing | Path and host based |
| TLS | No | Yes (with cert-manager) |
| Load balancing | Basic | Advanced (sticky sessions, rate limiting) |
| Use case | Dev, single service | Production, multiple services |

---

### 3. Path-Based Routing

```yaml
rules:
  - host: papyrus.local
    http:
      paths:
        - path: /api(/|$)(.*)      # matches /api, /api/upload, /api/documents
          backend:
            service:
              name: papyrus-api-svc
              port: 8000
        - path: /()(.*)            # matches everything else → dashboard
          backend:
            service:
              name: papyrus-dashboard-svc
              port: 8501
```

The `rewrite-target: /$2` annotation strips the prefix before forwarding:
- Browser requests `/api/upload`
- Ingress strips `/api` prefix
- Forwards `/upload` to the API Service

```mermaid
graph LR
    A["GET /api/upload"] -->|"rewrite /$2"| B["GET /upload → API"]
    C["GET /api/documents"] -->|"rewrite /$2"| D["GET /documents → API"]
    E["GET /"] -->|"no rewrite"| F["GET / → Dashboard"]
```

---

### 4. Host-Based vs Path-Based Routing

Ingress supports both:

```yaml
# Path-based (same host, different paths)
- host: papyrus.local
  http:
    paths:
      - path: /api   → API service
      - path: /      → Dashboard service

# Host-based (different subdomains, different services)
- host: api.papyrus.local  → API service
- host: papyrus.local      → Dashboard service
```

Path-based is simpler for local dev. Host-based is common in production.

---

### 5. /etc/hosts for local dev

In production, `papyrus.example.com` resolves via DNS. Locally, you map the minikube IP manually:

```bash
# Get minikube IP
minikube ip
# → 192.168.49.2

# Add to /etc/hosts
echo "192.168.49.2  papyrus.local" | sudo tee -a /etc/hosts
```

Now `http://papyrus.local` routes to the minikube node, which the Ingress Controller handles.

---

## Files

```
k8s/phase-6/
├── ingress-install.sh    ← enable nginx addon in minikube
└── papyrus-ingress.yaml  ← routing rules
```

---

## Setup and Apply

```bash
# 1. Enable nginx Ingress Controller in minikube
chmod +x k8s/phase-6/ingress-install.sh
./k8s/phase-6/ingress-install.sh

# 2. Add papyrus.local to /etc/hosts
echo "$(minikube ip)  papyrus.local" | sudo tee -a /etc/hosts

# 3. Apply the Ingress rules
kubectl apply -f k8s/phase-6/papyrus-ingress.yaml

# 4. Verify Ingress has an IP
kubectl get ingress
# NAME               HOSTS           ADDRESS         PORTS   AGE
# papyrus-ingress    papyrus.local   192.168.49.2    80      30s

# 5. Test routing
curl http://papyrus.local/api/health
curl http://papyrus.local/api/documents
# Open in browser: http://papyrus.local
```

---

## Hands-on: Add TLS (Self-Signed)

```bash
# Generate a self-signed cert
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
  -keyout papyrus-tls.key \
  -out papyrus-tls.crt \
  -subj "/CN=papyrus.local"

# Store as a Secret
kubectl create secret tls papyrus-tls-secret \
  --key papyrus-tls.key \
  --cert papyrus-tls.crt

# Add TLS to the Ingress
kubectl patch ingress papyrus-ingress --type merge -p '{
  "spec": {
    "tls": [{"hosts": ["papyrus.local"], "secretName": "papyrus-tls-secret"}]
  }
}'

# Access via HTTPS (browser will warn — self-signed)
curl -k https://papyrus.local/api/health
```

---

## What Is NOT Solved Yet

| Problem | Solved in |
|---|---|
| All services in default namespace — no isolation | Phase 7 — Namespaces + RBAC |
| TLS cert expires in 365 days — no auto-renewal | Phase 11 — cert-manager |
| No unified deploy command | Phase 8 — Helm |

---

## Summary

| Concept | What it did for Papyrus |
|---|---|
| **Ingress Controller** | Single entry point for all Papyrus services |
| **Ingress resource** | Routing rules: /api → FastAPI, / → Dashboard, /minio → MinIO |
| **Path-based routing** | Removed the need for separate NodePorts per service |
| **rewrite-target** | Stripped /api prefix before forwarding to the API |
| **Host-based routing** | Enabled papyrus.local as a single vanity URL |
