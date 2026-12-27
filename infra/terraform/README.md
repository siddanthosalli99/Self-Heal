# Cloud cluster: k3s on one EC2 instance

Runs only on AWS Free plan credits. Region: `ap-south-1`.

| Folder | What | When |
|---|---|---|
| `bootstrap/` | budget alert (emails at $1 and $5 of usage, counted before credits) + S3 state bucket | once per account |
| `cluster/` | VPC, subnet, security group, IAM role, EC2 instance with k3s. With `public=true` also CloudFront and opening hours (`public.tf`) | created and destroyed each session, or left running as the public demo |

## Use

1. Sign in: `aws login --region ap-south-1` (browser sign-in, temporary credentials, no access keys on disk).
2. Once: put `alert_email = "..."` in `bootstrap/terraform.tfvars` (gitignored), then `make cloud-bootstrap`.
3. `make cloud-up` creates the node.
4. `make cloud-connect` opens the tunnel. Leave it running.
5. In a second terminal, `make gitops CTX=self-heal-cloud`: Argo CD rebuilds the platform from Git. Other targets take `CTX=self-heal-cloud` too.
6. **`make cloud-down`** when finished. It also lists anything billable left in the region.

`make cloud-test` checks the code offline, with AWS mocked.

## The public demo

`make cloud-public` instead of `make cloud-up` in step 3. It prints the address at the end; steps 4 and 5 stay the same.

- Visitors reach one page (`app/public`) through CloudFront, over HTTPS. The node accepts that one port, from CloudFront only.
- The node starts at 10:00 and stops at 22:00 India time. Outside these hours CloudFront says that the demo is asleep.
- It doesn't delete itself after 8 hours. It costs about $1.40 of credits a day, and the budget emails will arrive.
- It isn't started any more after 7 March 2027, because the AWS Free plan ends on the 8th. Run `make cloud-down` before that.

## Safety choices

- **No inbound ports**, except the public demo's one. kubectl goes through an AWS SSM tunnel, so there is no SSH key and no public Kubernetes API.
- **Refuses paid instance types.** The plan fails if AWS doesn't mark the type free-tier eligible.
- **Deletes itself after 8 hours** (not the public demo), disk included, if `make cloud-down` is forgotten. A reboot cancels that timer.
- **Pods can't read the node's IAM credentials** (IMDSv2, one hop). Pods using the host network still can.
- The Sealed Secrets key is applied from the laptop over the tunnel. It is never in user data or Terraform state.

## What uses credits

The instance, its public IPv4 address and its 30 GB disk, only while they exist. The public demo keeps its disk and address at night. The state bucket stays between sessions and holds a few kilobytes.
