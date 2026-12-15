---
status: accepted, amended by ADR 0070
---

# An Admin role owns Settings, and Act as switches people on test environments

> Amended by ADR 0070 (15 Dec 2026): the approval switch in section 4 becomes the approval control. Who may change it, and the second Admin's confirm, stay.

Two problems led to this. To test as another role, a tester signs out of Entra and signs in again as someone else, every time, and that slows testing in every lane. And Operators both build workflows and change Settings: keys, people, roles and the AI model. The team wants one role to own Settings, so that building and setup are separate duties.

This changes who may flip the approval switch and who confirms a new Approver. Both are parts of the approval gate, so `AGENTS.md` requires an ADR. It takes the option ADR 0030 rejected, an Admin role. It narrows ADR 0029 and ADR 0061, section 2, and makes an exception to ADR 0009 on test environments only.

## Decision

### 1. Sign-in stays with Entra ID

Entra ID signs people in, and the People list gives them their roles, as ADR 0029 says. The team looked again at our own passwords and rejected them for ADR 0029's reasons: no single sign-on, no multi-factor sign-in, and no automatic end when someone leaves NCS. Act as (section 5) removes the need to sign out and in again.

### 2. Three roles: Operator, Approver and Admin

- **Operator.** Describes tasks, deploys workflows to live and starts runs. An Operator no longer changes Settings.
- **Approver.** Decides deploy approvals and the requests of an Ask an Approver step. An Approver no longer flips the approval switch or confirms setup changes.
- **Admin.** Owns all of Settings: People and roles, Systems and their keys, connections, the AI model, Teams posts, team defaults and the approval switch. Only an Admin changes them, and the API refuses anyone else. Everyone signed in still sees Settings, read-only.
- **Any mix.** A person may hold any mix of the three roles. A mix never skips a rule: nobody approves their own work, and nobody confirms a change they asked for.
- **No Viewer role.** Everyone on the People list can already read.
- **One rule in code.** `may_change_settings(roles)` in `platform_api/shared.py` decides who may change Settings. PR #512 adds it, and it must merge first. The rule then moves from Operator to Admin in one place.

### 3. Changing roles

- An Admin adds a person by their NCS email and picks their roles in the same step. There is no default role.
- Making someone an Operator, or ending it, happens at once, with Undo, as ADR 0029 says for Operators today.
- Making someone an Admin or an Approver waits until a second Admin confirms: any Admin other than the asker. When someone else asked, the person it is about may confirm, because two people still agree. So with only two Admins, either can give the other a role. ADR 0030's confirmation record carries it. Until then, the person doesn't hold the role. The asker must still be an Admin when the second Admin confirms.
- A change to your own roles, Operator included, always waits for a second Admin. This replaces ADR 0029's "Nobody can remove their own Operator role".
- Ending someone else's role happens at once and is logged, under ADR 0029's other rules, such as at least one Operator.
- At least two people are Admins, and at least two are Approvers. A change that would leave fewer is refused, under the same lock ADR 0029 uses.
- A second Admin, not an Approver, confirms a new AI model address. Every confirmation of a Settings change goes to the Admins.
- Every change goes into the settings history with who asked and who confirmed.

### 4. Who may change the approval switch

- An Admin changes it. Turning approval on happens at once, because it only adds a check.
- Turning it off waits until a second Admin confirms, who is never the asker. The banner and the settings history name both.
- A request to turn it off ends after 24 hours, when its asker stops being an Admin, or when anyone turns approval on.
- The banner while it is off, the log, and the rule that a waiting deploy request keeps waiting stay as ADR 0061, section 2, says.

ADR 0070, still to be written, is to replace the switch with one control of three choices: Always ask, Ask by risk and Off. The same rule carries over: moving to Always ask happens at once, and moving to Ask by risk or Off waits for a second Admin.

### 5. Act as, on test environments only

- **What it does.** An Admin picks a person on the People list from the person menu, the round initial at the foot of the rail. From then on, every screen and every API request works as that person, until the Admin presses Back to me. Nobody signs out. A banner on every screen says who they are acting as.
- **Where.** Localhost and the Azure test environment. It stays off unless the deploy sets `ACT_AS=on`. platform-api then refuses to start unless the host of its own address, `PUBLIC_BASE_URL`, is on a short list in code: localhost and the Azure test environment's host. An environment name isn't enough, because a new deploy from the same Terraform folder is also named dev. Each Container Apps environment gets its own host, so a new environment, production included, never gets Act as unless someone adds its host to the list in code.
- **How the chosen person travels.** The Portal sends the chosen person in one request header with every request. On every request, and every minute on an open event stream, platform-api checks three things: Act as is on, the real person holds the Admin role now, and the chosen person is still on the People list. If any check fails, it answers 403, and it never falls back to the real person. `GET /api/v1/me` returns both people.
- **What the rules see.** The chosen person. One tester can draft as Carol and approve as Bob, which is the main flow to test, and can confirm a change as another Admin. This bends ADR 0009 and the rule that nobody approves their own work, because one real person plays both sides. That is the purpose of a test environment.
- **What records keep.** The activity log and the settings history name both people: their "who" fields hold the chosen person, and a new field holds the real person, shown as "Alice, acting as Carol". platform-api also logs one line for each change made while acting, with both people, the method and the route. Every other record keeps only the chosen person. (Amended 15 Dec 2026: the first version also put the real person on about 20 more records, counted the real person as a party, and closed waiting requests when Act as was turned off. The team dropped those, because Act as only runs on test environments, where one tester playing every part is the point.)
- **Teams.** A Teams card's one button opens the Portal, so Act as applies to a decision made from a card. Cards and posts name the chosen person. If a future card lets someone decide inside Teams, that decision is always the real person's.
- **n8n.** n8n views in the Portal follow the chosen person. n8n's own editor has its own sign-in, which stays the real person's.
- **Local dev users.** The tests keep the `X-Dev-User` header. On localhost, the Portal's Act as works as it does on Azure, so both behave the same.

