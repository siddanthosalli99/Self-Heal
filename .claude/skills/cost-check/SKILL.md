---
name: cost-check
description: Zero-spend audit. Use BEFORE adding any new tool, Helm chart, container image, SaaS signup, API, or cloud resource, and before any `terraform apply`. Also use when the user asks "does this cost money?" or "is this free?".
---

# Cost check (zero-spending rule)

The project must cost nothing beyond the user's Claude Pro plan. For the item being added, answer each question:

1. **License:** Is it free and open source (or a free tier that never needs a card)? Name the license.
2. **Hidden paid path:** Does any part need a paid plan, trial that auto-converts, or billing enabled? (e.g. enabling billing on Google AI Studio, adding a card to Groq, Grafana Cloud, paid tunnels, Docker Hub paid tiers.)
3. **Bitnami:** Is it a Bitnami chart or image? If yes, reject and use the official upstream image instead. (bitnami-labs/sealed-secrets is OK; it is a separate OSS project.)
4. **AWS (Phase 9 only):** Check for these traps:
   - instance type is free-tier eligible for *this* account
   - public IPv4 addresses (billed hourly unless covered by free tier/credits)
   - Elastic IPs (especially unattached)
   - NAT gateways, load balancers, EKS: **never create**
   - EBS volumes/snapshots left after destroy
   - data transfer out
   For Terraform: run `terraform plan` and list every resource it creates, flagging any that could bill.
5. **RAM cost:** Rough memory it needs on the 16 GB laptop, and whether it should run only when needed.

## Output
Give a verdict: **FREE**, **FREE WITH CONDITIONS** (list them), or **COSTS MONEY** (explain the cost and offer a free alternative).
If the verdict is not plainly FREE, stop and ask the user before continuing.
