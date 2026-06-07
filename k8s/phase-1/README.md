# Phase 1 — kubectl Basics + First Deployment

## Problem Statement

In Docker Compose, running the Papyrus API is a single line:

```bash
docker compose up api
```

Docker handles everything — networking, restarts, port binding. But Docker Compose
has no concept of self-healing, rolling updates, or running across multiple machines.

**The problem:** If the API container crashes, Docker restarts it on the same machine.
If the machine dies, the API dies. There is no way to spread load across nodes,
roll out updates without downtime, or automatically replace unhealthy instances.

**The goal of this phase:** Run the same Papyrus API inside Kubernetes so it:
- Runs as 2 replicas (if one crashes, the other keeps serving traffic)
- Restarts automatically if it crashes
- Can be updated without downtime
- Is accessible from your browser via minikube

---

## Concepts Introduced

### 1. Pod

The smallest deployable unit in Kubernetes. A Pod wraps one or more containers
that share a network namespace and storage. In most cases, one Pod = one container.

```mermaid
graph TD
    Pod["🟦 Pod\n(papyrus-api-7f4b-abc)"]
    Container["📦 Container\nimage: papyrus:latest\ncmd: uvicorn\nport: 8000"]
    Network["🌐 Network Namespace\nIP: 10.244.0.5"]
    Pod --> Container
    Pod --> Network
```

You rarely create Pods directly — you let a Deployment manage them.

---

### 2. Deployment + ReplicaSet

A Deployment tells Kubernetes: *"I want 2 copies of this Pod always running."*
It creates a **ReplicaSet** which creates and monitors the actual Pods.

```mermaid
graph TD
    D["📋 Deployment\nname: papyrus-api\nreplicas: 2"]
    RS["🔁 ReplicaSet\ndesired: 2\ncurrent: 2"]
    P1["🟦 Pod 1\npapyrus-api-7f4b-abc\nRunning ✓"]
    P2["🟦 Pod 2\npapyrus-api-7f4b-xyz\nRunning ✓"]

    D -->|owns| RS
    RS -->|creates & watches| P1
    RS -->|creates & watches| P2
```

**What happens when a Pod crashes:**

```mermaid
sequenceDiagram
    participant RS as ReplicaSet
    participant P1 as Pod 1 (dead)
    participant P3 as Pod 3 (new)

    P1->>P1: crashes ❌
    RS->>RS: detects actual=1, desired=2
    RS->>P3: creates new Pod
    P3->>P3: ContainerCreating → Running ✓
    RS->>RS: actual=2, desired=2 ✅
```

---

### 3. Service

Pods have random IPs that change every restart. A Service gives a **stable
DNS name and IP** that always routes to healthy Pods.

**Why do Pods get random IPs?**

When a Pod is created, Kubernetes assigns it an IP from the cluster's internal
network range (e.g. `10.244.0.x`). When that Pod dies and a new one is created —
even by the same Deployment — it is a **brand new Pod**, not the same one restarted.
It gets a fresh IP from the pool.

```mermaid
sequenceDiagram
    participant RS as ReplicaSet
    participant P1 as Pod 1
    participant P2 as Pod 2 (replacement)

    RS->>P1: creates → assigned 10.244.0.5
    Note over P1: Running at 10.244.0.5
    P1->>P1: crashes ❌
    RS->>P2: creates new Pod
    P2->>P2: assigned 10.244.0.9 (different IP)
    Note over P2: Running at 10.244.0.9
```

**Why Kubernetes doesn't preserve the IP:**
- IPs are allocated from a pool managed by the network plugin (CNI)
- A dead Pod releases its IP back to the pool
- The replacement Pod is a completely new object — no memory of the previous IP
- Kubernetes intentionally treats Pods as **disposable** — you're not supposed to care which specific Pod is running

**Why this matters for Papyrus:**

If the parser worker called the API directly using its Pod IP:
```
parser → http://10.244.0.5:8000  ← hardcoded Pod IP
```
After the API Pod restarts, `10.244.0.5` no longer exists. The parser breaks.

A Service solves this by sitting in front of the Pods with a stable DNS name
that never changes regardless of how many times the Pods behind it are replaced:
```
parser → http://papyrus-api-svc:8000  ← always works
```

```mermaid
graph LR
    Browser["🌍 Browser\nlocalhost:30800"]
    SVC["⚙️ Service\npapyrus-api-svc\nNodePort: 30800\nClusterIP: 10.96.45.123"]
    P1["🟦 Pod 1\n10.244.0.5:8000"]
    P2["🟦 Pod 2\n10.244.0.6:8000"]

    Browser -->|NodePort| SVC
    SVC -->|load balances| P1
    SVC -->|load balances| P2
```

Three Service types used in this project:

