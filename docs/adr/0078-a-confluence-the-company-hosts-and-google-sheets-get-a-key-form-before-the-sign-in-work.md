---
status: accepted
---

# A Confluence the company hosts and Google Sheets get a key form before the sign-in work

**Accepted on 17 Dec 2026, before it is built.** The choice to give these two a form came from the session the team lead delegated scope choices to. An independent review read this ADR the same day and found no key rule weaker. Its points are in the text.

ADR 0061, section 4, says five systems show on Settings, Systems with no form until the platform can relay a sign-in: Microsoft Teams, Outlook, Google Sheets, Salesforce and Confluence. ADR 0071 designs that sign-in.

Two of them don't need one. A Confluence the company hosts itself takes an access token. Google Sheets takes a service account's key. This ADR gives those two a form now.

Everything else comes with ADR 0071's own build steps: Confluence at `atlassian.net`, Teams, Outlook, Salesforce, and signing in to Google as a person. This ADR changes nothing about who approves, and it makes no key rule weaker. The table under "Every rule it touches" shows each one. The work is lane issue #514.

## What it amends

One line of ADR 0061, section 4, "Systems that sign in". That section now has a note that points here.

> **Old:** Microsoft Teams, Outlook, Google Sheets, Salesforce and Confluence sign in through a provider's app [...]. They show on Settings, Systems as needing setup, with no form, until the platform holds each provider's app in Key Vault and relays n8n's sign-in callback with the owner session.
>
> **New:** Microsoft Teams, Outlook, Salesforce, Confluence at `atlassian.net`, and Google Sheets by signing in as a person go through a provider's app [...]. They have no form until then. **A Confluence the company hosts has a form for an access token, and Google Sheets has one for a service account's key, under the conditions of ADR 0078.**

## Context

**Confluence.** n8n's own Confluence block calls only `api.atlassian.com`, so it can't reach a company's own server (ADR 0071, Context). Our Read block can. `confluence_rest.py` already reads such a server with an access token, and it only ever sends GET requests. But the only way to connect it is the platform's own settings file, which a person with no technical skills can't edit.

**We don't know that the sponsor's Confluence is this kind.** We think so, because it lives in DevNet. Question 3 in `docs/design/devnet-move.md` asks NCS. If the answer is `atlassian.net`, this form doesn't help them, and ADR 0071 does.

**Google Sheets.** n8n has a key type for a Google service account, `googleApi`. A service account is a Google account made for a program. It reads a sheet once someone shares the sheet with its email. We ran the key on n8n 2.42.6 against a stand-in for Google, with our own key code (`docs/evidence/2026-12-17-google-sheets-key/`, 27 of 27 checks held):

| Question | Answer |
|---|---|
| Our sweep deletes a key whose "last changed" time moved. Does a run move it? | No, not after three reads, three writes or another test. The sweep's rule can stay as it is. |
| Can an HTTP Request block use the key? | No. n8n sends nothing signed to Sheets, and refuses any other host. |
| Can n8n's Drive and BigQuery blocks use it? | **n8n lets them, and today's code would put the key on them.** It does that for every key held to its own host. One Google key type serves many products, so this needs a new rule. n8n's own list has 36 block types that can name this key, counting the copies it makes for AI agents. |
| Can the key act as another person? | Only with n8n's "impersonate" switch on. |

## Decision

### 1. Confluence the company hosts

