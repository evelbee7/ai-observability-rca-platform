# Kubernetes deployment (k3d / any single-node cluster)

The full platform runs on a single-node cluster. The docker-compose stack
remains the primary local path; these manifests demonstrate the same system
deployed the "real" way.

```bash
# 1. build & import the images into the cluster
docker build -f deploy/docker/python-service.Dockerfile -t rca-platform/python:dev .
docker build -f frontend/Dockerfile -t rca-platform/frontend:dev frontend/
k3d cluster create rca --agents 1
k3d image import rca-platform/python:dev rca-platform/frontend:dev -c rca

# 2. apply everything
kubectl apply -f deploy/k8s/

# 3. wait for pods, then open the UI
kubectl -n rca wait --for=condition=ready pod -l app=api --timeout=300s
kubectl -n rca port-forward svc/frontend 8080:80
```

The LLM is expected at `http://ollama:11434/v1` inside the cluster — apply
`12-ollama.yaml` (needs ~10 GB RAM) or point `LLM_BASE_URL` in
`05-generators`/`08-rca-engine` env at any reachable OpenAI-compatible
endpoint via a patch.

First run note: ClickHouse/Redpanda pods need ~60s to become healthy. The
`db-migrate` Job creates the schema; the ingestion workers idle until data
arrives, and the anomaly detector retries its queries until the tables exist.
