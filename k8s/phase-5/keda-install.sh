#!/bin/bash
# Install KEDA via Helm
# Run once per cluster — not per app deployment

helm repo add kedacore https://kedacore.github.io/charts
helm repo update

helm install keda kedacore/keda \
  --namespace keda \
  --create-namespace \
  --wait

echo ""
echo "KEDA installed. Verify:"
echo "  kubectl get pods -n keda"
echo "  kubectl get crds | grep keda"
