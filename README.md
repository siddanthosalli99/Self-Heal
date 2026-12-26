# Self-Heal: a Kubernetes platform that fixes itself, safely

This platform deploys code, notices when something breaks, works out why, and applies a fix from a short approved list. Risky fixes wait for a human. An AI agent helps with the diagnosis, but it can never run a command.

<a href="https://youtu.be/EfQffGkd3yE"><img src="docs/images/video.png" width="640" alt="Watch the Self-Heal video on YouTube"></a>

**[▶ Watch the video](https://youtu.be/EfQffGkd3yE)**: a real recording of a slow API being repaired, a bad release rolled back, a risky fix waiting for my approval, and the same platform on AWS. No voice, only captions.

It runs on a laptop with [kind](https://kind.sigs.k8s.io/), and the same Git repo rebuilds it on AWS (k3s on one EC2 instance). **It costs nothing to run**: everything is open source or on a free tier that doesn't need payment.

The small shop app inside it (frontend, API, worker) is only a test patient. It has switches that break it on purpose.

My second project, [Launchpad](https://github.com/siddant-launchpad/launchpad) ([video](https://youtu.be/jIGNHfFhl0s)), uses this healer for the services it creates.

## What it does

| Situation | What happens |
|---|---|
| Normal deploy | GitHub Actions tests, builds and scans the image, then writes the new tag to Git. Argo CD deploys it |
| Bad deploy | Half the pods get the new version. If errors or latency rise, it rolls back on its own |
| Something breaks in production | An alert fires, the AI agent investigates, the runbook engine checks the proposed fix, runs it, and confirms that the alert cleared |
| The fix is risky, or the AI disagrees with the rules | A Slack message links to an approval page. The link works once and expires after 12 minutes |

```mermaid
flowchart TB
  push[Code push] --> ci[CI: test, scan, build]
  ci --> git[(Git)]
  git --> argo[Argo CD]
  argo -->|canary| app[Demo app]
  app --> obs[Prometheus + Loki]
  obs -->|alert| engine[Runbook engine]
  engine <-->|diagnosis| ai[AI triage agent<br/>read-only]
  engine -->|risky?| human[Approval via Slack]
  human --> engine
  engine -->|fix, then verify| app
  engine --> audit[(Audit log)]
```

The full diagram and the safety boundaries are in [docs/architecture.md](docs/architecture.md).

## Results

Measured on real injected failures. Method and raw data: [docs/results.md](docs/results.md). Everything that failed is in the [live test report](docs/live-test-report.md).

**Does it heal itself?** Three runs per fault, counted in seconds from the moment it is switched on. "Usable" = the page loads in under 1 s and stays that way (for the worker: the queue drains).

| Fault | Alert fires | Usable again | Healed without a human | By |
|---|---|---|---|---|
| API errors | 102–110 s | 110–119 s | 3 of 3 | Runbook engine |
| API slow | 98–111 s | 107–118 s | 3 of 3 | Runbook engine |
| Database connections used up | 83–95 s | 101–102 s | 3 of 3 | Runbook engine |
| Worker stuck | 90–102 s | 103–111 s | 3 of 3 | Runbook engine |
| Memory leak | 69–77 s | 47–53 s | 3 of 3 | Kubernetes, before the alert |
| Release that crashes at startup | 110–135 s | users weren't affected | **0 of 3**: needs one approval click | A human, then the engine |

As a control, the slow API was still broken after 10 minutes with the alerts silenced. With healing switched back on, the page was good again within 52 s.

**Recovery time with and without the automation** (chaos experiments, one run each, seen by a user probe):

| Failure | Time to detect | Recovery without automation | Recovery with automation | Fixed by |
|---|---|---|---|---|
| Slow network path to the API | 70–90 s | not recovered (stopped after 6 min) | **85 s** with rules, **110 s** with AI + rules* | Runbook engine |
| API pod killed | no alert needed | 11 s | 12 s | Kubernetes |
| API starved of CPU | 75–80 s | 66 s | 64 s | Kubernetes |
| Database down for 4 min | 75–85 s | 243 s | 244 s | Nobody: it ends with the outage |

\* In another run the AI disagreed with the rules and nobody clicked the approval link, so the app was still broken after 10 minutes. The [postmortem](docs/postmortems/2026-12-22-slow-network-unanswered-approval.md) covers what changed.

The automation made a difference in one of these four. Kubernetes already handles dead pods well. The engine matters when every health check is green and users still suffer.

**Other numbers**

| What | Result |
|---|---|
| Failure types that recover without a human | 9 of 11 (82%): 5 by the engine, 3 by Kubernetes, 1 by canary rollback |
| Bad release rolled back | 90–99 s after the canary started (3 runs). In the last two, 9% and 11% of page loads failed meanwhile |
| Full platform rebuilt from Git on AWS | 13 of 13 apps healthy in 4 min 6 s |

**Is the AI any good?** Nine recorded failures, same evidence for everyone:

| Approach | Right fix | Right root cause | Time per answer | Wrong fixes the platform would run on its own |
|---|---|---|---|---|
| Rules only | **78%** | no diagnosis | 0 s | 6 of 27 |
| Free cloud model (Groq, `gpt-oss-120b`) | 56% | **93%*** | 1.2 s | **0 of 27**, combined with rules |
| Local 3B model (Ollama)† | 26% | 44% | 13 s | 6 of 27, combined with rules |

\* A keyword check. At least two of these answers name the wrong cause and still pass.
† Measured on the first recordings, where Groq scored 67% and 89%. Those contained old events and, in 3 of 9 cases, the name of the fault.

The rules alone beat the AI at picking a fix. The AI is worth having because it catches the cases the rules get wrong, such as a frontend that only fails because the API is broken. When the two disagree, a human decides, which costs time. When the AI doesn't answer, the rules decide alone, mistakes included. In the live test the free tier answered only 12 of 31 times.

## How it stays safe

- **The AI only advises.** It has read-only access and must pick from the approved runbook list. Logs are treated as untrusted text, and this was tested with injected instructions.
- **The engine checks everything.** Allowed targets, a cooldown per service, at most 6 actions an hour, and the alert must really be firing in Prometheus.
- **Every fix is verified.** The alert must stay clear for 60 s. If not, the engine calls a human. Only adding a replica can be undone, and that undo is unit-tested, not proven live.
- **It works without AI.** If no model is available, fixed rules map alerts to runbooks.
- **Other apps in the cluster can't reach it.** Network policies protect the engine, the agent and the demo.
- **Everything is logged** in an append-only audit log.

Runbooks and checks in detail: [docs/runbooks.md](docs/runbooks.md).

## Run it

You need Docker, kind, kubectl, Helm, `make` and `jq`. The versions I used are in [docs/versions.md](docs/versions.md). The full platform uses about 4 GB of RAM.

```bash
make up       # local cluster, about 1 minute
make gitops   # installs Argo CD, which installs everything else from Git
make status
```

**On your own machine, two passwords are missing.** The secrets in this repo are encrypted for my cluster, so yours can't read them. Create your own first (I haven't tested this path on a second machine):

```bash
kubectl create namespace demo
kubectl create namespace monitoring
kubectl -n demo create secret generic postgres --from-literal=password="$(openssl rand -hex 16)" --from-literal=app-password="$(openssl rand -hex 16)"
kubectl -n monitoring create secret generic grafana-admin --from-literal=admin-user=admin --from-literal=admin-password="$(openssl rand -hex 16)"
```

Slack and the AI model are optional. Without them, messages go to the engine's log and the rules do the diagnosis. To change what is deployed, fork the repo and replace the `repoURL` values under `platform/argocd/`.

**Break something:** the fault switches, with an example, are in [app/README.md](app/README.md).

| Command | What it does |
|---|---|
| `make argocd-ui` | Argo CD on http://localhost:8080 |
| `make approvals` | Approval page on http://localhost:8090 |
| `make audit` | Last 30 decisions of the engine |
| `make test` / `make lint` | The checks CI runs |
| `make down` | Delete the cluster |

For the AWS version, read [infra/terraform/README.md](infra/terraform/README.md) first: it uses AWS Free plan credits while it runs.

## Built with

kind and k3s, Terraform, GitHub Actions, Trivy, Argo CD, Argo Rollouts, Sealed Secrets, Prometheus, Alertmanager, Grafana, Loki, Alloy, Sloth, Chaos Mesh, and Python (FastAPI) for the app, the engine and the agent.

## Limitations

- **One node and one replica of each service.** Nothing here is highly available, and every automatic restart costs about 7 s of downtime.
- **Restarts treat symptoms.** They clear a stuck or leaking process. They don't fix the bug behind it, and a bug that comes back ends with a human.
- **The AI picks the wrong fix almost half the time.** I filtered out old events that misled it, but measured no overall improvement. If it disagrees with the rules and nobody answers, the fix can wait up to 12 minutes.
- **Detection takes 70–110 s**, and up to 135 s for a crash loop. That is most of the recovery time.
- **Small samples.** One to three runs per experiment, nine AI scenarios, and failures I injected myself.
- **Postmortems are written by hand** from the audit log. The platform doesn't draft them.

## More

- [Postmortems](docs/postmortems/) from three game days
- [Service level objectives](docs/slos.md)
- [Chaos experiments](platform/chaos/README.md)

## License

[MIT](LICENSE)