1. **The form has two fields:** Web address and Access token. It also asks when the token ends (ADR 0071, build step 6, 18 Dec 2026): a day, none, or not known. The address must be `https`, so nobody on the network can read the token. On a test environment it may also be plain `http` to a host with no dot in its name, which is a service on the stack's own network, such as the stand-in. The code tells a test environment the way Act as does (ADR 0069, section 5): the host of the platform's own address, `PUBLIC_BASE_URL`, must be on the short list in code (`ACT_AS_HOSTS`), whether or not Act as is on. DevNet isn't on that list. Any other `http` address is refused before anything is sent: "Use an address that starts with https. Without it, others on the network could read the token." An address at `atlassian.net` is refused before anything is sent: "Confluence at atlassian.net can’t be connected here yet. This form takes one your company hosts."
2. **The token never goes into n8n.** It is sealed like every System key, and only platform-api opens it. The catalogue marks it as the platform's own, and the code that makes n8n's keys skips that mark. It never goes to the sandbox n8n either.
3. **Every call goes through the guarded client** (`VettedTransport`). It checks the address each time it connects, refuses the platform's own addresses, and follows no redirect. The settings file's Confluence keeps its plain client, because whoever runs the platform chose that address. Jira works this way today (`system_jira.py`).
4. **It only reads.** A test fails if the adapter ever sends anything but a GET.
5. **Our own test checks it.** It asks Confluence who the token belongs to. The test passes only if Confluence gives a user's `userKey`, so "anonymous" fails. If the server's certificate is the problem, the test says that, and not that Confluence didn't answer.
6. **The account is the `userKey`, Confluence's own id for the user.** The deploy record keeps it with the address, and the user's name beside it for people to read. Only the id and the address are compared. A name can change, or pass to someone else, and the id can't. Changing either one pauses each live workflow that uses it, until it is deployed again. A new token for the same user at the same address pauses nothing.
7. **Our Read block, its list of pages and the agents' page reads use it.** They read the key at each call, so a new one counts at once. A key on Systems takes the place of the one in the settings file. Nothing writes to this server, so the live check has nothing to ask it.
8. **n8n's own Confluence block stays off it.** A draft with that block is told "n8n’s Confluence block can’t reach this server. Use our Read block." Without this, today's words would ask an Admin to add a Confluence that is already added. The Planner proposes our Read block.
9. **The card claims only what our Read block does:** it reads pages and changes nothing. It also says:
   - "Only our own Read block reads it. n8n’s Confluence block can’t reach this server."
   - "Workflows read whatever this key can read, for anyone who builds them. Use a key that sees only what the team should read." This is the note Jira has.
   - "The token can do all its owner can. Use a shared account with read access only."

### 2. Google Sheets with a service account

1. **The form has two fields:** the service account's email and its private key. n8n's test then asks Google for a token.
2. **The platform sets the rest and never draws it.** Impersonation is off, n8n's "use in HTTP Request" switch is off, and the only allowed domain is `sheets.googleapis.com`. Region, delegated email and scopes aren't drawn either, and a request that names any of these is refused.
3. **New rule: this key goes only on the Google Sheets block.** The catalogue marks a key type that many products share, and `attach_keys` then puts it on no other block, whatever n8n allows. The test doesn't name blocks by hand. It tries every type in the pinned n8n's own block list that can name a `googleApi` key: each that lists it, and each that lets a person pick any kind of key, as HTTP Request does. On 2.42.6 that is 36 types, and only the Google Sheets block may get the key. The Sheets pull request makes `scripts/n8n-catalogue.sh` write those types into our copy of the list (`contracts/n8n/catalogue.json`). CI already fails when that copy isn't what n8n serves, so a type an n8n upgrade adds gets tested too.
4. **A drafted Sheets block is switched to the service account.** n8n's block starts on signing in with Google. Today nothing changes that, so the block would stay without a key after an Admin adds one.
5. **The email is the account.** The deploy record keeps it, so swapping the service account pauses live workflows. This is the one exception to ADR 0071's rule that an account is its id at the provider, never its email. n8n's form for this key has no field for the id. It is safe here, because [an account's email can't be changed][go-email], and it holds the id of its Google project, which [Google never gives out twice][go-project]. So nobody outside that project can get the email. If the account is deleted and made again under the same email, the old key stops working, and only an Admin can save a new one.
6. **The sweep's rule doesn't change.** A key changed inside n8n is deleted and made again.
7. **The private key sits in n8n, and it can do more than a Slack token.** Every key n8n uses sits there until the write proxy is built. But a Slack token has scopes that limit it, and it can be revoked. This key has no scope and [no end date][go-expiry]. Whoever holds it can make tokens for any Google API its account has a role for. With domain-wide delegation, they can also act as people in the company. It works until someone deletes it at Google. The rules above hold our blocks, not someone who takes the key out of n8n. Only what the account itself may do limits that person. So the card says how to keep that small.
8. **The card and the form say:**
   - "Make a service account for this alone. Give it no roles and no domain-wide delegation. Its key has no end date, and can do all the account can."
   - "Share only the sheets workflows need with its email. Viewer lets them read a sheet, and Editor lets them change it."
   - "Workflows can use any sheet shared with this account, for anyone who builds them."
   - "The test only signs in. It opens no sheet."

