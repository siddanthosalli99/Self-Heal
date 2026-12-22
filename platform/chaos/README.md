# Chaos testing (Phase 8)

Chaos Mesh breaks the demo app on purpose; `gameday.py` measures how long it takes to notice (MTTD) and to recover (MTTR).
Each file in `experiments/` starts with its hypothesis. Numbers: `docs/results.md`. Raw runs: `results.jsonl`.

## Install and remove (Git only)

Chaos Mesh is not left running: its daemon is privileged and it uses RAM. Its Argo CD app is parked in this folder.

```bash
git mv platform/chaos/chaos-mesh.yaml platform/argocd/apps/    # commit + push = install
git mv platform/argocd/apps/chaos-mesh.yaml platform/chaos/    # commit + push = uninstall
```

Argo CD leaves the (empty) CRDs and the namespace behind. After the uninstall:

```bash
kubectl get crd -o name | grep 'chaos-mesh.org$' | xargs kubectl delete && kubectl delete ns chaos-mesh
```

It can only touch the `demo` namespace (`clusterScoped: false`, so its RBAC is a RoleBinding there).

## Run a game day

One experiment at a time (they share the app), 3–10 min each:

```bash
.venv/bin/python platform/chaos/gameday.py network-delay            # the platform heals on its own
.venv/bin/python platform/chaos/gameday.py network-delay --manual   # no automation, for comparison
```

- `--manual` puts a time-limited silence in Alertmanager. Alerts still fire (so MTTD is measured), but the engine never hears them.
- The engine's own limits apply: 10 min cooldown per service, 6 actions an hour. Leave gaps, or a fix is blocked and the run is not comparable (`engine` in the result shows it).
- Stop everything by hand: `kubectl -n demo delete podchaos,networkchaos,stresschaos --all`.
