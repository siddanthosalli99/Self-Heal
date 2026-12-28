SHELL      := /bin/bash   # for `read -s` in slack-seal
CLUSTER    := self-heal
# Pinned: default node image for kind v0.33.0 (see docs/versions.md)
NODE_IMAGE := kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5

.PHONY: setup demo check secrets up down reset status build test lint gitops argocd-ui seal-backup approvals audit slack-seal groq-seal ollama-up ollama-down \
  cloud-test cloud-bootstrap cloud-up cloud-public cloud-connect cloud-down cloud-leftovers

setup: ## Everything from nothing: check the tools, cluster, platform, passwords, then wait until it is healthy
	@CLUSTER=$(CLUSTER) scripts/setup.sh check
	@$(MAKE) --no-print-directory up gitops secrets
	@python3 scripts/demo.py --context $(CTX) --check --wait 1200
	@echo "Ready. Next: make demo"

demo: ## Break the shop on purpose and watch the platform repair it (about 4 minutes)
	@python3 scripts/demo.py --context $(CTX)

check: ## Is the platform healthy and ready for a demo?
	@python3 scripts/demo.py --context $(CTX) --check

secrets: ## Random passwords for a cluster that can't open the sealed ones in Git (never overwrites a secret)
	@scripts/setup.sh secrets $(CTX)

# Nothing needs ports 80 and 443 yet, so a web server that already uses them is no reason to stop.
up: ## Create the local kind cluster (no-op if it exists)
	@kind get clusters | grep -qx $(CLUSTER) || { \
	  cfg=$$(cat scripts/kind-config.yaml); \
	  if (: < /dev/tcp/127.0.0.1/80) 2>/dev/null || (: < /dev/tcp/127.0.0.1/443) 2>/dev/null; then \
	    echo "Port 80 or 443 is in use, so the cluster won't get them"; cfg=$$(sed '/extraPortMappings/,$$d' scripts/kind-config.yaml); fi; \
	  echo "$$cfg" | kind create cluster --name $(CLUSTER) --image $(NODE_IMAGE) --config - --wait 120s; }
	kubectl --context kind-$(CLUSTER) get nodes

down: ## Delete the cluster and everything in it
	kind delete cluster --name $(CLUSTER)

reset: down up ## Fresh cluster

status:
	@kind get clusters
	@kubectl $(KCTX) get nodes,pods -A 2>/dev/null || echo "cluster not running"

SERVICES := frontend api worker
TAG      ?= dev

build: ## Build the three demo-app images
	for s in $(SERVICES); do docker build --build-arg SERVICE=$$s -t demo-$$s:$(TAG) app/ || exit 1; done

test: ## Unit tests (needs: python3 -m venv .venv && .venv/bin/pip install -r app/requirements-dev.txt -r remediation/engine/requirements-dev.txt -r triage-agent/requirements-dev.txt)
	.venv/bin/pytest -q app/tests
	.venv/bin/pytest -q remediation/engine/tests
	.venv/bin/pytest -q triage-agent/tests
	.venv/bin/pytest -q scripts

lint: ## Same lint CI runs
	.venv/bin/ruff check app/
	.venv/bin/ruff check --config remediation/engine/ruff.toml remediation/engine/
	.venv/bin/ruff check --config triage-agent/ruff.toml triage-agent/
	.venv/bin/ruff check --config remediation/engine/ruff.toml scripts/

# ---- GitOps ----
# Keep ARGOCD_CHART in step with platform/argocd/apps/argocd.yaml. SEALING_KEY lives outside the repo: never commit it.
ARGOCD_CHART := 10.20.12
SEALING_KEY  := $(HOME)/.config/self-heal/sealing-key.json
# Another branch or a fork: `make setup REF=my-branch REPO=https://github.com/me/Self-Heal.git`. Push it first, Argo CD reads GitHub.
GIT_REPO     := https://github.com/siddanthosalli99/Self-Heal.git
REPO         ?= $(GIT_REPO)
REF          ?= main
# Which cluster to talk to. For the AWS one, add CTX=self-heal-cloud to any target below (needs `make cloud-connect`).
CTX          ?= kind-$(CLUSTER)
KCTX         := --context $(CTX)
CLOUD_KUBECONFIG := $(HOME)/.kube/self-heal-cloud.yaml
ifeq ($(CTX),self-heal-cloud)
export KUBECONFIG := $(CLOUD_KUBECONFIG)
endif

gitops: ## Bootstrap Argo CD once; after this, Git is the only way to change the cluster
	@if [ -f $(SEALING_KEY) ]; then kubectl $(KCTX) apply -f $(SEALING_KEY); \
	  else echo "No sealing key backup: this cluster makes its own key, and \`make setup\` or \`make secrets\` makes the passwords"; fi
	@for i in 1 2 3; do \
	  helm upgrade --install argocd argo-cd --repo https://argoproj.github.io/argo-helm --version $(ARGOCD_CHART) \
	    --kube-context $(CTX) -n argocd --create-namespace -f platform/argocd/values.yaml --wait --timeout 15m >/dev/null && break; \
	  [ $$i = 3 ] && exit 1; echo "That failed, often because a download broke off. Trying again"; sleep 10; \
	done; echo "Argo CD: installed"
ifeq ($(REPO) $(REF),$(GIT_REPO) main)
	kubectl $(KCTX) apply -f platform/argocd/root.yaml
