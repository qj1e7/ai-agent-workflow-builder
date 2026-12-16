# IaC evidence: offline checks, 16 Dec 2026

**Run.** The `infra` workflow on `main`, [run 49747653940](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/49747653940), on commit `ae05574b`, 16 Dec 2026.
**Command.** `infra/scripts/check.sh`, as in [infra/README.md](../../../../infra/README.md), "Run the checks locally".
**Azure.** No check contacted Azure. Every tool ran in a Docker image pinned by digest.
**Files.** These are the files the run uploaded as its `infra-checks` artifact, with Docker's image pull lines taken out.

These replace the 31 Oct results in [docs/evidence/deploy/infra-checks/](../../deploy/infra-checks/) as the current state of the checks. Those stay as the record of the first deploy. Since then, `infra/` gained the Langfuse VM, the simulation n8n, n8n's task runner and Act as.

| File | Result |
|---|---|
| `terraform-fmt.txt` | Clean. The file is empty on purpose |
| `terraform-validate-dev.txt` | "Success! The configuration is valid." |
| `tofu-validate-dev.txt` | "Success! The configuration is valid." with OpenTofu 1.12.7 |
| `terraform-variables-dev.txt` | All cases as expected |
| `terraform-test-dev.txt` | 9 passed, 0 failed |
| `tflint.txt` | No issues, with the `azurerm` ruleset 0.32.0 |
| `checkov.txt` | Passed 30, failed 0, skipped 32. Each skip has its reason next to the code |
| `plan-guard.txt` | All 6 cases as expected. A plan that destroys or replaces a resource stops, unless `allow_destroy` is ticked |
| `n8n-editor-gate.txt` | All cases as expected |
| `n8n-paths-closed.txt` | All cases as expected |
| `langfuse-images.txt` | The Langfuse VM's images match `deploy/compose.yaml` |
| `run-job.txt` | All cases as expected |