### 6. The first Admins and the switch-over

- **`FIRST_ADMINS`.** A deploy setting names two different people by email. platform-api applies it while nobody holds the Admin role. It does so in one transaction that holds the People lock, so two replicas seed once, and it records the change in the settings history as set by the deploy. A named person who isn't on the People list is added. After that, platform-api ignores the setting, so a later deploy can't hand out the Admin role.
- **No Admin, no start.** platform-api refuses to start while nobody holds the Admin role and `FIRST_ADMINS` is unset.
- **The switch-over on existing platforms.** On the local and Azure test platforms, everyone keeps the roles they have, Operators lose Settings, and the two named people become Admins. In the same transaction, platform-api closes every waiting confirmation, such as a new Approver or a new AI model address, and records it as closed by the deploy, because the people who could ask or confirm it have changed.
- **Approval already off.** If approval is off at the switch-over, one Approver turned it off under the old rules, so the switch-over turns it back on and records it as done by the deploy. Turning it off again takes two Admins. (Added 15 Dec 2026.)
- `FIRST_OPERATOR` and `FIRST_APPROVERS` stay as ADR 0030 says.

## Considered options

- **Our own passwords.** Rejected again, as in ADR 0029 (section 1).
- **No Admin role, so Operators keep Settings (ADR 0030).** ADR 0030 rejected an Admin role because the sponsor didn't ask for it, and because one Admin becomes the person everyone waits for. The team now wants setup kept apart from building. With at least two Admins, and with the Admin role open to anyone alongside other roles, nobody waits on one person.
- **Approvers keep the approval switch.** ADR 0061 would stay as it is. But Settings would have two owners, and the switch is a setting. A second Admin's confirm still puts a second person on every move that lowers the check.
- **A read-only Viewer role.** Everyone on the People list can already read.
- **Act as wherever the environment's name is a test name.** The name is a value the deploy sets for itself, and the only Terraform environment defaults to dev. A sponsor trial built from that folder would get Act as.
- **Act as on any environment, for people with a Tester flag.** One mistake in production could let someone act as an Approver there.
- **Act as with fixed test people, or by picking roles.** Picking a real person on the People list shows exactly what that person sees, with their own records.

## Consequences

- **Once accepted, these change:**
  - ADR 0029: an Admin, not an Operator, adds people and changes roles, and removes the roles of someone who leaves. The role routes are Admin-only. A second Admin, not an Approver, confirms a new Approver. At least two people are Admins.
  - ADR 0030: Admins, not Operators, look after in-app setup, and `FIRST_ADMINS` joins the first-people settings.
  - ADR 0022 and ADR 0030: a second Admin confirms a new AI model address.
  - ADR 0061, section 2: an Admin changes the switch, and turning it off waits for a second Admin. Section 4: an Admin, not an Operator, adds a system's key on Settings, Systems.
  - ADR 0063: an Admin, not an Operator, connects Teams on Settings.
  - ADR 0009: the dev sign-in still never reaches a shared deployment. Act as is a separate, deliberate exception, bound to the Azure test environment's host. With it on, a decision is recorded under the chosen person, and the activity log and the settings history name the real person beside it.
  - `AGENTS.md`, Product safety rules: "Only an Approver turns the switch off" becomes "An Admin turns it off, and a second Admin confirms". "An Approver never approves their own work" adds "except as section 5 of ADR 0069 allows on a test environment". "Log every action with who did it" adds "and, with Act as on, who was really acting".
  - `GLOSSARY.md`: new Admin and Act as entries. Operator loses "looks after Settings". Approver loses the switch and confirmations. Confirmation's "Any Approver may confirm" becomes "any other Admin". People list's "ask an Operator" becomes "ask an Admin".
- **Words in the app.** "Ask an Operator to add you" becomes "Ask an Admin to add you". A refused Settings change says "Only an Admin can change Settings."
- **Tests.** `tests/test_operators_only.py` gains an Admin category for Settings routes. The dev seed gains at least two Admins, chosen so the tests still have an Operator who isn't an Admin.
- **Building order.** Act as needs the Admin role, and every lane tests with Act as, so:
  1. The Admin role, `FIRST_ADMINS`, the start-up check and Admins in the dev seed. Settings stays with Operators.
  2. Act as, in the person menu (name and roles, Act as, My notifications, Help and tour, Sign out), as drawn in the chat-first sketch (PR #522).
  3. The second-Admin confirm, then `may_change_settings`, the Portal's `canChangeSettings` and the approval switch move to Admin.
- **The deploy that brings step 1 must set `FIRST_ADMINS`,** or platform-api won't start. The setting joins `FIRST_OPERATOR` and `FIRST_APPROVERS` in `deploy/.env.example`, `deploy/make-env.sh`, `deploy/compose.yaml`, `deploy/compose.oidc.yaml`, the Terraform variables and `infra/README.md`.
- **Team-level access** waits until all of this is built.
- **If fewer than two Admins can sign in,** nobody can make a new Admin or turn approval off. A person with database rights restores one by following the runbook, as ADR 0030 says for Approvers, and the change is recorded in the settings history.