| Type | Accessible from | Used for |
|---|---|---|
| `ClusterIP` | Inside cluster only | Internal service-to-service calls |
| `NodePort` | Outside via node IP + port | Dev/local access via minikube |
| `LoadBalancer` | Public IP via cloud provider | Production external access |

---

### 4. How it all fits together

```mermaid
graph TD
    subgraph "Your Machine"
        Browser["🌍 Browser"]
        Kubectl["⌨️ kubectl apply"]
    end

    subgraph "Minikube Cluster"
        subgraph "Deployment: papyrus-api"
            RS["🔁 ReplicaSet\ndesired: 2"]
            P1["🟦 Pod 1\nuvicorn :8000"]
            P2["🟦 Pod 2\nuvicorn :8000"]
            RS --> P1
            RS --> P2
        end
        SVC["⚙️ Service\nNodePort 30800"]
    end

    Kubectl -->|creates| RS
    Browser -->|":30800"| SVC
    SVC --> P1
    SVC --> P2
```

---

## Prerequisites

### Understanding `eval $(minikube docker-env)`

This is the most important setup step — and the most confusing. Here's why it exists.

**The problem — two separate Docker daemons:**

```mermaid
graph TD
    subgraph "Your Mac (host)"
        Terminal["⌨️ Terminal\ndocker build ..."]
        HostDocker["🐳 Mac Docker Daemon\nStores images HERE"]
    end

    subgraph "Minikube VM"
        K8s["☸️ Kubernetes"]
        MiniDocker["🐳 Minikube Docker Daemon\nPulls images from HERE"]
        Pod["🟦 Pod"]
    end

    Terminal -->|"talks to"| HostDocker
    K8s -->|"creates"| Pod
    Pod -->|"needs image from"| MiniDocker

    HostDocker -.-x|"❌ minikube cannot\nsee this image"| MiniDocker
```

When you run `docker build` normally, the image lands in **Mac's Docker daemon**.
But when Kubernetes creates a Pod inside minikube, it pulls the image from
**minikube's Docker daemon** — a completely separate process inside the VM.

---

**The fix — `eval $(minikube docker-env)`:**

```mermaid
graph TD
    subgraph "Step 1 — minikube docker-env prints env vars"
        CMD["$ minikube docker-env"]
        OUTPUT["export DOCKER_HOST=tcp://192.168.49.2:2376\nexport DOCKER_TLS_VERIFY=1\nexport DOCKER_CERT_PATH=~/.minikube/certs"]
        CMD --> OUTPUT
    end

    subgraph "Step 2 — eval executes those exports in your shell"
        EVAL["$ eval $(minikube docker-env)"]
        SHELL["Your shell now has\nDOCKER_HOST=tcp://192.168.49.2:2376"]
        EVAL --> SHELL
    end
```

After `eval`, your terminal's `docker` CLI points at minikube's daemon:

```mermaid
graph TD
    subgraph "After eval"
        Terminal["⌨️ Terminal\ndocker build ..."]
        MiniDocker["🐳 Minikube Docker Daemon\nImage lands HERE ✓"]
        K8s["☸️ Kubernetes"]
        Pod["🟦 Pod"]

        Terminal -->|"now talks to"| MiniDocker
        K8s -->|"creates"| Pod
        Pod -->|"finds image ✓"| MiniDocker
    end
```

**In plain English:**
- `minikube docker-env` → prints shell commands that redirect Docker to minikube
- `eval` → runs those printed commands in your current shell session
- Result → `docker build` now builds directly inside minikube, so Kubernetes can find the image

```bash
# Before eval — builds on Mac Docker (minikube can't see it)
docker build -t papyrus:latest .

# Run eval first
eval $(minikube docker-env)

# After eval — builds inside minikube Docker (Kubernetes can see it)
docker build -t papyrus:latest .

# Undo — go back to Mac Docker
eval $(minikube docker-env --unset)
```

> **Note:** `eval $(minikube docker-env)` only affects your **current terminal session**.
> If you open a new tab, you need to run it again.

---

### Setup Steps

```bash
# 1. Confirm minikube is running
minikube status

# 2. Confirm kubectl is connected to minikube
kubectl config current-context
# Expected: minikube

# 3. Point Docker at minikube's daemon
eval $(minikube docker-env)

# 4. Build the Papyrus image inside minikube
docker build -t papyrus:latest /Users/vishallad/code/personal/papyrus

# 5. Confirm the image is visible inside minikube
docker images | grep papyrus
# Expected: papyrus   latest   abc123   ...
```

---

## Implementation

### Step 1 — Deployment manifest

`k8s/phase-1/api-deployment.yaml`

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: papyrus-api
  labels:
    app: papyrus-api
