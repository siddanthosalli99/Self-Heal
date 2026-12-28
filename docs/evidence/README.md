# Evidence: from a clean clone to a repaired failure

Raw output of the [`demo` workflow](../../.github/workflows/demo.yml) on free GitHub runners (4 CPUs, 16 GB, 2026-12-28). `demo.txt` is what `make setup` and `make demo` printed, `state.txt` is what ran in the cluster afterwards, with the engine's audit log. Seconds are counted from the moment the fault is switched on.

| Run | Commit | Result | `make setup` | Alert | Page usable again | Fix verified |
|---|---|---|---|---|---|---|
| [1](2026-12-28-runner-1/) | `5a7ab66` | Passed, but Argo CD called 4 apps degraded | 4 min 20 s | 96 s | 105 s | 219 s |
| [2](https://github.com/siddanthosalli99/Self-Heal/actions/runs/52250204878) | `6f0c390` | **Failed** before the setup: the check for changed app code also refused a changed text file | – | – | – | – |
| [3](2026-12-28-runner-3-failed/) | `cfb9749` | **Failed** in the setup: the first fix for the degraded apps had a bug | – | – | – | – |
| [4](2026-12-28-runner-4/) | `4f511a3` | Passed, all 12 apps healthy | 4 min 22 s | 94 s | 101 s | 215 s |
| [5](2026-12-28-runner-5/) | `5f6b1db` | Passed, all 12 apps healthy | 4 min 39 s | 96 s | 104 s | 217 s |
| [6](2026-12-28-runner-6-main/), on `main` | `00f8b02` | Passed, all 13 apps healthy | 3 min 26 s | 89 s | 100 s | 213 s |

What it doesn't show:

- **One fault only:** a slow API. The other faults are in the [live test report](../live-test-report.md).
- **Rules only.** There is no AI key on the runner, so the AI had no part in these repairs.
- **The images are the published ones.** The workflow refuses a branch that changes their code.
- **Runs 1 to 5 don't use `platform/argocd/root.yaml`**, because it always points at `main`. Run 6 does: it is the 13th app.

The GIF in the README is another real run, on a laptop: usable after 101 s, verified after 213 s. On that laptop one later setup failed because a download broke off, and `make setup` now tries that download three times.