else   # root.yaml would put every app back on main, so the apps go in without it
	@! kubectl $(KCTX) -n argocd get application root >/dev/null 2>&1 || { echo "This cluster follows main (application root). Use another one: CLUSTER=self-heal-test"; exit 1; }
	@for f in platform/argocd/apps/*.yaml; do echo ---; sed 's#$(GIT_REPO)#$(REPO)#; s#targetRevision: main$$#targetRevision: $(REF)#' $$f; done | kubectl $(KCTX) apply -f -
endif

argocd-ui: ## Argo CD UI on http://localhost:8080 (shows the password)
	@echo "User admin, password $$(kubectl $(KCTX) -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d)"
	kubectl $(KCTX) -n argocd port-forward svc/argocd-server 8080:80

seal-backup: ## Save the Sealed Secrets private key so `make reset` can still decrypt Git secrets
	@mkdir -p $(dir $(SEALING_KEY))
	kubectl $(KCTX) -n kube-system get secret -l sealedsecrets.bitnami.com/sealed-secrets-key -o json \
	  | jq 'del(.items[].metadata.resourceVersion, .items[].metadata.uid, .items[].metadata.creationTimestamp)' > $(SEALING_KEY)
	chmod 600 $(SEALING_KEY)

# ---- runbook engine ----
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

# ---- AI triage agent ----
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

# ---- AWS (free plan credits only). Sign in first: aws login ----
TF_BOOT    := terraform -chdir=infra/terraform/bootstrap
TF_CLOUD   := terraform -chdir=infra/terraform/cluster
AWS_REGION := ap-south-1

# Own data dir: after `cloud-up`, .terraform remembers the S3 backend and init would sign in to AWS.
cloud-test: export TF_DATA_DIR := .terraform/offline
cloud-test: ## Check the Terraform code offline (creates nothing, needs no AWS account)
	terraform fmt -check -recursive infra/terraform
	$(TF_BOOT) init -backend=false -input=false >/dev/null && $(TF_BOOT) validate
	$(TF_CLOUD) init -backend=false -input=false >/dev/null && $(TF_CLOUD) validate && $(TF_CLOUD) test

cloud-bootstrap: ## Once per account: budget alert + state bucket (shows the plan and asks first)
	$(TF_BOOT) init -input=false
	$(TF_BOOT) apply

cloud-up: ## Create the EC2 + k3s node (shows the plan and asks first). Uses credits until cloud-down
	acct=$$(aws sts get-caller-identity --query Account --output text) && \
	  $(TF_CLOUD) init -input=false -reconfigure -backend-config="bucket=self-heal-tfstate-$$acct"
	$(TF_CLOUD) apply

# Same node and state as cloud-up: going from one to the other replaces the node.
cloud-public: ## Like cloud-up, but open to the internet, 12 hours a day. Uses credits until cloud-down
	acct=$$(aws sts get-caller-identity --query Account --output text) && \
	  $(TF_CLOUD) init -input=false -reconfigure -backend-config="bucket=self-heal-tfstate-$$acct"
	$(TF_CLOUD) apply -var public=true

# Kubernetes has no open port. SSM carries both the kubeconfig and the tunnel to the Kubernetes API.
cloud-connect: ## Fetch the kubeconfig, then hold a tunnel to the cluster open (leave it running)
	@id=$$($(TF_CLOUD) output -raw instance_id) && mkdir -p $(dir $(CLOUD_KUBECONFIG)) && umask 077 && \
	  for i in $$(seq 30); do \
	    aws ssm start-session --region $(AWS_REGION) --target $$id --document-name AWS-StartNonInteractiveCommand \
	      --parameters 'command=["sudo cat /etc/rancher/k3s/k3s.yaml"]' 2>/dev/null | tr -d '\r' \
	      | sed -n '/^apiVersion/,/client-key-data/p' \
	      | sed 's/: default$$/: self-heal-cloud/; s/127.0.0.1:6443/127.0.0.1:16443/' > $(CLOUD_KUBECONFIG); \
	    [ -s $(CLOUD_KUBECONFIG) ] && break; echo "node not ready yet ($$i/30)"; sleep 10; \
	  done; \
	  [ -s $(CLOUD_KUBECONFIG) ] || { echo "Could not read the kubeconfig over SSM"; exit 1; }; \
	  echo "Connected. In another terminal: make gitops CTX=self-heal-cloud"; \
	  aws ssm start-session --region $(AWS_REGION) --target $$id --document-name AWS-StartPortForwardingSession \
	    --parameters portNumber=6443,localPortNumber=16443

cloud-down: ## Delete the cloud cluster, then list anything left that could use credits
	$(TF_CLOUD) destroy
	rm -f $(CLOUD_KUBECONFIG)
	@$(MAKE) --no-print-directory cloud-leftovers

cloud-leftovers: ## Everything billable we could have left behind in the region (all three should be empty)
	@echo "Instances:";   aws ec2 describe-instances --region $(AWS_REGION) --filters Name=instance-state-name,Values=pending,running,stopping,stopped --query 'Reservations[].Instances[].[InstanceId,InstanceType,State.Name]' --output text
	@echo "Disks:";       aws ec2 describe-volumes --region $(AWS_REGION) --query 'Volumes[].[VolumeId,Size,State]' --output text
	@echo "Elastic IPs:"; aws ec2 describe-addresses --region $(AWS_REGION) --query 'Addresses[].[PublicIp,AllocationId]' --output text
