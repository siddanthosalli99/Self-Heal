# Changelog

Notable changes. Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased], planned as 1.0.0

### Added
- `make setup`: one command from a clone to a healthy platform. It checks the tools first and makes random passwords where the cluster can't open the sealed ones.
- `make demo`: one real fault, with the alert, the decision, the fix and the check shown live. The fault is always switched off at the end.
- A GitHub Actions workflow that does both on a clean machine. Its raw output is in `docs/evidence/`.
- `REPO` and `REF` for `make setup`, to try a fork or a branch.
- Contributing guide, issue templates and this changelog.

### Changed
- Argo CD no longer reports a failed deployment on clusters that can't open the sealed secrets.
- `make gitops` no longer prints the Argo CD password. `make argocd-ui` shows it.
- The long result tables moved from the README to `docs/results.md`.

## Before 1.0.0 (2026-12-21 to 2026-12-28)

- **Platform:** kind cluster, Argo CD, Sealed Secrets, Prometheus, Loki, SLO alerts, and canary releases that roll back on their own.
- **Healing:** a runbook engine with safety checks, approvals and an audit log. A frontend that is only slow because of the api is left alone.
- **AI triage agent:** read-only, limited to the runbook list, with fixed rules as the fallback. Evaluated on nine recorded failures.
- **Tests on real faults:** four chaos experiments, three postmortems, and a live test that found 16 bugs, all fixed.
- **AWS:** the same repo on k3s, with Terraform.
