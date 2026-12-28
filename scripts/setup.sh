#!/usr/bin/env bash
# The two halves of `make setup` that aren't a plain command.
#   setup.sh check             are the tools, Docker and memory there?
#   setup.sh secrets CONTEXT   random passwords, only where this cluster can't open the ones in Git
set -euo pipefail

bad=0
need() {
  command -v "$1" >/dev/null || { echo "MISSING  $1: $2"; bad=1; }
}

check() {
  need docker  "https://docs.docker.com/engine/install/"
  need kind    "https://kind.sigs.k8s.io/docs/user/quick-start/#installation"
  need kubectl "https://kubernetes.io/docs/tasks/tools/"
  need helm    "https://helm.sh/docs/intro/install/"
  need openssl "install it with your package manager"
  need python3 "install it with your package manager (3.9 or newer, no extra packages)"
  if [ "$bad" = 1 ]; then echo "Install what is missing, then run it again."; exit 1; fi

  local mem arch
  mem=$(docker info --format '{{.MemTotal}}' 2>/dev/null) || mem=0
  if [ "${mem:-0}" = 0 ]; then
    echo "Docker is installed, but it isn't running or you may not use it. Try: docker info"; exit 1
  fi
  if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
    echo "Tools: OK. The cluster $CLUSTER exists already and is kept."; return
  fi
  arch=$(docker info --format '{{.Architecture}}')
  if [ "$arch" != x86_64 ] && [ "$arch" != amd64 ]; then
    echo "The images are built for x86-64 only, and this Docker runs on $arch."; exit 1
  fi
  # The platform uses about 4 GB. On Linux, what is free now counts; elsewhere, Docker's own limit.
  if [ -r /proc/meminfo ]; then mem=$(awk '/MemAvailable/ {printf "%d", $2 * 1024}' /proc/meminfo); fi
  mem=$((mem / 1024 / 1024))
  if [ "$mem" -lt 5000 ]; then
    echo "Docker can use $mem MB of memory, and about 5000 MB is needed."
    echo "Close something, or give Docker Desktop more memory in its settings."; exit 1
  fi
  echo "Tools: OK. Memory available: $mem MB."
}

random() { openssl rand -hex 16; }

# The secrets in Git are sealed for the author's clusters. The controller decides, not this script: a random one is
# made only after it said that it can't open the sealed one, and only if no secret with that name exists.
# `create` (not `apply`) fails if the secret appeared in the meantime, so nothing is ever overwritten.
secret() {   # namespace, name, then key=value lines on stdin
  local ns=$1 name=$2 values synced
  values=$(cat)
  for _ in $(seq 180); do
    if kubectl --context "$CTX" -n "$ns" get secret "$name" >/dev/null 2>&1; then
      echo "Secret $ns/$name: there already, kept"; return
    fi
    synced=$(kubectl --context "$CTX" -n "$ns" get sealedsecret "$name" \
      -o jsonpath='{.status.conditions[?(@.type=="Synced")].status}' 2>/dev/null || true)
    if [ "$synced" = False ]; then
      # On stdin, so that no password is ever on a command line or in a file
      kubectl --context "$CTX" -n "$ns" create secret generic "$name" --from-env-file=/dev/stdin <<<"$values" >/dev/null
      echo "Secret $ns/$name: made with random passwords, for this cluster only"; return
    fi
    sleep 5
  done
  echo "Secret $ns/$name: Argo CD didn't get this far in 15 minutes."
  echo "Look at: kubectl --context $CTX -n argocd get applications"; exit 1
}

case ${1:-} in
  check) check ;;
  secrets)
    CTX=$2
    printf 'password=%s\napp-password=%s\n' "$(random)" "$(random)" | secret demo postgres
    printf 'admin-user=admin\nadmin-password=%s\n' "$(random)" | secret monitoring grafana-admin ;;
  *) echo "usage: $0 check | secrets CONTEXT"; exit 2 ;;
esac
