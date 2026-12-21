CLUSTER    := self-heal
# Pinned: default node image for kind v0.33.0 (see docs/versions.md)
NODE_IMAGE := kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5

.PHONY: up down reset status build load deploy app test lint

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

SERVICES := frontend api worker
TAG      ?= dev

build: ## Build the three demo-app images
	for s in $(SERVICES); do docker build --build-arg SERVICE=$$s -t demo-$$s:$(TAG) app/ || exit 1; done

load: ## Copy the images into the kind node (no registry needed locally)
	kind load docker-image --name $(CLUSTER) $(foreach s,$(SERVICES),demo-$(s):$(TAG))

deploy: ## Install/upgrade the demo app into namespace demo
	helm upgrade --install demo-app charts/demo-app --kube-context kind-$(CLUSTER) \
	  -n demo --create-namespace --set image.registry= --set image.tag=$(TAG) --wait --timeout 3m

app: build load deploy ## Build, load and deploy in one go

test: ## Unit tests (needs: python3 -m venv .venv && .venv/bin/pip install -r app/requirements-dev.txt)
	.venv/bin/pytest -q app/tests

lint: ## Same lint CI runs
	.venv/bin/ruff check app/