### 3. Both say they were tested against a stand-in

Confluence's form and card say "Tested against a stand-in, not yet a real Confluence server." Google's say "Tested against a stand-in, not yet a real Google account." The line comes from the catalogue. The pull request that saves evidence from a real server or account takes it out.

## Every rule it touches

| Rule | Old | New | Strength |
|---|---|---|---|
| ADR 0061, section 4, systems that sign in | Five systems have no form. | Two of them have a form that needs no sign-in. Nothing relays a sign-in, and `N8N_SKIP_AUTH_ON_OAUTH_CALLBACK` is still never set. | Changed, for these two only |
| Same section, real keys stay in the platform | The platform makes a key in its own n8n for each system, never in the sandbox. | The same for Google Sheets. Confluence's token isn't in n8n at all. | Same for Sheets, stronger for Confluence |
| Same section, every key reaches only its own system | A key held to its own host goes on any block that takes its type. | The Google key goes on the Google Sheets block only. Other keys don't change. | Stronger for Sheets, same for the rest |
| Same section, a changed system pauses its live workflows | Address and account are in the deploy record. | The same. Confluence's account is its `userKey`, and Google's is the email. | Same |
| Same section, which systems the deploy record names | Each system the workflow report says a step reads or changes. A step the class file doesn't know names none. | Those, and every system whose key a step carries, whatever the step does. So a changed account also pauses a workflow that only adds rows to a sheet. | Stronger, for every system |
| Same section, an address of the platform's own is refused | Read as written and as it resolves, when the key is saved. | The same, and Confluence's is checked again at each connection. | Stronger for Confluence |
| ADR 0061, answer 5, and its DG13 amendment | Our Read block reads what the key reaches, for anyone who builds. The card says so. | The same, with the same note on Confluence's card. | Same |
| ADR 0045, amendment of 15 Nov, point 4, the sweep | A key whose changed time moved is deleted and made anew. | The same. In the proof, Google's key never moved it. | Same |
| AGENTS.md, "n8n holds the real key for every system" until the write proxy | True for every system. | Not for a self-hosted Confluence. The Confluence pull request changes this line. | Stronger |
| ADR 0051, section 2, which blocks load and who makes keys | n8n loads its Google blocks. Only the platform makes a key there. | The same. The Google blocks still load, and this key stays off all but one. | Same |
| ADR 0059, n8n's SSRF protection | n8n refuses private addresses, and lets through by name only the hosts its blocks must call. | The same. Google's hosts are public, and n8n never calls this Confluence, so no name is added. The class file's rows don't change. | Same |
| ADR 0063, the Teams setup | Its addresses aren't System keys, because each System key becomes a key in n8n. | Teams doesn't change. Confluence's token is now a System key that isn't in n8n. | Same |
| ADR 0067, the live check | Asks about writes to Jira and Confluence. | The same. This Confluence takes no writes. For Sheets it says "Not checked", as for any other system. | Same |
| ADR 0069, and ADR 0070, section 2 | Only an Admin connects a system. Under Ask by risk, a version goes live without an Approver only if none of its parties connected a system it uses. | The same for both. | Same |

ADR 0070's risk labels don't change. Reading rows is a known read. n8n's other Sheets steps aren't classed as reads, so a workflow that uses one never counts as "only reads and reports".

## Considered options

| Option | Why not |
|---|---|
| **Wait for ADR 0071** | Neither system needs its lent tokens, and it waited for an answer from the team lead when we chose. |
| **Read the company's Confluence with n8n's HTTP Request block** | The token would sit in n8n, and the block can also write. Our Read block can do neither harm. |
| **Trust the allowed domain to hold Google's key to Sheets** | It only limits HTTP Request. n8n's Drive and BigQuery blocks ignore it, as the proof showed. |
| **Keep Google's private key in platform-api and lend n8n a short token** | Safer, and possible once ADR 0071 has built lent tokens. Until then n8n holds the key itself, with the risk section 2, point 7, describes. We can move it later without changing the form. |