spec:
  replicas: 2                        # run 2 copies of the API
  selector:
    matchLabels:
      app: papyrus-api               # Deployment manages Pods with this label
  template:
    metadata:
      labels:
        app: papyrus-api             # label applied to every Pod created
    spec:
      containers:
        - name: api
          image: papyrus:latest
          imagePullPolicy: Never     # use local image, don't pull from Docker Hub
          command: ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
          ports:
            - containerPort: 8000
          env:
            # Hardcoded for Phase 1 — Phase 2 moves these to ConfigMap/Secret
            - name: POSTGRES_HOST
              value: "localhost"
            - name: REDIS_HOST
              value: "localhost"
            - name: MINIO_ENDPOINT
              value: "http://localhost:9000"
            - name: LOG_LEVEL
              value: "INFO"
          readinessProbe:            # traffic only sent here when this passes
            httpGet:
              path: /health
              port: 8000
            initialDelaySeconds: 5
            periodSeconds: 10
          livenessProbe:             # pod restarted if this fails
            httpGet:
              path: /health
              port: 8000
            initialDelaySeconds: 15
            periodSeconds: 20
```

### Step 2 — Service manifest

`k8s/phase-1/api-service.yaml`

```yaml
apiVersion: v1
kind: Service
metadata:
  name: papyrus-api-svc
spec:
  type: NodePort
  selector:
    app: papyrus-api                 # routes to Pods with this label
  ports:
    - protocol: TCP
      port: 8000                     # port on the Service
      targetPort: 8000               # port on the Pod
      nodePort: 30800                # external port (must be 30000–32767)
```

**Port flow:**

```mermaid
graph LR
    Browser["Browser\n:30800"]
    Node["Minikube Node\n:30800"]
    SVC["Service\nport: 8000"]
    Pod["Pod\ncontainerPort: 8000"]

    Browser --> Node
    Node --> SVC
    SVC --> Pod
```

### Step 3 — Apply and verify

```bash
# Apply manifests
kubectl apply -f k8s/phase-1/

# Watch pods come up
kubectl get pods -w

# Check deployment
kubectl get deployments

# Get browser URL
minikube service papyrus-api-svc --url

# Hit the health endpoint
curl $(minikube service papyrus-api-svc --url)/health
```

---

## Hands-on: Watch Self-Healing

Open two terminals:

**Terminal 1** — watch pods:
```bash
kubectl get pods -w
```

**Terminal 2** — kill a pod:
```bash
kubectl delete pod <paste-any-pod-name-here>
```

**Expected output in Terminal 1:**
```
NAME                         READY   STATUS
papyrus-api-7f4b-abc12       1/1     Running
papyrus-api-7f4b-abc12       1/1     Terminating   ← you deleted it
papyrus-api-7f4b-new99       0/1     Pending       ← ReplicaSet noticed
papyrus-api-7f4b-new99       1/1     Running       ← back to 2 replicas
```

---

## Key kubectl Commands

```bash
kubectl apply -f <file-or-dir>       # create or update resources
kubectl get pods / deployments / svc # list resources
kubectl describe pod <name>          # full detail — events, probes, volumes
kubectl logs <pod-name> -f           # stream logs
kubectl logs -l app=papyrus-api -f   # stream logs from ALL matching pods
kubectl exec -it <pod-name> -- bash  # shell into a pod
kubectl port-forward svc/papyrus-api-svc 8000:8000  # tunnel without NodePort
kubectl get pods -w                  # watch changes in real time
kubectl diff -f k8s/phase-1/        # see what would change before applying
kubectl delete -f k8s/phase-1/      # tear everything down
```

---

## What Is NOT Solved Yet

| Problem | Solved in |
|---|---|
| Passwords hardcoded in manifest | Phase 2 — ConfigMap + Secret |
| API can't reach Postgres or Redis | Phase 3 — StatefulSets |
| Data lost when pod restarts | Phase 3 — PersistentVolumeClaims |
| Only accessible via NodePort | Phase 6 — Ingress |
| Scales manually only | Phase 5 — HPA + KEDA |
| One broken deploy takes everything down | Phase 8 — Helm rollback |

---

## Summary

| Concept | What it did for Papyrus |
|---|---|
| **Pod** | Ran the uvicorn process in an isolated container |
| **Deployment** | Kept 2 API replicas running, enabled zero-downtime updates |
| **ReplicaSet** | Automatically replaced a crashed API pod |
| **Service (NodePort)** | Gave the API a stable address accessible from the browser |
| **Readiness probe** | Prevented traffic from reaching the pod before it was ready |
| **Liveness probe** | Restarted the pod if `/health` started failing |
| **eval $(minikube docker-env)** | Redirected Docker CLI to minikube's daemon so images are visible to Kubernetes |
