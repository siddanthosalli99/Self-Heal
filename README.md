# Self-Heal: a Kubernetes platform that fixes itself, safely

It notices when an app breaks, picks a fix from a short approved list, applies it, and checks that it worked. Risky fixes wait for a human.

<img src="docs/images/demo.gif" width="860" alt="Terminal recording of make demo: the API is made slow, an alert fires, the rules pick a restart, the page is fast again after 101 seconds and the fix is verified after 213 seconds">

*A real `make demo` run, played 12 times faster. The counter shows the real seconds.*

```bash
git clone https://github.com/siddanthosalli99/Self-Heal.git && cd Self-Heal
make setup   # checks your tools, then builds the whole platform in a local cluster
make demo    # breaks the app on purpose and shows the repair live
```

**The most surprising result: simple rules beat the AI.** On nine recorded failures, fixed rules picked the right fix **78%** of the time, the free cloud model **56%**. The AI still earns its place as a second opinion: rules alone would have applied a wrong fix in 6 of 27 cases, rules and AI together in 0 of 27, because a human decides when they disagree. [How this was measured](docs/results.md#ai-triage-agent-2026-12-22)

**It runs on a clean machine.** A [GitHub Actions workflow](.github/workflows/demo.yml) does exactly these steps on a free runner, from a fresh clone. The raw output is in [docs/evidence/](docs/evidence/).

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

## Run it

**You need** a Linux machine or VM with an x86-64 processor, about 5 GB of free memory, and Docker, [kind](https://kind.sigs.k8s.io/docs/user/quick-start/#installation), kubectl, Helm, `make`, `openssl` and Python 3.9 or newer. `make setup` tells you what is missing. The versions I used are in [docs/versions.md](docs/versions.md).

- **It costs nothing.** Everything is open source or on a free tier that doesn't need payment.
- **Passwords:** the secrets in this repo are encrypted for my cluster. Where they can't be opened, `make setup` makes random ones that stay in your cluster. It never overwrites a secret.
- **Slack and the AI model are optional.** Without them, messages go to the engine's log and the rules decide.
- **Running the demo again:** wait 10 minutes. The engine doesn't restart the same service twice within that time.

| Command | What it does |
|---|---|
| `make check` | Is the platform healthy and ready for a demo? |
| `make audit` | The last 30 decisions of the engine |
| `make argocd-ui` | Argo CD on http://localhost:8080 |
| `make approvals` | Approval page on http://localhost:8090 |
| `make test` / `make lint` | The checks CI runs |
| `make down` | Delete the cluster and everything in it |

There are more ways to break it in [app/README.md](app/README.md). To change what is deployed, use a fork: [CONTRIBUTING.md](CONTRIBUTING.md) shows how. For the AWS version, read [infra/terraform/README.md](infra/terraform/README.md) first: it uses AWS Free plan credits while it runs.

## Results

- **Four kinds of failure repaired in 3 of 3 runs each**, with no human: API errors, a slow API, used-up database connections and a stuck worker. The app was usable again 101 to 119 s after the fault.
- **9 of 11 failure types recover without a human:** 5 through the engine, 3 through Kubernetes, 1 through the canary rollback.
- **A crashing release did not heal alone (0 of 3).** That fix is risky, so it waits for one click.
- **Kubernetes alone is often enough.** In four chaos experiments, the automation made a difference in one: a slow network, where every health check stayed green while users suffered.

All tables, the method and the raw data are in [docs/results.md](docs/results.md). Everything that failed is in the [live test report](docs/live-test-report.md).

## How it stays safe

- **The AI only advises.** It has read-only access and must pick from the approved runbook list. Logs are treated as untrusted text, and this was tested with injected instructions.
- **The engine checks everything.** Allowed targets, a cooldown per service, at most 6 actions an hour, and the alert must really be firing in Prometheus.
- **Every fix is verified.** The alert must stay clear for 60 s. If not, the engine calls a human. Only adding a replica can be undone, and that undo is unit-tested, not proven live.
- **It works without AI.** If no model is available, fixed rules map alerts to runbooks.
- **Other apps in the cluster can't reach it.** Network policies protect the engine, the agent and the demo.
- **Everything is logged** in an append-only audit log.

Runbooks and checks in detail: [docs/runbooks.md](docs/runbooks.md).

## Limitations

- **One node and one replica of each service.** Nothing here is highly available, and every automatic restart costs about 7 s of downtime.
- **Restarts treat symptoms.** They clear a stuck or leaking process. They don't fix the bug behind it, and a bug that comes back ends with a human.
- **The AI picks the wrong fix almost half the time.** I filtered out old events that misled it, but measured no overall improvement. If it disagrees with the rules and nobody answers, the fix can wait up to 12 minutes.
- **Detection takes 70–110 s**, and up to 135 s for a crash loop. That is most of the recovery time.
- **x86-64 only.** The images aren't built for ARM yet, so Apple Silicon Macs can't run it.
- **Small samples.** One to three runs per experiment, nine AI scenarios, and failures I injected myself.
- **Postmortems are written by hand** from the audit log. The platform doesn't draft them.

## Built with

kind and k3s, Terraform, GitHub Actions, Trivy, Argo CD, Argo Rollouts, Sealed Secrets, Prometheus, Alertmanager, Grafana, Loki, Alloy, Sloth, Chaos Mesh, and Python (FastAPI) for the app, the engine and the agent.

## More

- [Video](https://youtu.be/EfQffGkd3yE): a repair, a bad release rolled back, a risky fix waiting for approval, and the platform on AWS. No voice, only captions
- [Architecture](docs/architecture.md), [service level objectives](docs/slos.md) and [chaos experiments](platform/chaos/README.md)
- [Postmortems](docs/postmortems/) from three game days
- [Launchpad](https://github.com/siddant-launchpad/launchpad) ([video](https://youtu.be/jIGNHfFhl0s)), my second project, uses this healer for the services it creates
- [Contributing](CONTRIBUTING.md) and [changelog](CHANGELOG.md)

## License

[MIT](LICENSE)
