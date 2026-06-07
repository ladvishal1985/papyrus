#!/bin/bash
# Enable nginx Ingress Controller in minikube

minikube addons enable ingress

echo "Waiting for ingress-nginx controller to be ready..."
kubectl wait --namespace ingress-nginx \
  --for=condition=ready pod \
  --selector=app.kubernetes.io/component=controller \
  --timeout=90s

echo ""
echo "Ingress controller ready."
echo ""
echo "Get minikube IP:"
echo "  minikube ip"
echo ""
echo "Add this line to /etc/hosts (replace <MINIKUBE_IP>):"
echo "  <MINIKUBE_IP>  papyrus.local"
echo ""
echo "Then apply the Ingress:"
echo "  kubectl apply -f k8s/phase-6/papyrus-ingress.yaml"
echo ""
echo "Access at:"
echo "  http://papyrus.local        → dashboard"
echo "  http://papyrus.local/api    → FastAPI"
echo "  http://papyrus.local/minio  → MinIO console"
