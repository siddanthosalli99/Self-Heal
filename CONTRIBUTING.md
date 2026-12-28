# Contributing

Bug reports, questions and small pull requests are welcome. For anything bigger, open an issue first, so we agree on the direction before you spend time on it.

## Set up

```bash
make setup    # the whole platform in a local cluster
make demo     # break it and watch it heal
```

For the unit tests you need Python 3.14 and no cluster:

```bash
python3 -m venv .venv
.venv/bin/pip install -r app/requirements-dev.txt -r remediation/engine/requirements-dev.txt -r triage-agent/requirements-dev.txt
make test lint
```

## Where things are

| Folder | What it is |
|---|---|
| `app/` | The small shop that gets broken on purpose, with its [fault switches](app/README.md) |
| `remediation/` | The engine that decides and repairs, and its runbooks in YAML |
| `triage-agent/` | The AI agent that only advises, and its evaluation |
| `charts/`, `platform/` | What Argo CD deploys: Helm charts, monitoring, alert rules |
| `scripts/` | `make setup` and `make demo` |

## Try a change in a cluster

Argo CD deploys from GitHub, not from your folder. Push your branch to your fork, then use a second cluster:

```bash
make setup CLUSTER=self-heal-test REPO=https://github.com/YOU/Self-Heal.git REF=your-branch
make demo CLUSTER=self-heal-test
make down CLUSTER=self-heal-test
```

This tests charts, alert rules and scripts. The images still come from this repo: a change in `app/`, `remediation/` or `triage-agent/` is covered by the unit tests until it is merged and built.

## Rules that keep it safe

- **The AI never gets a way to change anything.** It has read-only rights and picks from the runbook list.
- **A new runbook needs** a list of allowed targets, a cooldown, a check that it worked, and a risk level. If it can lose data, it is not `low`.
- **No secrets in Git.** Only Sealed Secrets, and `make setup` makes local passwords.
- **Measure, then claim.** A number in the docs needs its raw output in the repo. Failed runs stay in.
- **It stays free to run.** No paid service, not even an optional one.

Pull requests run lint, tests and an image scan. Please say what you tested, and what you didn't.
