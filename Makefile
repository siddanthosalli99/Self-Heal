CLUSTER    := self-heal
# Pinned: default node image for kind v0.33.0 (see docs/versions.md)
NODE_IMAGE := kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5

.PHONY: up down reset status

up: ## Create the local kind cluster (no-op if it exists)
	@kind get clusters | grep -qx $(CLUSTER) || \
	  kind create cluster --name $(CLUSTER) --image $(NODE_IMAGE) --config scripts/kind-config.yaml --wait 120s
	kubectl --context kind-$(CLUSTER) get nodes

down: ## Delete the cluster and everything in it
	kind delete cluster --name $(CLUSTER)

reset: down up ## Fresh cluster

status:
	@kind get clusters
	@kubectl --context kind-$(CLUSTER) get nodes,pods -A 2>/dev/null || echo "cluster not running"
