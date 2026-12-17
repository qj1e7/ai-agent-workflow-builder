# A Google service account key in n8n, 17 Dec 2026

> This page records the proof as it ran before Google Sheets had a form. Since then the form is built, with the new rule in it. The checks that need n8n moved to `scripts/google-sheets-key/check.py`, which CI runs on each change. The others are tests in platform-api. `output/checks.json` is what the first run showed.

The evidence for ADR 0078. It answers two questions about n8n's Google service account key (`googleApi`), before Google Sheets gets a form:

1. Does n8n change the key's "last changed" time when a run reads or writes? Our credential sweep deletes any key whose time moved.
2. Can the key be held to Google Sheets, so an HTTP Request block and n8n's other Google blocks can't use it?

**The answers.** The time never moved, so the sweep stays as strict as it is. The key can be held to Google Sheets, but today's code wouldn't do it. It needs one new, stricter rule.

## How it ran

The script starts three throwaway containers on a Docker network with no way out, from images already on the machine: `n8nio/n8n:2.42.6`, `postgres:17` and `python:3.12-slim`. It builds and pulls nothing, and it calls nothing on the internet.

- **Google is a stand-in** (now `scripts/google-sheets-key/stand_in.py`). It answers for `oauth2`, `sheets`, `www` and `bigquery.googleapis.com`, and for one host that isn't Google's. It checks each signed request against the account's public key, gives a new token each time, and logs which account each call acts as.
- **The platform's side is our real code**: `SystemKeys.save`, `PlatformKeys`, the sweep's rule `_vouched`, the form, and `attach_keys`. The script added the one catalogue entry ADR 0078 proposes.
- The account, its email and its private key are made up at each run.

## What it showed

All 27 checks held. `output/checks.json` has what each one saw.

| Question | What happened |
|---|---|
| Does the changed time move? | No. Three live runs read a sheet, three wrote one, the sweep ran twice, and the key was tested again. The time stayed the same to the millisecond, and the sweep kept the key. n8n asks Google for a new token at each call and saves none of them. |
| What does the form ask? | The account's email and its private key, nothing else. A request that names `inpersonate`, `delegatedEmail`, `httpNode` or `scopes` is refused. |
| Does a pasted key work? | Yes, on one line as a password box pastes it, with `\n` as Google's file writes it, and as separate lines. A wrong key isn't saved. |
| What does n8n's test check? | That Google gives a token. It opens no sheet, so it passes before anything is shared with the account. |
| Can an HTTP Request block use the key? | No. n8n sends it unsigned, so Sheets refuses it, and any other host fails with "Domain not allowed". With n8n's switch for HTTP Request on and no allowed domains, the token went to both hosts, so the switch and the domain matter. |
| Do n8n's Drive and BigQuery blocks take the key? | n8n lets them. Only our code can keep it off. |
| How many block types can name the key? | 36 in n8n's own list, which the script reads from the running n8n. 18 list it, such as Drive, Gmail, Docs, Chat and the Vertex AI models. Three let a person pick any kind of key: HTTP Request, its older AI tool and GraphQL. The other 15 are the copies n8n makes of those for AI agents. |
| Does our code keep it off today? | **No.** On main, a key held to its own host goes on all 36. With the key kept to its own system's block, only the Google Sheets block held it, and a run reached only the sheet. |
| Does a drafted Google Sheets block get the key? | Not yet. The block starts on "sign in with Google", and nothing on main switches it to the service account. |
| Can the key act as another person? | Only with n8n's "impersonate" switch on. With the switch off, a name left in the key does nothing. |
| What if someone changes the key inside n8n? | Its changed time moved. The next sweep deleted it and made it anew, and it acted as the account again. |

**One thing we had wrong.** We expected n8n to offer no allowed domains for this kind of key. On 2.42.6 it does, so the platform can set `sheets.googleapis.com` as the only one.

## What it doesn't show

- A real Google account, or a real sheet. The stand-in answers for both.
- What an Operator sees when a sheet isn't shared with the account. The stand-in knows one sheet and shares it.
- A company that blocks service account keys, or refuses to share files outside.
- A run of n8n's Sheets trigger. It can use this same key (`GoogleSheetsTrigger.node.js`, line 133), but it isn't in the proposed entry, so our code keeps the key off it.

## Run it again

The check that CI runs needs Docker and `openssl`, and our n8n image, which `scripts/pack-smoke.sh` builds. It takes less than a minute. It removes its containers and network at the end, also when it fails or is stopped halfway.

```sh
cd platform-api
uv run python ../scripts/google-sheets-key/check.py
```

The proof itself is in git, at the commit that added this folder.
