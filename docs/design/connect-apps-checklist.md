# What to register at each provider

This is the list for a person. It says what to set up at Atlassian, Microsoft, Google and Salesforce so an Admin can connect each system on Settings, Systems. ADR 0071 says why. Nothing here works in our app until its build step is done, so do each part when that step starts. Skip the parts for Outlook and Salesforce: the team lead decided on 18 Dec 2026 not to build them.

## Before you start

- **Use a shared account,** such as a team mailbox, to register anything. Never your own, because the app ends with the account.
- **Register each thing once per environment.** The test environment and DevNet never share an app or a secret. Put the environment in the name, such as "AI Workflow Builder (test)".
- **Copy a secret straight into Settings, Systems.** Never put one in chat, email, a document or a pull request. If you lose it, make a new one.
- **`<app address>`** below is the address you open our app at. On a laptop it is `http://localhost:8080`. Settings shows the exact redirect address to copy. Microsoft and Google take that laptop address. Atlassian and Salesforce don't say, so check it there first. If one refuses it, try its sign-in on the test environment instead.

| System | Do this first | Only if you can't |
|---|---|---|
| Confluence at atlassian.net | 1. Service account | 2. Sign-in app |
| Confluence your company hosts | 3. Access token | |
| Google Sheets | 4. Service account | 5. Sign-in app |
| Jira your company hosts | 9. Personal access token | |
| Microsoft Teams | Nothing. Notices and approvals already use Teams posts. | 6. Sign-in app, for n8n's own Teams block |
| Outlook | 7. Mailbox app | 6. Sign-in app |
| Salesforce | 8. App with a certificate | |

## 1. Confluence at atlassian.net, with a service account

**Who:** an Atlassian organization admin. Five service accounts are free.

1. Open `admin.atlassian.com`, then Directory, Service accounts. Make one named "AI Workflow Builder (test)".
2. Give it access to Confluence, and only to the spaces the team's workflows need.
3. Create credentials for it, and pick OAuth 2.0.
4. Pick these scopes:
   - `read:page:confluence`
   - `read:space:confluence`
   - `read:content-details:confluence`
   - `write:page:confluence`, only if a workflow will add or edit pages
5. Copy the client ID and client secret.

**Put in Settings, Systems, Confluence:** the site's address, such as `codesparks.atlassian.net`, then "With a service account", the client ID and the client secret.

## 2. Confluence at atlassian.net, by signing in

**Who:** anyone with an Atlassian account that the team shares.

1. Open `developer.atlassian.com/console/myapps`. Create an OAuth 2.0 integration named "AI Workflow Builder (test)".
2. Under Permissions, add Confluence API, with the same scopes as part 1.
3. Under Authorization, add OAuth 2.0 (3LO). The callback address is `<app address>/connect/atlassian`.
4. Under Distribution, turn on sharing. Until then, only the account that made the app can sign in with it.
5. Under Settings, copy the client ID and secret.

**Put in Settings, Systems, Confluence:** "By signing in", then "App client ID" and "App secret". Then sign in with a shared account, such as a support bot, that can open the site.

## 3. Confluence your company hosts

**Who:** whoever has the service user in that Confluence. It needs Confluence 7.9 or later.

1. Ask the Confluence admin for a user made for the platform, which can see only the spaces the team's workflows need.
2. Sign in as that user. Open the profile, then Personal access tokens, and make one named "AI Workflow Builder".
3. Pick an end date, and write it in the team's calendar. A token may live up to a year, unless the Confluence admin set another limit.
4. Copy the token.

**Put in Settings, Systems, Confluence:** the address and the access token.

**Ask NCS:** which version of Confluence it is, whether tokens are allowed, and who can make the user.

## 4. Google Sheets, with a service account

**Who:** someone who may create a project in the company's Google Cloud.

1. Make a project named "AI Workflow Builder test". Turn on the Google Sheets API.
2. Make a service account in it. Give it no roles.
3. Make a JSON key for it. If Google refuses, the company blocks such keys. Ask its Google admin, or use part 5.
4. Share each sheet with the service account's email. Viewer is enough to read. A workflow that adds rows needs Editor. Google counts this account as outside the company, so if sharing is refused, ask the company's Google admin to allow it.

**Put in Settings, Systems, Google Sheets:** the service account's email and the private key from the JSON file. Then delete the file.

## 5. Google Sheets, by signing in

**Who:** someone who may change the project from part 4.

1. In the same project, set up the consent screen. Pick Internal, so only people in the company can sign in. An External app that is still in testing signs everyone out after 7 days.
2. Add the scopes `openid`, `email` and `https://www.googleapis.com/auth/spreadsheets.readonly`. Use `https://www.googleapis.com/auth/spreadsheets` in place of the last one if a workflow will change a sheet.
3. Make an OAuth client of the type Web application. The redirect address is `<app address>/connect/google`. Google refuses an IP address, and a name whose ending isn't public.
4. Copy the client ID and client secret.

**Put in Settings, Systems, Google Sheets:** "By signing in", then "App client ID" and "App secret". Then sign in with a shared account that can open the sheets.

## 6. Microsoft Teams, and Outlook by signing in

**Who:** someone who may register an app in the company's Entra. Its admin may have to agree to the permissions.

