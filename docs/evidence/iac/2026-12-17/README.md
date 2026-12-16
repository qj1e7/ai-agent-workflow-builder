# IaC evidence: offline checks, 17 Dec 2026

**Run.** `infra/scripts/check.sh docs/evidence/iac/2026-12-17`, on a laptop, from the branch `chore/518-terraform-cleanup` (issue #518, Terraform cleanup). It exited 0.
**Azure.** No check contacted Azure. Every tool ran in a Docker image pinned by digest. The providers came from the public registry.
**What changed since 16 Dec.** The cleanup removed the unread GitHub token, wrote Cosmos DB's periodic backup into the code, wired the optional Teams requests webhook and NVD key, and passed the Langfuse and simulation switches to the deploy, all off.

| File | Result |
|---|---|
| `terraform-fmt.txt` | Clean. The file is empty on purpose |
| `terraform-validate-dev.txt` | "Success! The configuration is valid." |
| `tofu-validate-dev.txt` | "Success! The configuration is valid." with OpenTofu 1.12.7 |
| `terraform-variables-dev.txt` | All cases as expected, including the two new variables |
| `terraform-test-dev.txt` | 12 passed, 0 failed. The three new runs check that agent-runtime gets no `GITHUB_TOKEN` even when the old `github_token` variable is set, which is why Terraform warns about an undeclared variable, and that the two optional keys reach only their own app, and only when set |
| `tflint.txt` | No issues, with the `azurerm` ruleset 0.32.0 |
| `checkov.txt` | Passed 30, failed 0, skipped 32, the same as 16 Dec |
| `plan-guard.txt`, `n8n-editor-gate.txt`, `n8n-paths-closed.txt`, `run-job.txt`, `langfuse-images.txt` | All cases as expected |

`actionlint` 1.7.12 also passed on `.github/workflows/deploy.yml`.
