SHELL      := /bin/bash   # for `read -s` in slack-seal
CLUSTER    := self-heal
# Pinned: default node image for kind v0.33.0 (see docs/versions.md)
NODE_IMAGE := kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5

.PHONY: up down reset status build test lint gitops argocd-ui seal-backup approvals audit slack-seal groq-seal ollama-up ollama-down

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

test: ## Unit tests (needs: python3 -m venv .venv && .venv/bin/pip install -r app/requirements-dev.txt -r remediation/engine/requirements-dev.txt -r triage-agent/requirements-dev.txt)
	.venv/bin/pytest -q app/tests
	.venv/bin/pytest -q remediation/engine/tests
	.venv/bin/pytest -q triage-agent/tests

lint: ## Same lint CI runs
	.venv/bin/ruff check app/
	.venv/bin/ruff check --config remediation/engine/ruff.toml remediation/engine/
	.venv/bin/ruff check --config triage-agent/ruff.toml triage-agent/

# ---- Phase 3: GitOps ----
# Keep ARGOCD_CHART in step with platform/argocd/apps/argocd.yaml. SEALING_KEY lives outside the repo: never commit it.
ARGOCD_CHART := 10.20.12
SEALING_KEY  := $(HOME)/.config/self-heal/sealing-key.json
KCTX         := --context kind-$(CLUSTER)

gitops: ## Bootstrap Argo CD once; after this, Git is the only way to change the cluster
	@if [ -f $(SEALING_KEY) ]; then kubectl $(KCTX) apply -f $(SEALING_KEY); \
	  else echo "No sealing key backup: a new key will be made and sealed secrets in Git must be re-sealed"; fi
	helm upgrade --install argocd argo-cd --repo https://argoproj.github.io/argo-helm --version $(ARGOCD_CHART) \
	  --kube-context kind-$(CLUSTER) -n argocd --create-namespace -f platform/argocd/values.yaml --wait --timeout 5m
	kubectl $(KCTX) apply -f platform/argocd/root.yaml
	@echo "Admin password: $$(kubectl $(KCTX) -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d)"

argocd-ui: ## Argo CD UI on http://localhost:8080 (user: admin)
	kubectl $(KCTX) -n argocd port-forward svc/argocd-server 8080:80

seal-backup: ## Save the Sealed Secrets private key so `make reset` can still decrypt Git secrets
	@mkdir -p $(dir $(SEALING_KEY))
	kubectl $(KCTX) -n kube-system get secret -l sealedsecrets.bitnami.com/sealed-secrets-key -o json \
	  | jq 'del(.items[].metadata.resourceVersion, .items[].metadata.uid, .items[].metadata.creationTimestamp)' > $(SEALING_KEY)
	chmod 600 $(SEALING_KEY)

# ---- Phase 6: runbook engine ----
approvals: ## Approval page for risky fixes: open the link from Slack (or the engine log) while this runs
	kubectl $(KCTX) -n remediation port-forward svc/runbook-engine 8090:8080

audit: ## Last 30 audit log entries
	kubectl $(KCTX) -n remediation exec deploy/runbook-engine -- tail -n 30 /data/audit.jsonl

slack-seal: ## Seal your Slack webhook URL into the engine chart (asked for, never shown or put on a command line)
	@read -rsp "Paste Slack webhook URL (hidden): " url; echo; \
	  case "$$url" in https://hooks.slack.com/*) ;; *) echo "That doesn't look like a Slack webhook URL"; exit 1;; esac; \
	  printf %s "$$url" | kubectl $(KCTX) create secret generic slack-webhook -n remediation --from-file=url=/dev/stdin --dry-run=client -o yaml \
	  | kubeseal --context kind-$(CLUSTER) --controller-namespace kube-system --controller-name sealed-secrets-controller -o yaml \
	  > charts/runbook-engine/templates/slack-sealed-secret.yaml
	@echo "Sealed: charts/runbook-engine/templates/slack-sealed-secret.yaml (encrypted, safe to commit)"

# ---- Phase 7: AI triage agent ----
groq-seal: ## Seal your free Groq API key into the agent chart (asked for, never shown or put on a command line)
	@read -rsp "Paste Groq API key (hidden): " key; echo; \
	  case "$$key" in gsk_*) ;; *) echo "That doesn't look like a Groq key (gsk_...)"; exit 1;; esac; \
	  printf %s "$$key" | kubectl $(KCTX) create secret generic groq-api-key -n remediation --from-file=key=/dev/stdin --dry-run=client -o yaml \
	  | kubeseal --context kind-$(CLUSTER) --controller-namespace kube-system --controller-name sealed-secrets-controller -o yaml \
	  > charts/triage-agent/templates/groq-sealed-secret.yaml
	@echo "Sealed: charts/triage-agent/templates/groq-sealed-secret.yaml (encrypted, safe to commit)"

# Local model for the agent eval (offline fallback). Runs in Docker, bound to localhost, capped at 4 GB RAM.
# Start it only when needed: it competes with the cluster for RAM. Model data stays in the `ollama` volume.
OLLAMA_IMAGE := ollama/ollama:0.40.25@sha256:d77166071334b4e4f1047054cbf9492e444b2d34dcd4b4dea571ef3aeeed896d
OLLAMA_MODEL := qwen2.5:3b

ollama-up: ## Start the local model (first run downloads ~2 GB)
	@docker start ollama 2>/dev/null || docker run -d --name ollama -p 127.0.0.1:11434:11434 --memory 4g \
	  -v ollama:/root/.ollama $(OLLAMA_IMAGE)
	@until docker exec ollama ollama list >/dev/null 2>&1; do sleep 1; done   # server takes a moment
	docker exec ollama ollama pull $(OLLAMA_MODEL)

ollama-down: ## Stop it and free the RAM (keeps the downloaded model)
	docker stop ollama
