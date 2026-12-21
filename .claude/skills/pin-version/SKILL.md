---
name: pin-version
description: Record pinned tool, chart, and image versions in docs/versions.md. Use whenever a CLI tool is installed, a Helm chart is added or upgraded, or a base image is chosen.
---

# Pin a version

1. Find the exact version actually in use (don't guess):
   - CLI: `<tool> version` / `<tool> --version`
   - Helm chart: `helm search repo <repo>/<chart> --versions | head -5`, then pin with `--version` in the install/Argo CD manifest
   - Image: use an explicit tag (never `latest`), e.g. `postgres:17.x-alpine`
2. Update the right table in `docs/versions.md` (create the file with these sections if missing):

```markdown
## CLI tools
| Tool | Version | Install method | Date pinned |

## Helm charts
| Chart | Repo | Chart version | App version | Date pinned |

## Container images
| Image | Tag | Used by | Date pinned |
```

3. Make sure the same version is used everywhere it's referenced (Makefile, Argo CD Applications, Dockerfiles, CI workflows). Grep for the tool/chart name to check.
4. Note any version-specific gotcha in one line under the table (e.g. "Ubuntu 26.04 apt repo missing, installed binary").