1. In the Entra admin center, open App registrations and make one named "AI Workflow Builder connections (test)". Keep it apart from the app people use to sign in to ours. Pick this organization only.
2. Under Authentication, add the platform Web. The redirect address is `<app address>/connect/microsoft`.
3. Under API permissions, add these Microsoft Graph delegated permissions:
   - For both: `User.Read`, `offline_access`
   - For Teams: `Team.ReadBasic.All`, `Channel.ReadBasic.All`, and `ChannelMessage.Send` if a workflow will post
   - For Outlook: `Mail.Read`, `Mail.Read.Shared`, and `Mail.Send`, `Mail.Send.Shared` if a workflow will send
4. If the company asks for it, an Entra admin presses Grant admin consent.
5. Under Certificates & secrets, make a client secret. Note the date it ends.
6. Copy the application (client) ID, the directory (tenant) ID and the secret's value.

**Put in Settings, Systems, Microsoft Teams:** the directory ID first, then the application (client) ID, the secret's value and the date it ends. Pick Read, or Read and change if a workflow will post. Then sign in with a shared account that is a member of the teams and channels it should post in. This key is only for n8n's own Teams block. Notices and approval requests keep using Teams posts. **For Outlook,** do the same under Outlook, with an account that can open the mailboxes.

## 7. Outlook, limited to the mailboxes it needs

**Who:** an Entra admin and an Exchange admin.

1. Make an app registration named "AI Workflow Builder mail (test)". It needs no redirect address.
2. Make a client secret. Note the date it ends.
3. The Exchange admin gives the app the role `Application Mail.Read`, limited to the chosen mailboxes, with RBAC for Applications. Add `Application Mail.Send` if a workflow will send.
4. Don't grant `Mail.Read` in Entra as well. That one reaches every mailbox in the company.
5. Copy the application (client) ID, the directory (tenant) ID and the secret's value.

**Put in Settings, Systems, Outlook:** "With an Entra app", then the application ID, the directory ID, the secret's value and the date it ends.

## 8. Salesforce

**Who:** a Salesforce admin.

1. Make an integration user with access to only the objects the workflows need.
2. Make the certificate. In a terminal, in an empty folder outside any repository, run:

   ```sh
   openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 365 -subj "/CN=AI Workflow Builder (test)" -keyout salesforce.key -out salesforce.crt
   ```

   It makes two files. `salesforce.crt` is the certificate, for Salesforce. `salesforce.key` is the private key, for our form only. The certificate ends after a year, so write that date in the team's calendar. If the company has its own certificate team, ask them instead.
3. Make an External Client App named "AI Workflow Builder (test)". Salesforce blocks the older connected apps by default.
4. Turn on OAuth. Salesforce asks for a callback address, which this way never uses. Give the test environment's `<app address>/connect/salesforce`, because it must be https. Pick the scope `api`. Enable the JWT bearer flow, and upload `salesforce.crt`.
5. Set the app's policy to "Admin approved users are pre-authorized", and add the integration user through a permission set.
6. Copy the client ID, the integration user's name and the company's My Domain address.

**Put in Settings, Systems, Salesforce:** the My Domain address, then "With a signed key", the client ID, the integration user's name, the private key from `salesforce.key`, and the date the certificate ends. Then delete both files.

## 9. Jira your company hosts

**Who:** whoever has the service user in that Jira. It needs Jira 8.14 or later. ADR 0079 says why.

1. Ask the Jira admin for a user made for the platform. Let it see only the projects the team's workflows need, and change only what they change.
2. Sign in as that user. Open the profile, then Personal Access Tokens, and make one named "AI Workflow Builder".
3. Pick an end date. The form asks for it, and the platform warns an Admin before that day.
4. Copy the token.

**Put in Settings, Systems, Jira:** the address, the token and the day it ends.

**Use another user for approved changes.** That one's token goes in the platform's settings, as `JIRA_API_TOKEN`. The form refuses it.

**Ask NCS:** which version of Jira it is, whether tokens are allowed, and who can make the user.

## For NCS's network team

platform-api and n8n call out to these addresses over https. No provider calls in to us.

| System | platform-api calls | n8n calls |
|---|---|---|
| Confluence at atlassian.net | `auth.atlassian.com`, `api.atlassian.com` | `api.atlassian.com` |
| Microsoft | `login.microsoftonline.com`, `graph.microsoft.com` | `graph.microsoft.com` |
| Google Sheets | `oauth2.googleapis.com`, `sheets.googleapis.com` | `oauth2.googleapis.com`, `sheets.googleapis.com` |
| Salesforce | The company's My Domain address | The same |
| Jira your company hosts | Its own address | The same |

To sign in as a person, the Admin's browser must also reach the provider's sign-in page: `auth.atlassian.com`, `login.microsoftonline.com` or `accounts.google.com`.

Ask also for the company's certificate file, if a proxy opens https traffic.

## At handover

CODESparks registers its own service accounts and apps the same way, under an account its team owns. An Admin puts them in Settings, Systems, and signs in again. A new account pauses the live workflows that use that system, so each is deployed again once. Then the project team deletes its own apps and secrets.

## Not checked yet

We wrote the menu names from the providers' documents and have not walked through them with a real account. If a name differs, the provider's page is right. Fix this file. Only Confluence's, Jira's and Microsoft Teams' forms are drawn so far, so the words quoted from our forms for the other systems may change when each one is built.

Check first whether Atlassian takes `http://localhost:8080` as a redirect address. Salesforce matters less, because its first choice never uses one. Its own words ask for https or an app's own scheme.