## What could go wrong

- **A token with too much access.** A Confluence access token can do all its owner can, writing included. Our adapter only reads, but a stolen token isn't limited by that. This is why the card asks for a shared account with read access only.
- **More than sheets.** n8n's Sheets block also asks Google for some Drive access, and its oldest version asks for all of it. So the card asks for an account made for this alone, with no roles and no domain-wide delegation, and only the sheets it needs shared with it.
- **Google's key taken out of n8n.** It works anywhere, with no scope and no end date, until someone deletes it at Google. What the card asks for keeps the loss to the sheets shared with the account.
- **A company certificate.** platform-api trusts only public certificate authorities today. A server with NCS's own certificate can't connect until the certificate setting is built (ADR 0071, build step 15). The test says so.
- **A token that ends.** A Confluence access token can have an end date. Until the platform warns about it, the card says Not working once Confluence refuses the token. The warning stays in ADR 0071's step 6.
- **Google says no.** Since May 2024 Google blocks service account keys in new organizations until an admin allows them, and a company can stop files being shared outside it. Then signing in as a person (ADR 0071) is the other way.

## Build order

Two pull requests.

1. **Confluence first,** because it is the one the sponsor may need. The form, the mark that keeps its key out of n8n, the guarded client, our own test, the key read at each call, the words for n8n's Confluence block, and the card. `e2e/mock_confluence` takes only the Cloud's email and API token today, so it learns to take an access token and to answer with a user's name and `userKey`. The test fits the module PR #572 adds. It changes AGENTS.md's line about n8n holding every real key, and the term System key in `GLOSSARY.md`.
2. **Google Sheets.** The catalogue entry, the two switches, the own-block rule with its test over n8n's block list, the switch to the service account, and the card. The proof's checks become tests.

## What still needs a real one

- **Confluence:** that a token from the company's version works for the test, a page and the list of pages, and what an expired token answers. Also that its answer holds a `userKey`. [Atlassian's docs for 9.0][at-userkey] show one beside the user's name, and the page for 7.9 doesn't list it. Without one, the test doesn't pass. It needs version 7.9 or later, and NCS has to allow tokens.
- **Google:** that n8n's test passes with a real key, what a run says when a sheet isn't shared, and whether the company lets people share with an address outside it.

## For the checklist

`docs/design/connect-apps-checklist.md` isn't on main yet. PR #568 adds it, and its parts 3 and 4 already cover these two. When both are on main:

- **Part 3, Confluence your company hosts:** use a shared account that can only read the spaces the team needs. Make the token in Confluence 7.9 or later, and note the day it ends. The network table needs a row: platform-api calls the server's address, and n8n calls nothing.
- **Part 4, Google Sheets with a service account:** someone with a Google Cloud project makes an account for this alone and its key, with no roles and no domain-wide delegation. Share only the sheets it needs with its email, as Viewer to read or Editor to change. Google counts the account as outside the company. An organization made since May 2024 blocks such keys until its admin allows them. n8n makes both calls, so platform-api needs neither address for this way.

## How we'll know it works

- An Admin connects a Confluence server on Settings, Systems, and a deployed workflow reads a page from it. Nobody edits a settings file. n8n holds no key for it, before and after a sweep.
- A server that redirects to another host, and an address that starts pointing at the platform after it was saved, each get no token. Away from a test environment, an `http` address gets none either.
- An Admin adds a Google service account, and a deployed workflow reads a shared sheet. Of every n8n block type that can name the key, only the Google Sheets block gets it.
- Swapping the Confluence account or the service account's email pauses the live workflows that use it. A new token or key for the same account pauses nothing, and neither does a new name for the same Confluence user.

[at-userkey]: https://developer.atlassian.com/server/confluence/rest/v900/api-group-user/
[go-email]: https://docs.cloud.google.com/iam/docs/service-accounts-create
[go-expiry]: https://docs.cloud.google.com/iam/docs/best-practices-for-managing-service-account-keys
[go-project]: https://docs.cloud.google.com/resource-manager/docs/creating-managing-projects
