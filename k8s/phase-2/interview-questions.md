# Phase 2 — Interview Questions: ConfigMaps and Secrets

---

## Conceptual

**Q: What's the difference between a ConfigMap and a Secret?**

A ConfigMap stores non-sensitive key-value pairs (hostnames, log levels, stream names). A Secret stores sensitive values (passwords, API keys, TLS certs). Both can be injected into pods as env vars or mounted as files. The difference is intent and access control — Secrets can be restricted with RBAC, and some tooling treats them differently (e.g. they don't appear in `describe` output by default).

---

**Q: Is a Kubernetes Secret actually secure? Why or why not?**

No, not by default. Secret values are base64-encoded, not encrypted. Base64 is just encoding — anyone with `kubectl` access can decode a Secret in seconds:

```bash
kubectl get secret papyrus-secrets -o jsonpath='{.data.POSTGRES_PASSWORD}' | base64 -d
```

For real security you need:
- Encryption at rest (etcd encryption config)
- External secret management: Sealed Secrets, HashiCorp Vault, or cloud KMS (AWS Secrets Manager, GCP Secret Manager)

---

**Q: How do you make Secrets actually secure in production?**

1. **Sealed Secrets** — encrypt the Secret with a public key; only the in-cluster controller can decrypt it. Safe to commit to git.
2. **HashiCorp Vault** — secrets stored in Vault, injected into pods at runtime via a sidecar or init container.
3. **Cloud KMS integration** — AWS Secrets Manager / GCP Secret Manager synced into the cluster via an operator (e.g. External Secrets Operator).
4. **etcd encryption at rest** — encrypts all Secret objects stored in etcd (but doesn't help if someone has kubectl access).

---

**Q: What's the difference between `envFrom` and `env.valueFrom`? When would you use each?**

`envFrom` injects **all** keys from a ConfigMap or Secret as env vars in one go:

```yaml
envFrom:
  - configMapRef:
      name: papyrus-config
  - secretRef:
      name: papyrus-secrets
```

`env.valueFrom` injects a **single specific key**:

```yaml
env:
  - name: POSTGRES_PASSWORD
    valueFrom:
      secretKeyRef:
        name: papyrus-secrets
        key: POSTGRES_PASSWORD
```

Use `envFrom` for workers/API that need all config. Use `valueFrom` when a container only needs one or two specific values (e.g. the postgres container only needs `POSTGRES_PASSWORD`, not the whole ConfigMap).

---

**Q: What's `stringData` vs `data` in a Secret?**

`data` requires values to be pre-encoded in base64 by you before writing the YAML:

```yaml
data:
  POSTGRES_PASSWORD: cGFweXJ1cw==   # you ran: echo -n "papyrus" | base64
```

`stringData` accepts plaintext — Kubernetes encodes it for you:

```yaml
stringData:
  POSTGRES_PASSWORD: "papyrus"      # Kubernetes handles the base64
```

Both produce the same result inside the cluster. `stringData` is more convenient when writing by hand. `data` is typical when Secrets are generated programmatically or exported via `kubectl get secret -o yaml`.

---

## Practical

**Q: If you update a ConfigMap, do running pods automatically see the new value?**

No — env vars are set at pod startup and don't update live. To pick up a ConfigMap change you need to restart the pods:

```bash
kubectl rollout restart deployment/papyrus-api
```

**Exception:** if the ConfigMap is mounted as a **file** (not env vars), Kubernetes does update the file contents live (within ~1 minute). But the application still needs to watch and reload the file itself.

---

**Q: If the same key exists in both a ConfigMap and a Secret referenced via `envFrom`, which wins?**

The **last one listed** wins. `envFrom` sources are applied in order, so later entries override earlier ones:

```yaml
envFrom:
  - configMapRef:
      name: papyrus-config    # applied first
  - secretRef:
      name: papyrus-secrets   # applied second — wins on key conflicts
```

---

**Q: How would you inject only one key from a Secret into a pod, not all of them?**

Use `env.valueFrom.secretKeyRef`:

```yaml
env:
  - name: POSTGRES_PASSWORD
    valueFrom:
      secretKeyRef:
        name: papyrus-secrets
        key: POSTGRES_PASSWORD
```

---

## Debugging

**Q: What does `CrashLoopBackOff` mean?**

It means the container started, crashed, and Kubernetes is retrying it repeatedly with increasing delays (10s, 20s, 40s... up to 5 minutes). Kubernetes keeps retrying because it doesn't know whether the crash is temporary (e.g. a dependency not ready yet) or permanent (e.g. a bug in your code).

The backoff prevents a broken pod from hammering a downstream service.

---

**Q: What's the first thing you do when you see `CrashLoopBackOff`?**

Read the logs:

```bash
kubectl logs <pod-name>
# or for a deployment:
kubectl logs deployment/papyrus-api
```

`CrashLoopBackOff` tells you the pod is crashing — it does not tell you why. The actual error is always in the logs. Never guess; always read the logs first.

---

**Q: What are the common causes of `CrashLoopBackOff`?**

1. **Dependency not reachable** — app tries to connect to a database, cache, or external service that doesn't exist yet (e.g. `POSTGRES_HOST: postgres` but no postgres Service in the cluster)
2. **Missing env var or bad config** — app fails to start because a required value is missing or wrong
3. **Application bug** — a crash in startup code (e.g. during DB migration, schema creation)
4. **OOMKilled** — container ran out of memory and was killed by Kubernetes
5. **Wrong command** — the container entrypoint/command is incorrect

---

**Q: How do you tell if a pod crashed due to `OOMKilled` vs an application error?**

```bash
kubectl describe pod <pod-name>
```

Look at the `Last State` section — it shows the exit code and reason:

```
Last State:  Terminated
  Reason:    OOMKilled     ← out of memory
  Exit Code: 137
```

vs

```
Last State:  Terminated
  Reason:    Error
  Exit Code: 1             ← application error, check logs
```

---

**Q: A pod is in `CrashLoopBackOff` and `kubectl logs` shows nothing. Why?**

The container may be crashing so fast that there's no output, or it already restarted and you're looking at the current (empty) attempt. Use `--previous` to get logs from the last crashed instance:

```bash
kubectl logs <pod-name> --previous
```

---

## Scenario-based

**Q: A developer accidentally committed a Secret YAML to git. What do you do?**

1. **Rotate the credential immediately** — the secret is compromised regardless of whether you delete the file, because git history is permanent.
2. Delete the file from git history (e.g. `git filter-repo`) — but treat this as hygiene, not security, since the secret was already exposed.
3. Audit whether the credential was accessed maliciously.
4. Going forward, use Sealed Secrets or a secrets manager so plaintext credentials never touch git.

---

**Q: You need different database passwords in dev, staging, and prod. How do you manage that with Secrets?**

Options:
1. **Namespaces** — deploy a `papyrus-secrets` Secret into each namespace (`dev`, `staging`, `prod`) with environment-specific values. Deployments reference the same name; the namespace provides isolation.
2. **Helm values** — pass different values files per environment; Helm renders the Secret with the right values at deploy time.
3. **External Secrets Operator** — each environment pulls from its own path in Vault or AWS Secrets Manager. No secrets in the cluster manifests at all.
