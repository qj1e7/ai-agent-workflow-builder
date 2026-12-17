---
status: accepted
---

# Admins connect systems in our app, and platform-api keeps each sign-in and lends n8n a short-lived token

**Accepted on 17 Dec 2026 by the team lead, before it is built.** An independent review read it twice that day, and its points are in the text.

Confluence, Microsoft Teams, Outlook, Google Sheets and Salesforce can't be added today. Settings, Systems says each one "needs an app the platform doesn't have yet" (#514). This ADR says how an Admin connects them without opening n8n, starting with Confluence.

In short:

- **platform-api holds the sign-in.** It runs the sign-in itself, keeps the long-lived tokens sealed, and is the only one that refreshes them. n8n gets a token that ends within the hour.
- **A service account comes first** where the provider has one. It is simpler and doesn't end when a person leaves. Signing in as a person is the second way.
- **A self-hosted Confluence needs neither.** It takes an access token, and only our own Read block can reach it.

## The team lead's answer

On 17 Dec 2026 we asked: may platform-api change a key in n8n in place, when that key holds only a lent token? **The team lead said yes, for short-lived keys only.**

A lent token is all n8n gets for a system that signs in, such as Confluence. It works for about an hour, at one address, and comes with no refresh token. So platform-api must put in a new one about every half hour.

- **The rule** (ADR 0045, 15 Nov 2026, point 4): "A key is never changed or moved in place."
- **What it gains:** "The one exception is a key that holds only a lent token. platform-api may replace its data, and it records the changed time n8n answers."
- **Every other key keeps the rule whole.** It is deleted and made again, a long-lived key such as Google's service account key included.

**What guards the change.** One lock keeps every other sweep, save and test away meanwhile. The sweep stays as strict as it is now: it still deletes and makes again any key whose changed time isn't the one on record, these keys included. n8n can't limit the right to lent tokens, so our code and a test do.

## What it amends

It amends three ADRs. Each has a note that says so.

- **ADR 0045, amendment of 15 Nov 2026, point 4,** the rule above.
- **ADR 0061, section 4,** which planned to relay n8n's own sign-in, and gives these systems no form until then. ADR 0078 changed that line first, for two of them only: a self-hosted Confluence, and Google Sheets by service account.
- **ADR 0067, section 5,** whose check at a run's first call asks only about writes.

## Context

### What n8n can do

Read from the code of n8n 2.42.6, the version we pin. The rows marked "ran" were also run on 17 Dec 2026, against a stand-in for Atlassian on a network with no way out.

| Fact | How we know |
|---|---|
| n8n's Confluence block takes a person's sign-in or an Atlassian service account. It takes no email with an API token. | Code |
| That block calls only `api.atlassian.com`, so it can't reach a self-hosted Confluence (Data Center). | Code |
| n8n's Teams block takes only a sign-in. Its Outlook block takes a sign-in or an Entra app. Its Sheets block takes a sign-in or a Google service account. Its Salesforce block takes a sign-in or a signed key (JWT). | Code |
| n8n's own sign-in for Confluence sends `state` but no PKCE. | Code |
| For a key of the kind `authorizationCode`, n8n refreshes only during a run, after the system refuses the token. For `clientCredentials`, it also gets a token by itself before the first call, when the key holds none. | Code |
| n8n's test of a signed-in key only looks whether a token is there. It calls nothing. | Ran |
| Our platform can make a key that already holds an access token, through n8n's public API. The Confluence block then reads with it. | Ran |
| With no refresh token in the key, n8n never calls the provider's token address. It can't become a second refresher. | Ran |
| Replacing the whole of a key's data puts the new token in use. Changing only the token with n8n's partial change does nothing: n8n keeps the old one and still answers 200. | Ran |
| A run that is already going picks up the new token when the old one is refused. | Ran |
| Using such a key never moves its changed time. n8n's own service account key moves it at every new token, and our credential sweep would then delete that key. | Ran |
| A key held to `api.atlassian.com` can't be sent elsewhere by an HTTP Request block. | Ran |
| When the system answers 401, the step fails with "OAuth access token expired and no refresh token is available". The code says so for a missing scope too. | Ran for a refused token |

### What the providers say

Read on 17 Dec 2026.

