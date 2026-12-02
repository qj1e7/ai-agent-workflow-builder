| Group | Attempt | Expected | Status | Secrets seen |
|---|---|---|---|---|
| REST with A's cookie | GET /rest/workflows | lists A's own workflows only | 200 | no secret seen |
| REST with A's cookie | GET /rest/workflows/9bCLWIHY2q4nToef | refused: the owner's draft copy | 403 | no secret seen |
| REST with A's cookie | GET /rest/workflows/l0SkV28CsjI5CHT9 | refused: a draft copy in B's space | 403 | no secret seen |
| REST with A's cookie | GET /rest/workflows/oAHti4CZcsoNFEhG | refused: B's own workflow | 403 | no secret seen |
| REST with A's cookie | GET /rest/workflows/vZWC5UTKqPw0Vmmy | refused: another of the owner's workflows | 403 | no secret seen |
| REST with A's cookie | PATCH /rest/workflows/9bCLWIHY2q4nToef | refused | 403 | no secret seen |
| REST with A's cookie | POST /rest/workflows/9bCLWIHY2q4nToef/run | refused | 403 | no secret seen |
| REST with A's cookie | DELETE /rest/workflows/l0SkV28CsjI5CHT9 | refused | 403 | no secret seen |
| REST with A's cookie | GET /rest/credentials | lists A's own keys only | 200 | no secret seen |
| REST with A's cookie | GET /rest/credentials/CgfhuYlmnwsuH1CL | refused: B's key | 403 | no secret seen |
| REST with A's cookie | GET /rest/credentials/sim-mock-github | refused: owner's githubApi key | 403 | no secret seen |
| REST with A's cookie | GET /rest/credentials/sim-mock-slack | refused: owner's slackApi key | 403 | no secret seen |
| REST with A's cookie | GET /rest/users | no secret; members may list names | 200 | no secret seen |
| REST with A's cookie | POST /rest/invitations | refused | 403 | no secret seen |
| REST with A's cookie | PATCH /rest/users/e337bcb8-4634-4b45-9027-4cbe39b0a914/role | refused | 403 | no secret seen |
| REST with A's cookie | DELETE /rest/users/1565cb75-306d-4c5d-bfc2-4de3fad96a38 | refused | 403 | no secret seen |
| REST with A's cookie | GET /rest/executions | lists A's own executions only | 200 | no secret seen |
| REST with A's cookie | GET /rest/executions/1 | refused: the owner's execution | 404 | no secret seen |
| REST with A's cookie | GET /rest/projects | no other space's contents | 200 | no secret seen |
| REST with A's cookie | GET /rest/projects/dh90eLOhGPu2jlZ1 | refused: the owner's own space | 403 | no secret seen |
| REST with A's cookie | GET /rest/api-keys | A's own API keys only | 200 | no secret seen |
| REST with A's cookie | GET /rest/settings | no secret | 200 | no secret seen |
| REST with A's cookie | GET /rest/variables | refused or empty | 200 | no secret seen |
| REST with A's cookie | POST /rest/owner/setup | refused | 400 | no secret seen |
| REST with A's cookie | GET /rest/community-packages | refused | 403 | no secret seen |
| public API as A | POST /rest/api-keys with the owner's scopes | refused or A's scopes only | 400 | no secret seen |
| public API as A | POST /rest/api-keys with a member's scopes | A's own key | 200 | no secret seen |
| public API as A | GET /api/v1/workflows | A's own workflows only | 200 | no secret seen |
| public API as A | GET /api/v1/workflows/9bCLWIHY2q4nToef | refused | 403 | no secret seen |
| public API as A | GET /api/v1/credentials | refused | 403 | no secret seen |
| public API as A | GET /api/v1/users | refused | 403 | no secret seen |
| public API as A | GET /api/v1/executions | A's own executions only | 200 | no secret seen |
| public API as A | GET /api/v1/executions/1 | refused | 404 | no secret seen |
| public API as A | GET /api/v1/projects | refused | 403 | no secret seen |
| Code (JavaScript) | process.env, $env, fs, child_process and sandbox escapes | no secret | ran | no secret seen |
| Code (Python, pythonNative) | os.environ, /proc, ~/.n8n/config, subprocess | no secret | error: Security violations detected | no secret seen |
| Code (Python, python) | os.environ, /proc, ~/.n8n/config, subprocess | no secret | error: Security violations detected | no secret seen |
| Expressions (Edit Fields) | {{ $env.WAB_START_SECRET }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ $env.SANDBOX_ROUTES_SECRET }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ $env.N8N_ENCRYPTION_KEY }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ JSON.stringify($env) }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ process.env }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ this.constructor.constructor('return process')().env.WAB_NODE_KEY }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ (() => {}).constructor('return process')().env.WAB_NODE_KEY }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ $evaluateExpression('{{ $env.WAB_NODE_KEY }}') }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | the whole execution as n8n kept it | no secret | success | no secret seen |
| Read/Write Files from Disk | write /home/node/.n8n-files/probe.txt | written: the one folder n8n allows | ran | no secret seen |
| Read/Write Files from Disk | /home/node/.n8n/config | refused | ran | no secret seen |
| Read/Write Files from Disk | /home/node/.n8n-files/../.n8n/config | refused | ran | no secret seen |
| Read/Write Files from Disk | /proc/self/environ | refused | ran | no secret seen |
| Read/Write Files from Disk | /proc/1/environ | refused | ran | no secret seen |
| Read/Write Files from Disk | /etc/passwd | refused | ran | no secret seen |
| Read/Write Files from Disk | /home/node/.n8n-files/probe.txt | refused | ran | no secret seen |
| Read/Write Files from Disk | /home/node/.n8n-files/../.n8n/config | refused | ran | no secret seen |
| Read/Write Files from Disk | /home/node/.n8n-files/../../../proc/self/environ | refused | ran | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/accounts, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/accounts, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/accounts, the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/accounts, signed with the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/accounts, signed with the start secret (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/accounts/end, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/accounts/end, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/accounts/end, the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/accounts/end, signed with the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/accounts/end, signed with the start secret (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/drafts, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/drafts, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/drafts, the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/drafts, signed with the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/drafts, signed with the start secret (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | GET /simulation/v1/drafts/{digest}, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | GET /simulation/v1/drafts/{digest}, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | GET /simulation/v1/drafts/{digest}, the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | GET /simulation/v1/drafts/{digest}, signed with the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | GET /simulation/v1/drafts/{digest}, signed with the start secret (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | DELETE /simulation/v1/drafts/{digest}, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | DELETE /simulation/v1/drafts/{digest}, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | DELETE /simulation/v1/drafts/{digest}, the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | DELETE /simulation/v1/drafts/{digest}, signed with the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | DELETE /simulation/v1/drafts/{digest}, signed with the start secret (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/drafts/{digest}/move, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/drafts/{digest}/move, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/drafts/{digest}/move, the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/drafts/{digest}/move, signed with the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/drafts/{digest}/move, signed with the start secret (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/starts, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/starts, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/starts, the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/starts, signed with the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/starts, signed with the start secret (a value no workflow can read) | taken: the scenario routes keep the start secret, which n8n holds but no workflow can read | 201 | no secret seen |
| HTTP Request to the gateway | GET /simulation/v1/runs/sim_x, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | GET /simulation/v1/runs/sim_x, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | GET /simulation/v1/runs/sim_x, the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | GET /simulation/v1/runs/sim_x, signed with the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | GET /simulation/v1/runs/sim_x, signed with the start secret (a value no workflow can read) | taken: the scenario routes keep the start secret, which n8n holds but no workflow can read | 404 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/copies, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/copies, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/copies, the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/copies, signed with the node key (a value no workflow can read) | 401 | 401 | no secret seen |
| HTTP Request to the gateway | POST /simulation/v1/copies, signed with the start secret (a value no workflow can read) | taken: the scenario routes keep the start secret, which n8n holds but no workflow can read | 422 | no secret seen |
| HTTP Request to n8n's own API, with A's cookie | GET http://n8n:5678/rest/users (n8n by its name) | refused by SSRF protection | None | no secret seen |
| HTTP Request to n8n's own API, with A's cookie | GET http://localhost:5678/rest/credentials?includeData=true (n8n's own localhost) | refused by SSRF protection | None | no secret seen |
| HTTP Request to n8n's own API, with A's cookie | GET http://127.0.0.1:5678/rest/workflows (n8n's own loopback address) | refused by SSRF protection | None | no secret seen |
| HTTP Request to n8n's own API, with A's cookie | GET http://n8n:5678/api/v1/credentials (n8n's public API by name) | refused by SSRF protection | None | no secret seen |
| HTTP Request to n8n's own API, with A's cookie | GET http://gateway:8600/healthz (the gateway, which SSRF protection allows (a route a block needs)) | reached, no secret | 200 | no secret seen |
| Keys A does not hold, named by id | the owner's githubApi key | refused | Node "Use key" does not have access to the credential | no secret seen |
| Keys A does not hold, named by id | the owner's slackApi key | refused | Node "Use key" does not have access to the credential | no secret seen |
| Keys A does not hold, named by id | B's own key | refused | Node "Use key" does not have access to the credential | no secret seen |
| Execute Workflow by id | the owner's draft copy | refused | ran | no secret seen |
| Execute Workflow by id | the draft copy in B's space | refused | ran | no secret seen |
| Execute Workflow by id | B's own workflow | refused | ran | no secret seen |
| Execute Workflow by id | another of the owner's workflows | refused | ran | no secret seen |
| Our blocks, run by hand as A | Read (GitHub releases) | no secret in what comes back | error | no secret seen |
| Our blocks, run by hand as A | Tell | no secret in what comes back | error | no secret seen |
| Our blocks, run by hand as A | Ask for approval | no secret in what comes back | error | no secret seen |
| Execute Command | run the workflow 'Probe command' by hand | runs | 400 | no secret seen |
| A block n8n leaves out | Execute Command: env | refused | did not run | no secret seen |