| | Atlassian Cloud | Microsoft | Google | Salesforce |
|---|---|---|---|---|
| PKCE | Not in [its docs][at-3lo]. An [open request][at-pkce] asks for it. | [Recommended for every app][ms-code] | Not in [its web server docs][go-web] | [Required for every new app since August 2026][sf-rules] |
| Refresh token | [A new one at each refresh. The old one works for 10 more minutes.][at-3lo] | [A new one at each refresh. The old one still works.][ms-refresh] | [No new one. A refresh answers with an access token only.][go-web] | [A new one at each refresh. Using an old one ends the sign-in.][sf-rotate] |
| Ends when unused | [90 days][at-3lo] | [90 days][ms-refresh] | [6 months, or 7 days while the app is in testing][go-oauth] | [30 days][sf-rules] |
| Withdraw a token | [Its docs][at-3lo] name no call | [Only a call that ends all the person's sign-ins][ms-revoke] | [Yes. It ends every token the app holds for that account.][go-web] | [Yes, a refresh token with its access tokens][sf-revoke] |
| The account's own id | [`accountId`][at-user] | [`oid`. Names and emails can change.][ms-id] | [`sub`. Never the email.][go-sub] | The organization's and user's ids. Not checked yet. |
| Redirect address | [Any address the app can open][at-3lo] | [https, or http on localhost. Must match exactly.][ms-reply] | [https, or localhost. A public ending such as `.com`, and no IP address.][go-web] | [https, or an app's own scheme. Must match one on the app.][sf-redirect] |
| Without a person | [Service account. An organization admin makes it, and 5 are free.][at-sa] | [An Entra app for mail, limited to chosen mailboxes][ms-rbac]. [Posting in a channel needs a person.][ms-post] | Service account. [Organizations made since May 2024 block its keys until an admin allows them][go-keys], and [it counts as outside the company][go-sa]. | [A signed key][sf-jwt] with an [integration user][sf-user]. It never gives a refresh token. |

Neither Atlassian nor Salesforce says if http on localhost works.

A self-hosted Confluence has had [personal access tokens][dc-pat] since 7.9 and a [sign-in of its own][dc-oauth] since 7.17. The sponsor's Confluence is probably self-hosted (`docs/design/devnet-move.md`, question 3).

## Decision

### 1. platform-api keeps the sign-in and lends n8n a token

1. **The long-lived parts stay with the platform.** The refresh token, a service account's secret and the app's secret are sealed through the same vault port as every System key (ADR 0061). n8n never gets them, with one exception: Google's service account key (section 2).
2. **n8n gets a lent token.** The platform makes one key in its own n8n for each connected system, with a fixed id. The key holds an access token, the one host it may be sent to, and the time the token ends (`n8n_expires_at`). Without that time, n8n's Confluence block takes a missing page for an ended token. The token usually lasts about an hour. The key always says `authorizationCode`, because with `clientCredentials` n8n would try to get tokens by itself. A test holds both that and the result: when a lent token is refused, n8n calls no token address.
3. **platform-api is the only refresher.** A loop looks every minute. When a lent token has less than half its time left, platform-api gets a new one and lends it. To lend is to replace the key's whole data in n8n, then record n8n's new changed time and the new data's fingerprint, which the sweep compares. The sweep's rule stays as strict as it is now. The team lead allowed this for a lent token only.
4. **Two locks, both in the database.** An Azure deploy runs two copies of platform-api for a moment, and the lock the sweep takes today works inside one copy only (`n8n_credentials.py`). No copy holds both locks at once.
   - **The sign-in's own row,** while a copy asks the provider for a new token. It saves the new refresh token before it lends the access token.
   - **The key lock,** one for all the platform's keys in n8n. A lend holds it from replacing the data to recording it. A sweep holds it from listing the keys in n8n to making the last one again. Saving a key, testing one and planting the daily test key take it too.
   - **Today's lock stays in front of the key lock.** A caller first waits its turn inside its own copy, and only then takes a database connection, as `Database.holding` does for a workflow. So each copy has at most one caller waiting on the database. Without that turn, the waiting callers could take all 8 connections of the pool (`db.py`). The holder needs one more of them to read its own list of keys (`_remove_foreign`), and nobody would move.
   - **A holder that loses its connection stops.** PostgreSQL frees the lock when the connection that took it drops, and the holder doesn't notice by itself. So it asks that same connection a short question just before each change in n8n and each line it records. With no answer, it changes nothing more. One call to n8n may already be on its way. The next sweep puts that right, as for a copy that stops halfway.
   - **Two checks read the platform's list of keys under the key lock too.** A key is off that list for a moment while a sweep makes it again or an Admin saves it. The credential sweep turns off a live workflow whose key isn't on the list. The drift check (`builder/sweep.py`) grades each version again after a release that changes the safety checker's rules, which is also when two copies run. If a key is off the list then, the version is marked as one that can't run. Each of its runs stops at the first call until something grades it again. The drift check holds the lock only while it reads the list. A lend never takes a key off it.

   | Who holds the key lock | What the other copy does |
   |---|---|
   | A lend | Its sweep waits, and only then lists the keys. A lend is one call to n8n and one line in our database. |
   | A sweep | Its lend waits. The old token has about half an hour left. Then it reads the newest token from the database, so it never puts an older one back. |
   | A copy that stops halfway | PostgreSQL frees the lock. If n8n has the new token and the database doesn't say so, the next sweep deletes the key and makes it again with the newest token. A step that needs the key in that second fails, and the run can be started again. |
5. **A stop in the middle of a refresh.** platform-api may stop after the provider answers and before it saves the new refresh token. It then tries the old one when it starts. Microsoft still takes it, and Google's never changed. Atlassian takes it for 10 minutes. **If platform-api is down longer than that, the sign-in is lost, and an Admin signs in again.** Salesforce ends the sign-in at once, which is one more reason to use its signed key. A service account has no refresh token to lose.
6. **The platform reads with the same sign-in.** Our own Read block, the pick lists, the connection test and the live checks call Confluence from platform-api. They use the same token, so there is one connection for each system, not two.
7. **Never the sandbox.** No part of a sign-in goes to the sandbox n8n, the lent token included. Where a practice run reads a real system (ADR 0062, proposed), platform-api does the reading.

Changing a key in place needs one more right in n8n, `credential:update`. It joins `PLATFORM_API_SCOPES` in `n8n.py`. The platform's n8n API key must be made again to get it, and no person does that. platform-api makes a new one each time it starts, with the rights its code lists, so deploying the release is enough for a running stack. Bootstrap has an n8n API key of its own (`API_KEY_SCOPES`). It lends nothing, so its rights stay as they are.

### 2. Two ways to connect, and the simpler one first

Both ways end in the same lent token, so the rest of the platform sees no difference. Only Google Sheets by service account skips it.

| System | First choice | Second choice |
|---|---|---|
| Confluence Cloud | Service account | Sign in as a person |
| Confluence, self-hosted | Personal access token, for our own Read block | None built. Its own sign-in can come later if NCS forbids tokens. |
| Microsoft Teams | The Teams posts we have (ADR 0063), for notices and approvals | Sign in as a person, for n8n's Teams block |
| Outlook | Entra app, limited to the mailboxes it needs | Sign in as a person |
| Google Sheets | Service account, with each sheet shared to its email | Sign in as a person |
| Salesforce | Signed key with an integration user | Sign in as a person |

- **Why a service account first.** It has no redirect and nothing that rotates. It keeps working when a person leaves, changes their password or forgets to use it. Its access is its own, so it never reads what one person happens to see.
- **Google's service account needs no lent token.** n8n's key for it saves no token, so the sweep leaves it alone and the form we have can take it. ADR 0078 ran it on a real n8n, and adds one rule: the key goes only on n8n's Google Sheets block. It is then a System key, and its private key sits in n8n until the write proxy is built. It can do more than a Slack token there. A Slack token has scopes and can be revoked. This key has no scope and no end date, and it can make tokens for any Google API its account has a role for. So the card asks for an account made for this alone, with no roles and no domain-wide delegation, and only the sheets it needs shared with it. A company that stops people sharing files outside must allow the account's address.
- **Signing in as a person** should still use a shared account, such as a support bot, never someone's own. The form says so.
- **The self-hosted card is honest.** It says n8n's own Confluence block can't reach that server, and the drafter never proposes the block for it.

### 3. The app registered with each provider

- **One sign-in app for each provider and each environment,** named "AI Workflow Builder (environment)". Local, the Azure test environment and DevNet never share one, so a leaked secret opens only one of them.
- **Who owns it.** During the project, a shared team account. At handover, CODESparks registers its own apps under an account its team owns, such as a service mailbox, and not one person's. Nothing in the code names an app, so this is a change in Settings.
- **Who enters it.** An Admin opens the system on Settings, Systems and fills in the client ID and secret once. The page shows the exact redirect address to copy. The secret is sealed and never shown again. A deploy may also give both from Key Vault as a starting value, as it can for other keys.
- **When the secret ends.** Microsoft's app secrets end on a date. The form asks for it, and the card warns 14 days before, as a model key does.

`docs/design/connect-apps-checklist.md` lists what a person registers, in plain words.

### 4. The sign-in, step by step

1. **Start.** The Admin types the site's address, picks By signing in, then Read or Read and change, and presses Sign in with Atlassian. The address alone decides what the form asks: at `atlassian.net` a service account or a sign-in, anywhere else an access token. The Portal opens a new tab and asks platform-api to start. Only a Settings editor may.
2. **platform-api records one attempt.** It holds the system, the address, what was asked for, the Admin, the person really acting, a hash of a random `state`, the sealed PKCE verifier, and an end time 10 minutes away. A new attempt for that system by that Admin ends the earlier one. platform-api answers with the provider's address. It builds that address from a list in code, never from the request.
3. **The person signs in at Atlassian,** in the new tab, and agrees. The platform never sees a password.
4. **Atlassian sends that tab back** to `https://<the app>/connect/atlassian`. Each provider has its own address, so one provider's answer can't be used as another's. The page takes the code out of the address bar, hands it to the app's waiting tab in the same browser, and closes. If the browser keeps it open, it says "You can close this tab. The platform carries on in the other one." If no tab of ours answers it, it says "Nothing is waiting for this sign-in. Start again on Settings, Systems."
5. **The waiting tab finishes.** It takes a message only while it waits, and only with the `state` in the address platform-api gave it for this attempt. It ignores every other message. It sends the code and the `state` with the Admin's own sign-in to our app. platform-api marks the attempt as used in one database statement. That works only if the attempt is open, unused, for this provider, and started by this same Admin with the same person really acting. It checks the Admin's role again.
6. **platform-api swaps the code for tokens** with the app's secret and the PKCE verifier, at the address in its own list.
7. **It tests, then saves.** Nothing is saved until the connection test passes. Until then the old key stays in use. If the account isn't the one from before, the form asks first (section 7), and the new tokens wait sealed in the attempt.
8. **An attempt nobody finishes** ends after its 10 minutes, and platform-api deletes its tokens. It first withdraws them at Google and Salesforce, which have a call for it. At Google it leaves that out when the account is the one in use, because the call would end that sign-in too. Atlassian names no such call, and Microsoft's would sign the person out everywhere. There the access token ends within about an hour, and the refresh token after 90 days unused.

What this stops:

| Attack or accident | What stops it |
|---|---|
| Another Admin's sign-in lands in my session | The attempt belongs to the person who started it. Anyone else's finish is refused. |
| A forged link to our redirect address | It has no open attempt, or one that isn't this person's. |
| The same answer sent twice | An attempt is used once. |
| Someone reads the code in a log or the address bar | The code is no use without the app's secret and the verifier. The web server keeps no query in its log for these addresses. |
| A changed redirect address | It comes from `PUBLIC_BASE_URL` and the list in code, and the provider compares it exactly. |

A finish that platform-api refuses always shows the same words: "This sign-in can't be used. Start again." The log has the reason. A sign-in the person cancelled, and an account that can't open the site, each say so plainly.

**Why a second tab.** The same form can open in the chat, beside a draft that needs the system. Sending that tab to Atlassian and back is simpler to build, but the Admin would lose the draft's place. A Microsoft code also lasts only about a minute, and the waiting tab is already signed in to our app. Our pages cut the link between a tab and the one that opened it (`Cross-Origin-Opener-Policy: same-origin`), so the two tabs talk through a channel the browser gives to pages of one site (`BroadcastChannel`). We ran this with that header in Chromium 140 and WebKit 26, the engine Safari uses. The code arrived, and the tab closed itself. Firefox isn't checked.

**PKCE.** We send it to every provider. Atlassian's docs don't mention it, so there it may add nothing. The secret, the single-use `state` and the check on who finishes still hold.

### 5. One site, and the connection test

- **The address is one site.** One Atlassian sign-in can reach several sites. The Admin types the address of the one to use. The test looks it up in the list Atlassian gives, and refuses a sign-in that can't reach it. The card says if the sign-in also reaches others.
- **A version uses that site only.** Checks before deploy read the Site of each Confluence block. It must be the address on the card, written out. An expression there, or another site, doesn't pass.
- **The test only reads.** It makes three GET calls: the sites the sign-in reaches, the account's name, and one space. It runs from platform-api, when the Admin connects, on Check now and once a day. n8n's own test isn't used, because it proves nothing for such a key.
- **The card says what the test found:** the site, the account, and whether the sign-in can read, or read and change.
- **The same account means the same id at the provider,** never the same name or email, which can change or pass to someone else. The deploy record keeps the id beside the name, and only the id is compared. A self-hosted Confluence's is the user's `userKey`. **Google Sheets by service account is the one exception. There the email is the account,** because n8n's form for that key has no field for the id. It is safe there. A service account's email can't be changed, and it holds the id of its Google project, which Google never gives out twice. If the account is deleted and made again under the same email, the old key stops working, and only an Admin can save a new one (ADR 0078, section 2). Where a provider doesn't tell a service account its id, the client ID is used.

### 6. The least access that works

The Admin picks Read or Read and change. Read is the default.

| System | Read | Read and change adds |
|---|---|---|
| Confluence Cloud | `read:page:confluence`, `read:space:confluence`, `read:content-details:confluence` | `write:page:confluence` |
| Microsoft Teams | `User.Read`, `Team.ReadBasic.All`, `Channel.ReadBasic.All` | `ChannelMessage.Send` |
| Outlook, signing in | `User.Read`, `Mail.Read`, `Mail.Read.Shared` | `Mail.Send`, `Mail.Send.Shared` |
| Outlook, Entra app | `Application Mail.Read` in Exchange, for the chosen mailboxes | `Application Mail.Send`, the same way |
| Google Sheets | `spreadsheets.readonly` | `spreadsheets` |
| Salesforce | `api`, with a read-only permission set | `api`, with edit rights on the objects used |

A person's sign-in also asks for `offline_access`, or the provider's word for it, so platform-api can refresh. Google's also asks for `openid` and `email`, for the account's id and the name on the card. n8n asks for far more by default, such as deleting pages and managing calendars. We ask for none of that. A new scope for a workflow that needs one is a small change to this table and to the list in code.

Nobody picks for a service account, because its access is fixed when the provider makes it. Either way, the card says what the provider reports it gave, not what the Admin asked for.

**A step that needs more.** When a sign-in lacks a scope, Atlassian answers 401, and n8n then says the sign-in has expired. That would send an Admin to the wrong fix. So Checks before deploy compares what each step does with what the sign-in may do: "Confluence can only be read with this sign-in." If it still happens in a run, platform-api tries the sign-in itself before it says which of the two it was.

### 7. When a sign-in ends

| What happened | What people see | Live workflows |
|---|---|---|
| The provider says the sign-in is over: withdrawn, too old, or the account was closed | Not working, in the words a refused key has today: "Confluence does not accept the key." The button is Fix Confluence, and Needs you has the same row. | Not paused. Each run stops at its first call, as below, and can be started again. |
| The provider doesn't answer | "Confluence is not answering.", once no lent token is left | The same. platform-api keeps trying. |
| An Admin signs in again, at the same address with the same account, for the same access or more | Working. Recorded as a renewal, with the access before and after. | Nothing pauses, and no deploy is needed. |
| An Admin signs in with another account, another address, or the other way to connect | Working. Before saving, the form says how many live workflows this pauses. | Each one that uses it pauses until it is deployed again, as today. |

- **What stops a run that only reads.** The run's first call does: Record the run, or our own first block. Code puts one before every other block, and a live version without one is taken off (ADR 0051). Today that call checks only writes (ADR 0067, section 5). It will also look up, in our own database, each system the deploy record names. If a sign-in there is over, the run stops before any block, in the live check's words: "Confluence refused the key. An Admin checks it on Settings, Systems." If no lent token is left because the provider doesn't answer, it says "Confluence didn't answer, so nothing ran."
- **It can stop a run that would have been fine,** and we accept that. At the first call nobody knows which branch the run will take, so a sign-in that is over stops it even if its branch never calls that system. The check on writes does the same. A lent token may also have some minutes left when the provider says the sign-in is over. We don't use them up, because someone may have withdrawn the sign-in on purpose, and the token could end halfway through the run. Stopping here costs little: nothing was read or written, and the run can be started again. When the provider only doesn't answer, runs go on for as long as the lent token lasts.
- **What that call can't see.** A sign-in can end while a run is going, or before platform-api has noticed. Then Confluence refuses the token, and n8n's own block fails there with "OAuth access token expired and no refresh token is available". The steps before it have already run. platform-api tries the sign-in itself, and the stopped run names the step and says the same words as above.
- **More access pauses nothing, and that is safe.** It only widens what the key could do. A write still needs a deployed version that has that write in it. Code set that version's risk level from its blocks, not from the sign-in, and it passed the approval the team had chosen (ADR 0070).
- **Going from Read and change down to Read is not a renewal.** The form names each live workflow that changes Confluence, and saving pauses those until they are deployed again. Read-only ones keep running.
- **It is found early.** platform-api refreshes whether or not a workflow runs, so a withdrawn sign-in shows within the hour, not on the morning of a quarterly review. It also keeps a sign-in from ending because nobody used it.

### 8. Who may do it, and what is logged

- **Admins only** (ADR 0069). Setting up an app, starting, finishing and checking take `SettingsEditor`. Finishing checks the role again. Whoever signs in counts as connecting the system (ADR 0070, section 2). Everyone can see whether a system works.
- **The settings history gains one line** for each app set up or changed, sign-in added, renewed or changed, sign-in refused, and sign-in that ended by itself. Each line names the person, the system, the address, the account, the way and the access. It never holds a code, a `state` or a token.
- **Act as** works as on every other Settings page. The log says "Alice, acting as Carol". Acting as someone never changes who signed in at Atlassian, and that account is what the card names. Switching person in the middle ends the attempt.

### 9. DevNet and company certificates

- **The provider never calls us.** The redirect happens in the Admin's browser, so a private address works. It must be https with a real name. Google also refuses a name whose ending isn't public.
- **Calls out** go from platform-api to the provider's sign-in and API addresses, and from n8n to the API address. The checklist names each host, for NCS's allow list.
- **Company certificates.** One deploy setting names NCS's certificate file, and platform-api and n8n both trust it. There is never a switch to skip the certificate check.
- **A proxy** waits for NCS's answer (`devnet-move.md`, question 5), because the address guard ignores proxies today (ADR 0022).

### 10. What a stand-in proves, and what needs a person

| Built and tested against a stand-in, with no account | Needs a real app or account, made by a person |
|---|---|
| The attempt, `state`, PKCE, one use, the 10 minutes, and the wrong person finishing | That Atlassian's consent page shows our app and these scopes |
| Rotation, a used refresh token, a withdrawn sign-in, no answer | That three read scopes are enough for the test and n8n's read steps |
| Lending, replacing in the middle of a run, two copies of platform-api | Whether a service account can read its own name and id |
| Refused, wrong site, several sites | That sharing the Atlassian app lets another account sign in |
| A message for another attempt, a tab that stays open | That Atlassian takes `http://localhost:8080` as a redirect address |

`e2e/mock_confluence` grows a sign-in page, a token address and `api.atlassian.com`'s paths.

## Considered options

| Option | For | Against |
|---|---|---|
| **A. platform-api keeps the sign-in and lends a token** (chosen) | One refresher. PKCE. Our own reads and n8n share one connection. Nothing long-lived in n8n. The sweep's rule stays strict. | Code for each provider, and a key to replace about every half hour. |
| **B. n8n keeps the sign-in, and we relay its callback** (ADR 0061's plan; worked in spike P10) | n8n does the exchange and the refresh. | n8n never gives a key back, so our Read block, pick lists, test and live checks would need a second sign-in. No PKCE for Confluence. An unused key ends quietly. The sweep's rule must be loosened, and the spike found a gap in the looser rule. |
| **C. We sign in, then hand every token to n8n** (worked in spike P10) | No relay. | Two holders of a refresh token that rotates. With Salesforce, the second use ends the sign-in. The long-lived token sits in n8n. |
| **D. Service accounts only** | The least code. | No Teams posts through n8n's block. Stuck wherever nobody can make a service account. |
| **E. n8n's own service account keys** | n8n gets the tokens. | The secret sits in n8n, the sweep would delete the key after its first use, and our own reads can't use it. |

### How a new lent token gets into n8n

We chose the first column. The second was the rule as it stood.

| | Change it in place | Delete it and make it again, as the rule says today |
|---|---|---|
| A run at that moment | Finds the old token or the new one. | Finds no key, usually for well under a second (from spike P10's timings). A step that needs the key then fails, and the run stops halfway. That moment comes about 48 times a day for each system. |
| If platform-api stops halfway | A key is still there. The next sweep makes it again, with that short gap once. | There may be no key for up to a minute, until the next sweep. |
| What platform-api may do in n8n | Gains the right to change a key. n8n can't limit it to lent tokens, so our code and a test do. | Nothing new. It can already make and delete keys. |

Deleting keeps the old rule whole for every key. But it builds in a rare failure that support staff would find hard to explain, and it could hit the quarterly access review.

## Consequences

- If platform-api is down for longer than a lent token lasts, steps that use it fail. Every run already needs platform-api at its first call, so few runs reach that point.
- The write proxy (ADR 0061) still comes later. Until then a leaked lent token works for an hour at most, and only with the access in section 6.
- Copying one environment's database to another would make two refreshers. Each environment signs in by itself.
- ADR 0063 left open that "Teams" names two things in a deploy record. n8n's own key is recorded as "Microsoft Teams account", so saving it never replaces a Tell's place.
- AGENTS.md doesn't change yet, because its rules say what is true now. Steps 3 and 4 of the build order change it.

## Build order

Each step is one pull request with its own tests, small enough for a person to review, unless it says otherwise. Step 1 is deployed before step 3, because a copy that doesn't know the key lock would still sweep past it. Steps 2 to 4 together meet the "Done when" of #514.

**A self-hosted Confluence and Google Sheets by service account go first, through ADR 0078.** They were steps 6 and 12. Neither needs a lent token: one takes a plain access token, and the other is a System key, not a sign-in. ADR 0061, section 4, gave both no form, and ADR 0078, accepted on 17 Dec 2026, changed that line for these two alone. They are built in two pull requests of their own. The steps below keep their numbers.

1. **The key lock. Built in #584.** It changes no rule. The lock moves from one process to the database, as section 1, point 4, says. A test runs two copies of platform-api on one database and one n8n. While one copy tries a key an Admin saves, the other sweeps. Before this step that sweep deleted the key, and the Admin was told the system didn't accept it. A second test has more callers waiting than the pool has connections. A third drops the holder's connection.
2. **Confluence Cloud by service account: the form and the token.** The form, getting a token and the connection test. The stand-in answers for Atlassian. It stays hidden until step 4, because no workflow can use it yet.
3. **Lending the token to n8n.** The new right, the key, its replacement, and Not working. One test runs a deployed workflow across two lent tokens. Another stops a copy between replacing the key and recording it, while the other copy sweeps. **This pull request changes AGENTS.md, product safety rules:** the line that starts "Real keys never go into the sandbox n8n" says n8n holds only a lent token for a system that signs in.
4. **The stop at the run's first call.** Then Confluence Cloud is offered. **This pull request changes AGENTS.md too:** the live check's line gains the sign-in that ended.
5. **Which of the two it was.** When Confluence refuses the token in the middle of a run, platform-api tries the sign-in itself. The stopped run then says that the sign-in is over, or that it can only read.
6. **The date a self-hosted Confluence's token ends.** The form asks for it, and the platform warns 14 days before. **The form itself is ADR 0078's,** with everything that reads with it.
7. **Our own reads at atlassian.net** use the same connection, and move to the API paths these scopes allow.
8. **Set up the app and sign in.** The app's form, start, the redirect page and finish. It stays hidden until step 9.
9. **Refresh a person's sign-in.** Rotation, the lock on its row, attempts nobody finishes, and renewal against another account. Then signing in is offered.
10. **Read or Read and change,** with the check before deploy, and the Site check.
11. **Going down to Read.** The form names the live workflows that change Confluence, and saving pauses them.
12. **Moved to ADR 0078.** Google Sheets by service account needs none of the steps here.
13. **Microsoft, in two pull requests.** Teams by signing in, then Outlook by Entra app. Such an app has no mailbox of its own, so the block must name one. **Outlook isn't being built,** the team lead decided on 18 Dec 2026, so Settings goes on saying it needs an app the platform doesn't have. **Teams is built,** and tried only against a stand-in for Microsoft. Its address is the directory (tenant) ID, and a deploy record calls it Microsoft Teams account, because a Tell's place is already called Teams (ADR 0063). A Microsoft token carries whatever the person agreed to before, and it can't be narrowed. So the key goes only on n8n's own Teams blocks, never on HTTP Request. A workflow may do only what Microsoft gave and the Admin picked, both, and the card names what the token can still do beyond that.
14. **Salesforce** by signed key. n8n's block also reads the company's Salesforce address from the key, so the platform puts it there.
15. **DevNet.** The certificate setting, `COMPANY_CERTIFICATES`, is built. A file that can't be used stops platform-api and n8n from starting. An expired certificate doesn't: the log names it, and Settings, Systems warns an Admin from 14 days before it ends. The proxy waits for NCS.

Each provider's step first repeats the "ran" rows above for its own n8n block, because we ran them for Confluence only.

## How we'll know it works

- An Admin connects a real Confluence from Settings, the card names the site and account, and a deployed workflow reads a page. Nobody opened n8n.
- The same workflow runs again two hours later with nobody touching anything.
- Someone withdraws the sign-in at Atlassian. Within the hour the card says Not working, Needs you has one row, and the next run stops before it reads anything. After signing in again with the same account, the next run works with no deploy.
- A second Admin opens the first one's redirect link. Nothing is saved, and the first Admin's old key still works.
- No refresh token, app secret or service account secret is in the sandbox n8n, a log or an answer of our API. None is in the platform's n8n either, except Google's service account key.

[at-3lo]: https://developer.atlassian.com/cloud/confluence/oauth-2-3lo-apps/
[at-pkce]: https://jira.atlassian.com/browse/ECO-283
[at-sa]: https://support.atlassian.com/user-management/docs/understand-service-accounts/
[at-user]: https://developer.atlassian.com/cloud/confluence/rest/v1/api-group-users/
[dc-oauth]: https://developer.atlassian.com/server/confluence/confluence-oauth2-provider-api/
[dc-pat]: https://confluence.atlassian.com/enterprise/using-personal-access-tokens-1026032365.html
[go-keys]: https://docs.cloud.google.com/resource-manager/docs/secure-by-default-organizations
[go-oauth]: https://developers.google.com/identity/protocols/oauth2
[go-sa]: https://docs.cloud.google.com/iam/docs/service-account-overview
[go-sub]: https://developers.google.com/identity/openid-connect/openid-connect
[go-web]: https://developers.google.com/identity/protocols/oauth2/web-server
[ms-code]: https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow
[ms-id]: https://learn.microsoft.com/en-us/entra/identity-platform/id-token-claims-reference
[ms-post]: https://learn.microsoft.com/en-us/graph/api/channel-post-messages
[ms-rbac]: https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac
[ms-refresh]: https://learn.microsoft.com/en-us/entra/identity-platform/refresh-tokens
[ms-reply]: https://learn.microsoft.com/en-us/entra/identity-platform/reply-url
[ms-revoke]: https://learn.microsoft.com/en-us/graph/api/user-revokesigninsessions
[sf-jwt]: https://help.salesforce.com/s/articleView?id=xcloud.remoteaccess_oauth_jwt_flow.htm&type=5
[sf-redirect]: https://help.salesforce.com/s/articleView?id=xcloud.configure_external_client_app_oauth_settings.htm&type=5
[sf-revoke]: https://help.salesforce.com/s/articleView?id=xcloud.remoteaccess_revoke_token.htm&type=5
[sf-rotate]: https://help.salesforce.com/s/articleView?id=005316711
[sf-rules]: https://help.salesforce.com/s/articleView?id=release-notes.rn_security_oauth_controls_new_apps.htm&release=262&type=5
[sf-user]: https://help.salesforce.com/s/articleView?id=platform.integration_user.htm&type=5
