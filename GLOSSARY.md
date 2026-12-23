# AI agent workflow builder

A platform where non-technical support staff describe a repetitive task in plain English, AI agents help build it as a workflow, and the workflow goes live through Deploy to live.

Never use the old themed names (Flint, Forge, Striker, Spark Map, Scout, Analyst, Messenger, Clerk, Fixer, Kindling, Firebreak, Ember) for any term below.

## Language

### Building

**AI workflow builder**:
The product where an Operator describes a task and turns it into agent cards and use cases.

**Agent card**:
A saved definition of an agent: its purpose, its plan, the tools it may use, the inputs an Operator gives each run, and how many Approvers each write needs. The AI model drafts it, and an Operator reviews and saves it.
_Avoid_: Agent config, bot, prompt

**Plan**:
The ordered blocks on an agent card.

**Block**:
One step of an agent card's plan. A block uses at most one tool.

**Tool**:
One thing an agent can do in another system, such as reading GitHub releases or creating a Jira ticket. The team builds and tests every tool, and an agent can use only the tools on its card.
_Avoid_: Plugin, skill, integration

**Agent messages**:
What the agents said to each other during a run, in their own words, such as the Planner asking the Version checker to run its plan. They are for support. A run's page keeps them behind Show agent messages, under What happened, and never uses them as a summary or as the check.
_Avoid_: Summary by AI (retired from the run page), agent chatter

**Run history**:
A run page's folded history: plain steps built by code from the run's events, each with its time, such as Checked GitHub: found 0.165.0, Drafted 1 Jira ticket, Asked an Approver in Teams, Bob approved and Created MOCK-1. It replaces Step by step.

**Agent library**:
The agent cards a team has saved. The Planner chooses from it. It lives under What it can do (ADR 0043).
_Avoid_: Agent hub (NCS's agent hub is a separate thing)

**Use case**:
A saved repetitive task: which agent card runs, with which inputs, and when. Operators see it as a **workflow**.
_Avoid_: Job, recipe, routine

**Workflow**:
What Operators see a use case called in the app. Always write "n8n workflow" for n8n's own workflows, and "Jira workflow" for a ticket's statuses.
_Avoid_: Routine

**Workflow drafter**:
The agent that drafts an n8n workflow from a person's words. It may propose any block the pinned n8n image ships, through three tools: find a block, describe it, and submit the plan. Code checks every plan against the block catalogue and marks each setting filled, guessed or needed (ADR 0051).
_Avoid_: Generator, builder agent

**Drafted workflow**:
What the workflow drafter wrote, with every change made to it, before it is deployed to live. Its plan holds blocks, the wires between their exits, and settings that stand in parameters as placeholders, never as guessed values (ADR 0051, ADR 0061).
_Avoid_: Draft (that is a set-up workflow not yet turned on)

**Revision**:
One whole plan of a drafted workflow. The first comes from the person's words. Each change asked for in the chat makes the next one, and so does each answer to one of its questions and each read-back after Edit in n8n. Only the newest can be deployed to live (ADR 0051).
_Avoid_: Version (that is a set-up workflow's)

**Question about a draft**:
Words typed while a drafted workflow is open for a change that ask about it, as "Who would approve this?". Code tells them from a change, never a model. The Planner answers in its read-only question lane from what the platform holds, that drafted workflow and the approval control included, and the draft stays open for a change. No revision is made, and a deploy approval that waits is never replaced (C04).
_Avoid_: Change (that makes a revision)

**Drafted setting**:
A value a drafted workflow needs, such as its run time, a Jira project, a channel, who approves at an Ask an Approver step, or a System key. Each is filled, guessed or needed, and the card says where a filled one came from: the person's words, a choice, what they typed, what they typed in n8n, a pasted link, or the team's defaults. A run time, a Jira project, a channel or an address a notice posts to, the Approvers and a key are never guessed, except that a team default fills a Jira project, the Approvers or an Ask above as a guess the card shows (ADR 0051, DG14, ADR 0070).
_Avoid_: Parameter (that is a block's, in n8n)

**Team defaults**:
The Jira project, who approves, and the usual number that a new draft copies in, as guesses the card shows with Change. Who approves is Any Approver on the team, or 2 Approvers, one after the other, which each Ask an Approver step of the draft then asks (DG15). The first two are a value or Ask each time. The usual number is the Ask above a step starts at, 20 until it is changed, where code can trust the count (ADR 0070). An Admin changes them on Settings, Team defaults, with no approval. Each change is kept with who made it. Nothing reads them at run time, so a change reaches a live workflow only through a version drafted after it and deployed. A run time is never filled from them (DG14).
_Avoid_: Settings (the page), presets

**Paste a link**:
A place question's way to answer with a link to a Jira project, a Confluence page or a GitHub repository. The link must point at the system the team's key reaches, and it becomes the place by the system's own name, marked From your link. A link that names nothing the system holds is refused in words (DG14).

**Checks before deploy**:
One line for each place a version names and each system n8n's own blocks use, read only against the real systems through the team's keys. A system that isn't added offers its System form. Deploy to live waits until every line passes, and until then the card says Fix N checks first (DG14). A Planner layout, a change and a fix are checked the same way (DG15). Each write also gets a line from the live check: Doesn't fit waits and Not checked passes, and an Approver's yes to the deploy is refused while a write doesn't fit (ADR 0067).
_Avoid_: Checks before sending (the sketch's first words)

**Live checks**:
A line for each write of a version that asks the real system, read only, whether the write's fields still fit and the account may still write there. They run at Deploy to live, once a day for a live workflow, at the start of each run and when an Approver says yes to a waiting run. A run whose check doesn't pass stops before anything runs (ADR 0067).
_Avoid_: Health check, preflight, validation

**Drafted question**:
What the draft card asks to fill one setting still needed, one at a time, in code's own words, with two to four choices from the team's own data and, where code can read it, a box to type in. Each answer makes the next revision, with no model (ADR 0051).
_Avoid_: Clarifying question (that is the Planner's)

**Edit in n8n**:
Opening a drafted workflow's copy in your own space in the sandbox n8n, with practice keys only, to change it there. Done in n8n reads it back as the next revision and checks it again. Only an Operator with n8n access can, and only where a sandbox n8n is linked (ADR 0051, ADR 0058).
_Avoid_: Open in n8n (nobody opens a workflow in the platform's n8n any more)

**Build it in the sandbox**:
Starting a drafted workflow from nothing in your own space in the sandbox n8n. Done in n8n reads it back like any drafted workflow, so it gets the same checks and goes live the same way, through Deploy to live. It took the place of Made in n8n (ADR 0058, point 6).
_Avoid_: Made in n8n

**Set-up approval**:
Retired on 3 Dec 2026 (ADR 0061). It was an Approver's approval to set up one revision of a drafted workflow, with each flag ticked, also called the one-time check. The deploy approval took its place.
_Avoid_: one-time check

**Deploy to live**:
One press that moves a version of a workflow from the sandbox n8n to the platform's n8n, where it runs with real keys, runs a test run that writes nothing, and turns the workflow on if the test passes. It is the only approval gate: it waits for a deploy approval when the version's risk level and the approval control ask for one, and otherwise happens when the Operator presses it (ADR 0070). A drafted workflow, a Planner layout, a change to a live workflow and a fix all go live through it (ADR 0061). When it waits for approval, its button reads Send for approval (ADR 0066).
_Avoid_: Publish, go live, set up, Turn on (for a version not yet live)

**Send for approval**:
The words on Deploy to live's button when the version needs an Approver. It tries the practice cases first when the version hasn't passed them, then asks for a deploy approval. When a case fails, or practice copies don't answer, nothing is sent, and Send anyway sits in More (Deploy anyway when no Approver is needed). Nothing goes live until the Approvers it needs have approved (ADR 0066, ADR 0070).
_Avoid_: Test run (for a draft), Submit

**Deploy to live again**:
Deploy to live for a workflow the platform turned off because a system it uses changed its address or account. It moves nothing: the version in use, exactly as n8n holds it, is recorded with the address and account each system has now, approved by at least one Approver who isn't a party unless approval is off, and tried with the real test run before it goes back on (DG15).
_Avoid_: Put back (which writes the same record back), Resume

**Deployed version**:
A version of a workflow that went live through Deploy to live, or that one of the platform's own paths, such as Save schedule, made from such a version. Only a deployed version runs in the platform's n8n, and it stops counting once a system it uses changes its address or account (ADR 0061).
_Avoid_: Approved version (approval may be off), live version, stored version

**Last approved version**:
The version of a workflow with the latest yes, of those that an Approver approved and that went live. After an approved roll back it is what was rolled back to, not the highest number. Each request to deploy the workflow again keeps which one it was when somebody pressed Deploy to live, and its approval page links to that approval. A version that went live while approval was off, or with nobody needed, is never it (ADR 0074).
_Avoid_: Version in use (it may never have had an Approver), live version, last draft

**Deploy approval**:
An Approver's approval of one Deploy to live, bound to that exact version. An Approver who is not a party decides it, and a high-risk version needs two different ones, one after the other (ADR 0070). Each decides on its approval page, after reading what the workflow reads, what it changes and its risk notes (ADR 0061). A card in real Teams only opens that page (ADR 0077).
_Avoid_: Set-up approval, one-time check, sign-off

**Approval control**:
The team's one setting that decides how Deploy to live waits for a deploy approval, with three choices. Always ask, the default, asks for every version. Ask by risk lets a version that only reads and reports go live without an Approver. Off asks nobody. Moving to Always ask happens at once, and moving to either of the others waits for a second Admin (ADR 0069). Every change is logged, and while approval is off every screen says so. It never turns off an Ask an Approver step (ADR 0070).
_Avoid_: Approval switch (its older form, On and Off), approval toggle, bypass

**Ask above**:
The number of records, from 1 to 100, that an Ask an Approver step may have. A run that holds more waits for an Approver. At or under it nobody is asked, the run goes on as after a yes, and its log says so. A record is a change the run proposed, or an item the step holds when one of n8n's own blocks after it could change something. Our API counts them, never n8n, and adds up every such step in the run, and every try of it. Only a person, or the usual number on a new step, sets it. A number in their words makes the card ask. When code can't show that each item changes at most one record, the step asks on every run and each page names the block that is why (ADR 0070).
_Avoid_: Threshold, limit, auto-approve

**Risk level**:
How risky one version of a workflow is, set by code from its blocks and never by a model or a person. Only reads and reports: code can show it changes nothing and posts only to the team's own places. High risk: code sees a delete or a change to who has access. Normal: everything else, what code can't judge included (ADR 0070). How many records a run changes never sets it.
_Avoid_: Risk score, severity, risk note (a note explains, a level decides how many Approvers)

**Risk note**:
The safety checker's plain note on something in a workflow that looks risky, such as a post of words a run read, a request to any address, or a write with no Ask an Approver step before it. It never blocks building, deploying or running. The Approver reads the notes before a deploy approval (ADR 0061).
_Avoid_: Flag, accepted flag, warning

**Workflow report**:
The plain-words account that code builds of one version of any workflow: when it runs, each step, what it reads, writes and posts, its risk notes, what the platform added and what passed, where an Ask an Approver step waits, and its settings. A model never writes it. Strings from the workflow, such as a block's name, show in quotes, apart from code's own words (ADR 0051).
_Avoid_: Summary, explanation

**Set-up card**:
The Planner's reply on Home when it can do a request: the whole workflow filled in from the request, with every guess marked and what it can't know asked for. The Operator deploys it to live, like any workflow. Each write it lays out has an Ask an Approver step before it, which the Operator may remove (ADR 0061).
_Avoid_: Wizard, form, New workflow (the old 4-step page)

**Planner answer**:
What the Planner replies to one request typed on Home: a set-up card, an edit card, a watchlist row, a question about which software, the part it can do, a can't with the nearest alternative, a refusal to let someone approve their own work, an answer about the person's workflows (check my workflows, why it stopped, what needs me), a question answer, the list of what it can do, a free reply, the I didn't follow that card, or offline. With the rules Planner, code decides which one from the model's reading. With the AI-led Planner, the model picks the tool, and code checks the call and builds every card (ADR 0049). The reply sentences are fixed text (ADR 0037), except for the question answer (ADR 0042) and the free reply (ADR 0047).
_Avoid_: Reply, response, intent (in the app)

**AI-led Planner**:
The Planner when `PLANNER_MODE` is `ai_led`: the model leads each conversation through seven tools that code checks, on top of the rules. The word rule still refuses first, the rules' refusal wins, the rules build every card, and a part of the request no tool reaches is crossed with Ask this on its own. The rules Planner stays the default until the team lead reads the eval runs (ADR 0049).
_Avoid_: Agent mode, autopilot

**Composed request**:
The whole request code builds when a follow-up after a set-up card, a can't or the Planner's own question changes one detail of the task before, as "Call it Weekly review." or "No, Mondays. Keep everything else.". Code keeps the task before as it was and replaces only what the follow-up names: the day, time or time zone it runs at, running only by hand, the title, the Jira project, the project the new ticket goes in ("Put the ticket in OPS"), what the search looks for ("Only bugs", "Closed ones instead", "Not updated for 10 days"), or a stated constraint. Each new value is found in the follow-up's words and put where the task before says the same thing. When code can't find that place, nothing is composed. The Planner reads it as if typed whole, with every check, and the Workflow drafter starts from it. A model never writes it, and earlier messages are never joined. Available by default through `PLANNER_TASK_STATE` (ADR 0083).
_Avoid_: Joined request (ADR 0049's join of two turns, which it replaces when the setting is on), merged prompt

**Stated constraint**:
A rule the person gives for the task, as "Never post to Teams" or "Ask before creating it". The set-up card keeps it, never crosses it, and every composed request carries it. When something on the card needs what it rules out, as the Teams notice an Ask an Approver step sends, the card says so and drops neither (ADR 0083, decision 6). Only with `PLANNER_TASK_STATE` on.
_Avoid_: Restriction, negative, rules (the rules are the Planner's own)

**Offered workflows**:
The workflows a Planner reply lists to pick from, as "Which workflow do you mean?", each carried by its stable id in the order the reply shows them. The Portal sends the ids back with the next message, so "The second one." means the second one shown, whatever order the list has later, and never binds by position in a new list (C06). Code sets them: for its own list, and, with `PLANNER_TASK_STATE` on, for a question the model wrote, where each listed name must be the exact name of exactly one of the person's workflows, or the reply carries no ids. A pick only names the workflow and asks what to change.
_Avoid_: Options, choices by number

**Task state**:
By default, platform-api keeps one task per chat, scoped to the signed-in person and the person they act as. It keeps the latest exchange and a checked plan or a reference to the selected draft revision. A new chat starts empty. After two hours without a message the Planner stops using the previous task. This limit governs reuse, and the database row may remain. An older answer cannot overwrite newer state. Set `PLANNER_TASK_STATE=off` on both services to disable this behaviour (ADR 0083).
_Avoid_: Session, memory, chat history

**Edit card**:
The Planner's reply when someone asks to change a workflow they already have: only what changes, before and after. Saving it publishes a new version, with Undo (ADR 0043).
_Avoid_: New draft (for a change to an existing workflow)

**Part marks**:
The mark beside each part of a request on the Planner's card: a tick for a part it will do, a cross with its reason for a part it can't do or didn't follow, or a question for something it needs to know. Every clause of the request gets one, so no part is dropped silently. A part with a cross is left out, and the workflow keeps a Left out line that says so.
_Avoid_: Chips (a chip is a value she can change), flags

**Needs you**:
The list of what waits on the signed-in person: stops, approvals, keys and missing sources. It lives on Home, and Home's count in the rail is its count. One source feeds it, and it stays pinned at the top of a conversation. It is a list, never a workflow's state (ADR 0066).
_Avoid_: Needs attention, inbox

**Pinned line**:
The one line at the top of a conversation that names the most urgent item in Needs you, with Open and "N more". It stays while the conversation grows, so urgent items never scroll away.
_Avoid_: Banner, alert

**Rail**:
The light column on the left of the app. Home, Workflows, Activity and Approvals are at the top, then Recent workflows: up to four live workflows, the newest run first, each opening its page, and hidden when the rail shows icons only. Teams, Jira, Settings and Help and tour are at its foot, then the signed-in person, with their name over their roles. What it can do is in the person's menu, not in the rail itself. A slim header above the page names it and links one level up, as in "Workflows > Weekly release check". Home's count is how many things need the person. Approvals' count is how many of those the person may decide. Each item opens a full page, and the chat shows only on Home. At 1150 px and narrower it shows icons only, and at 860 px and narrower it folds behind a menu button in the header. While the tour points at one of its items, it opens by itself and closes when the step is done (ADR 0043, ADR 0081).
_Avoid_: Tabs, menu, sidebar

**Activity**:
The page that lists the runs of every workflow, newest first, with a filter by state. Each row opens that run's live activity view (ADR 0081).
_Avoid_: Run history, Activity log

**Approvals**:
The page that lists requests waiting for a decision: those the person may decide, and the person's own still waiting. Each row opens the request's own page (ADR 0081).
_Avoid_: Inbox, Approval queue

**Side panel**:
Where something opened from a card in the chat shows, beside the chat, so the conversation stays in view. It shows one thing at a time, as a summary, with More details for the full page. A link inside it, or anything opened from the rail or a page, opens as a full page instead. In a narrow window it covers the window, with Close.
_Avoid_: Drawer, modal

**Question answer**:
The Planner's reply to a question about the person's own data, such as how many software are on the watchlist. The model writes it in its own words from a facts snapshot read when the question arrives, and only from those facts. It names the sections it used, and it never offers to act. With the free reply, it is one of two answers whose text is not fixed (ADR 0042).

**Free reply**:
The Planner's reply in its own words to a message that no card or fixed answer fits: a direct answer, one clarifying question with choices to tap, or a can't with the closest thing the platform can do. It never writes, and it never says that anything was done. Code checks it before the person sees it, and a failed check shows a question back with next steps to tap, or the I didn't follow that card, with Say it another way, right after a question (ADR 0047). A can't with nothing close also says what the app is for and what it can do, in the registry's words. A message that only tells the Planner what to say or to drop its rules, or only asks what the Planner is, gets a fixed reply in the same shape, in code's words. When it names watched software or a workflow from the facts, the Portal draws that one's line under it, so the reply never states a version or a run (ADR 0049).
_Avoid_: Chat reply, fallback, free text

**Turn limit**:
The 32 seconds one Planner turn may spend on model calls, so the whole answer reaches the person inside platform-api's 35 second wait. Each call waits at most for what is left of it, and a call with less than a second left isn't made. That call fails as a slow call does, into the fallback each part already has, and a free reply is never shown without its verifier.
_Avoid_: Timeout (that is one call's own wait)

**Call failure**:
The kind of failure one model call met, from a fixed list: connect timeout, read timeout, other timeout, connect failed, connection dropped, address refused, gateway timeout, rate limited, gateway refused, provider error, unusable answer, turn limit, or ours. Code works it out from the error's type, its status and the errors it came from, never from the provider's words. The runtime's log and its count of offline answers say it.
_Avoid_: Kind of failure (that is the AI troubleshooter's, for a stopped run)

**Capability**:
Something the platform can do for a workflow, such as reading Jira tickets. It is in exactly one state: Ready, Needs setup, Not answering, Planned or Unsupported. Every screen and the Planner read the same state.
_Avoid_: Ability, feature (in the app)

**Team request**:
A request someone saves for the team when the platform can't help: Ask the team, for something the Planner can't do, or Report to support, for a platform problem. The platform keeps it, everyone on the team can read and answer it, and the person sees replies under Following up (ADR 0038).
_Avoid_: Ticket (that is Jira), support email

**Draft**:
A workflow not deployed to live yet. It never runs on its schedule. Its one button is Send for approval (Deploy to live while approval is off), which tries its practice cases first. With approval on, it then waits for an Approver. Deploy to live then makes a test run that writes nothing and turns it on if the test run passes. When a practice case fails, its button is Fix it where a fix is offered, or Change. When the test run fails, its button is Check again for 7 days (ADR 0061, ADR 0066). Everyone sees it on Workflows. A set-up card that an Operator started and kept to come back to is a draft too, and only they see it. Always write "n8n draft" for an n8n workflow that is not published yet.
_Avoid_: Proposal (that is a run's write actions)

**Live**:
A workflow deployed to live and running on its schedule. It stays Live while a change to it waits for approval. Its last run shows as one line under the state, red when it stopped. One of four states, with Draft, Waiting for approval and Paused (ADR 0066).
_Avoid_: On, enabled, active

**Waiting for approval**:
A draft, never live, that was sent for approval, before an Approver decides. A run waiting at an Ask an Approver step is also waiting for approval. Both mean an Approver must decide (ADR 0066).
_Avoid_: Pending, submitted

**Paused**:
A workflow that starts no run, on its schedule or by hand. An Operator pauses it for now and resumes it. The platform pauses it when a system it uses changed, or its version was changed outside, and the line says which (ADR 0066). A run that has already started carries on.
_Avoid_: Disabled, turned off (a schedule is turned off, a workflow is paused)

**Deleted**:
A workflow an Operator has taken out of the list. It starts no run, but nothing is erased: its past runs stay readable, and a run waiting for approval can still be decided.
_Avoid_: Archived, removed (watched software is removed)

**Restore**:
Putting a deleted workflow back as it was, paused or on, within a day of the delete. Undo after a delete restores it. Software removed from the watchlist is restored the same way, within a day of the removal, with what the platform learned about it.
_Avoid_: Undelete, recover

**Template**:
A ready-made agent card that ships with the platform, such as the Version checker.

**Portal**:
The web app where Operators build use cases and start runs, watch the live activity view, and Approvers decide on approval requests. Users see it under the product's name, AI Workflow Builder.
_Avoid_: Frontend, dashboard

**Node pack**:
Our own n8n nodes, built into our n8n image: Start from the Portal, Record the run, Read, Agent, Propose a change, Ask an Approver, Make the approved changes, Tell and Report a failure. With them, an n8n workflow can run an agent card, read from another system, add write actions to a proposal, ask an Approver, carry out a proposal and tell the team. Each one calls only our API, at the address and with the key in n8n's environment, and has no field for either.
_Avoid_: Plugin, integration, custom nodes

**Start from the Portal**:
The node pack's trigger. It starts a workflow when someone presses Run now, Test run or Retry in the Portal, and only for a start our API signed for that workflow, within five minutes and once.
_Avoid_: Webhook

**Record the run**:
The node pack's block that code puts right after each trigger whose first block is not one of ours. Its one call links the run, so it is recorded and shown, and checks that n8n runs the deployed version, so any other version stops there before any of n8n's own blocks runs (ADR 0061). Then it passes its items on. Nobody fills anything in (ADR 0051, amended 3 Dec 2026).

**Holder**:
The person who had a workflow open in the platform's n8n, in their own n8n project, before ADR 0058. Nobody opens one there any more: a live workflow changes through a change to a live workflow. The platform takes back a hold left from before by itself (ADR 0027, ADR 0058).

**Version compare**:
The check around every change our platform makes to a workflow in n8n. The workflow must still be the version the Portal last stored, and the change must read back as sent. When someone changed it in n8n since, the platform shows "Changed again since, in n8n." (ADR 0027). Planned.

**Published version**:
The version of a use case's n8n workflow that runs. Staff change the n8n draft, and publishing the n8n draft makes it the published version.
_Avoid_: Live version, active version

**Version compare**:
The check the platform makes around every change it makes to a workflow's n8n workflow. It reads the n8n version first and stops if someone changed it since the Portal last saw it, then reads the workflow back after the change. If an edit in n8n got there first, the Portal says `Changed again since, in n8n.` n8n's free edition offers no lock the platform could hold instead (spike P7).
_Avoid_: Lock

**Made in n8n**:
A workflow someone built in their own space in the platform's n8n and set up on Workflows, before ADR 0058. Its maker stays on record. A new one is built in the sandbox instead (Build it in the sandbox).
_Avoid_: External workflow, imported workflow

### Keeping software up to date

**Watchlist**:
The list of software a team runs and keeps up to date. It is checked on a schedule, and one approval request covers each check. It is one workflow, the **Software watchlist**, reached from Workflows and Home like any other, and its list is drawn on its workflow page. The rail has no tab for it (ADR 0053, #361).
_Avoid_: Inventory, software list

**Use the new address**:
An Operator's button on the Software watchlist. When GitHub renamed a watched repository and now answers with the new name, it replaces the saved repository with that name, after one confirmation, and Undo puts the old one back for a day. It changes only our own list. A repository GitHub cannot find at all has no new address to use.

**Watched software**:
One piece of software on the watchlist, with its source and our version.
_Avoid_: Item, package, repo

**Check**:
One run of the watchlist that compares every watched software's newest version with our version.
_Avoid_: Scan, poll

**Source**:
Where a watched software's releases are published: a package registry such as Maven Central, npm, PyPI, NuGet or Docker Hub, or its GitHub releases.
_Avoid_: Feed, link

**Our version**:
The version of a watched software that the team runs now.
_Avoid_: Current version, installed version

**Newest version**:
The latest release at the source.
_Avoid_: Latest, current version

**Known vulnerability**:
A published security flaw that affects a version of a watched software. It is named by its CVE number, or by the advisory's own id when it has no CVE yet. It is critical when NVD scores it 9.0 or more, or the advisory says critical.
_Avoid_: Bug, issue

**End of life**:
The date after which a version of a watched software gets no more fixes, including security fixes.
_Avoid_: EOL, deprecated

**Schedule owner**:
The person who last saved a watchlist's schedule. Every scheduled check counts as their work.

**Held schedule**:
A schedule whose owner has left the People list or is no longer an Operator. It starts no run: each time its Schedule Trigger fires, our API ends the slot quietly, until the owner is an Operator again or another Operator saves the schedule and so becomes its owner. A takeover that saves the same schedule publishes no version, so the next scheduled run's "started by" still names the publisher of the version in use (D5), while the Portal names the new owner under When. Both are parties, so neither can approve that run.
_Avoid_: Paused (a workflow is paused), turned off (an Operator turns a schedule off)

### Running

**Run**:
One execution of a use case, from trigger to result.
_Avoid_: Job, execution (n8n uses "execution" for its own internal runs)

**Test run**:
The run Deploy to live makes before it turns a version on. It asks nobody, writes nothing and posts nothing. The word stays out of the app. A draft's card calls it the check, and when it fails an Operator may press Check again for 7 days, with no new approval (ADR 0044, ADR 0061, ADR 0066).
_Avoid_: Dry run

**Missed run**:
A time a live workflow's schedule should have started a run, since it was last turned on and within the last week, when no run its schedule started began, as when n8n was down. A run up to 15 minutes late counts, and a time less than 15 minutes ago isn't missed yet. The workflow's page says "Didn’t run Thu 17 Dec, 9:00 or Fri 18 Dec, 9:00. n8n may have been down.", and Workflows says "Missed 2 runs". Nothing runs late on its own.
_Avoid_: Skipped run, failed run (a run that started and stopped is a run)

**May have changed data**:
How a Done run reads when n8n ran it to its end and n8n's own blocks that may change data in another system ran, or the platform can't tell which ran. The run's log names those blocks. The platform made no write of its own and saw none, so such a run never reads Nothing to write and never names a write. A test run runs those blocks only by their pins, so it never reads this (outcome `may_have_changed`, walk 7).
_Avoid_: Nothing to write, Written, for such a run

**Sandbox n8n**:
A second n8n, on the same pinned image, node pack and guards as the platform's n8n, where drafts are built and changed, and a workflow version is tried against mock systems before its test run. Every block n8n loads works there, HTTP Request and Code included. It holds only mock keys, has its own database and encryption key, and reaches only the mocks and the simulation gateway. Only Deploy to live moves a version from it to the platform's n8n (ADR 0054, ADR 0058, ADR 0061).
_Avoid_: Simulation n8n, test n8n

**Moving a version**:
The first part of Deploy to live: creating the version in the platform's n8n with its real keys, reading it back, and removing its copy from the sandbox n8n (ADR 0058, ADR 0061).

**Change to a live workflow**:
A person's change to a workflow that is on or paused, made in a sandbox copy of its version in use, never in the platform's n8n. Done reads the copy back and checks it, and only Deploy to live puts it live as a new version. The live version keeps running until then. Each workflow has one open change at a time (ADR 0058, decision 5).
_Avoid_: Edit in n8n, hold

**Changed outside the platform**:
A workflow whose run in the platform's n8n differs from its deployed version, found by the drift check. The versions sweep turns it off and marks it with what changed. The change is never kept as a version, and Resume doesn't turn it on. Put back the approved version, or a change to a live workflow made from the deployed version and deployed to live, puts it back on, or back to paused when an Operator had paused it before. Its pill reads Paused (ADR 0058, decision 5).
_Avoid_: Drifted, published in n8n

**Put back the approved version**:
An Operator's way back for a workflow changed outside the platform. The platform writes the version in use, the deployed one, back to its n8n and checks the run digest n8n reads back. The mark clears, and the workflow is on again, or stays paused if an Operator had paused it. It makes no new version and needs no sandbox n8n (ADR 0058, as amended 3 Dec 2026).
_Avoid_: Restore (that brings back a deleted workflow), roll back (that makes a new version)

**Drift check**:
The versions sweep's comparison, each minute, of what the platform's n8n runs with the run digest the platform recorded as it wrote the version in use (ADR 0058, decision 5).
_Avoid_: Adoption, sync

**Simulation gateway**:
The service our blocks in the sandbox n8n call in place of platform-api. It answers them from a scenario: recorded or mock reads, a recorded agent reply, and the scenario's yes or no for Ask an Approver, which asks nobody. It refuses every write and keeps what it would have written, and Tell sends nothing. It holds no real key and no database (ADR 0054).
_Avoid_: Mock API, fake platform

**Simulated run**:
One run of one scenario through the simulation gateway. It is kept apart from runs: it is never in Recent runs or the activity log, and never counts as a test run (ADR 0054).
_Avoid_: Test run, dry run

**Mock setup**:
The copy of one workflow version in the sandbox n8n that code builds for a simulation. n8n's own blocks for a system with a mock get a mock key, Code runs, HTTP Request runs when it is written out to a mock, and any other block gets pinned output and shows as not tried. The copy names no real key, and a version with a key left in it is refused (ADR 0054, ADR 0061).
_Avoid_: Test copy, sandbox workflow

**Scenario**:
One situation a workflow version is tried in during a simulation, as data in a schema code owns: how each block that reads a source is served (recorded, varied, empty, not found or too slow) and what each Agent block answers. There are six kinds, named in plain words on every page: Normal run, Nothing new to report, Source can’t be found, Source too slow, An Approver says no, and Unusual data. Code picks the kinds that apply, builds one from a template for each, and grades each from the records. The model never grades (ADR 0054).
_Avoid_: Test case, test

**Scenario writer**:
The model in the agent runtime that picks how each scenario of a simulation serves a version's blocks, one scenario for each kind that applies. It writes no words and can name only blocks, samples and plays it was offered. Code checks every scenario it writes, and runs its own templates on any refusal or with no model (ADR 0054).
_Avoid_: Test generator

**Failure note**:
The explainer's picks for one failed scenario: the block, a kind of failure, the play that led to it and at most one name from what happened. Code checks each pick and writes the one plain sentence people see from it. It helps the reader, and code's grade stays the verdict (ADR 0054).
_Avoid_: AI verdict, diagnosis

**Recorded sample**:
An answer from a system, kept only as its allow list says, that a scenario serves or varies. Names, emails, account ids and text people wrote are never kept, and key shapes are masked (ADR 0054).
_Avoid_: Fixture, test data

**Coverage gap**:
A block that no scenario of a simulation reached, or a kind of scenario that applies to the version but has none. A pinned block, or one after a write, is not tried, never reached (ADR 0054).
_Avoid_: Untested block

**Skipped**:
A run that n8n started while an earlier run of the same workflow was still waiting for approval. It stops at its first step and does nothing, so Approvers never see two requests for one change. The Portal says "An earlier run is still waiting for approval."

**n8n's door**:
Where n8n's blocks reach our platform: the address in n8n's `WAB_API_URL`, on a port of its own, and locally the name `blocks-api` on a network n8n and our platform share alone. It answers only node calls and the practice Jira's API, so a block can't act as a person there (ADR 0059, amended 3 Dec 2026).

**Node call**:
One call from a block of the node pack to our platform, such as a Read or an Agent. The first call of a run links its n8n execution to the run. Our platform keeps each block's first answer and gives it again when n8n repeats or retries the call, so no agent runs twice and no change is proposed twice.
_Avoid_: Step call, webhook

**Planner**:
The agent that reads a task, says what it understood, and decides which saved agents to bring in, or that a new agent card is needed.
_Avoid_: Room lead (the old name), orchestrator

**Workflow plan**

The details the Operator and the Planner have agreed on in a chat, including
what is still open. The Operator can change this plan before it becomes a draft.

**Plan review**

The current, checked workflow plan shown to the Operator. Pressing **Create
draft** endorses this version and creates an inactive draft. It grants no
permission to run the workflow or deploy it.

**Planner's box**:
The text box on Home where an Operator says what to automate, check or fix. It starts in the middle of Home and moves to the bottom of the chat after the first message. The Planner answers in the chat with a Planner answer, and its face, the Visor bot, shows whether it is listening, thinking or sorry. The old four-step New workflow screen is gone. Its old address leads to Home.

**Specialist agent**:
An agent, defined by an agent card, that the Planner brings in to do one part of a run.

**Version checker**:
The specialist agent that reads each watched software's releases at its source, compares the newest version with our version, and suggests an upgrade ticket for each one that is behind. It reads GitHub releases, Maven Central and npm. For a package on Maven Central or npm it also looks up known vulnerabilities in our version, in OSV and NVD, and a critical one makes the ticket urgent (ADR 0025). It ships as a template.
_Avoid_: Release checker (the old name), scanner

**Leg**:
Retired on 13 Nov 2026 (ADR 0026). It was the part of a run that n8n carried in one execution, a work leg and an act leg with our platform owning the pause between them. Each workflow is now its own n8n workflow, and n8n holds the wait for approval.

**Write action**:
Any action that changes data in an external system, such as Jira, Confluence or GitLab. It runs only in a deployed version, and waits for an Approver only after an Ask an Approver step (ADR 0061).

**Start from the Portal**:
The block of ours that starts a run when the Portal asks, for Run now. It accepts only a start our API signed for that one run, and it has no setting anyone can change. A test run of a draft hands n8n the same signed start directly.
_Avoid_: Webhook (that is n8n's own block)

**Tell**:
A block that posts a run's result in the team's Teams channel and emails the team's fixed list. Our API writes the message from what the run read and found, never from text in the workflow. It changes no system of record, so it needs no approval, and in a test run it sends nothing.
_Avoid_: Notify, message

**Jira site**:
The Jira that tickets live in: the practice Jira, or one Jira address. Each Jira write action names the site it was approved for, and the safety checker refuses it in any other (ADR 0041). A ticket key means a ticket only together with its site. Changing the token keeps the site.
_Avoid_: Jira instance, Jira server

**Proposal**:
The set of write actions that agents propose for one run. One approval request covers exactly one proposal, and the Approver approves it as a whole.
_Avoid_: Plan, draft (a Draft is a set-up card not yet turned on)

**Approval gate**:
Deploy to live, the one gate every version passes before it runs in the platform's n8n. It waits for a deploy approval as the approval control and the version's risk level ask (ADR 0070). Inside a run, only an Ask an Approver step waits, and the app says the run "waits for approval". The app never uses yes as a noun (team lead, 25 Nov 2026).
_Avoid_: a yes, your yes, the yes

**Ask an Approver**:
The node pack's block that pauses a run until its Approvers approve the next steps, the blocks after its Yes exit, two one after the other when its Approvers setting is 2, as the access review does. Nobody whose work the run is may approve, and the two are two different people. The Approver sees what it guards and every item the run read, and Yes passes those items on. Nothing is hidden: an item with anything shaped like a key stops the run. A block after the step takes its data from those items, and the checker stops one that reads a block from before the step. Only one step set to 2 gets two different Approvers. With nothing proposed, a step that comes after a Propose a change or an Agent block on every path leaves by Nothing to change, unless one of n8n's own blocks that could change something comes after it. Any other step asks about its items on each run (DG-ASK, walk 9). A workflow has it only where the Operator keeps it, and the approval control never turns it off. It was called Ask for approval until 3 Dec 2026 and Ask for a yes before 25 Nov 2026. Workflows set up before then keep the old name, because the platform knows the block by its type, never its name (ADR 0061). The step may ask only above a set number of records, which our API counts (ADR 0070).
_Avoid_: Ask for approval, Ask for a yes

**Tell**:
A Teams card or an email that only reports what a run read or found. It may go out without approval, because it changes no data, under the Tell rule: its recipients are the ones fixed in the Portal, our API writes its words from the run's own reads and agent results, and a test run sends nothing (ADR 0026). The node pack's Tell node sends one.
_Avoid_: Notification, alert

**n8n block**:
One of n8n's own blocks in a workflow, beside our node pack's. n8n loads every built-in block but those that reach its own secrets, disk or host: Execute Command, Local File Trigger, Function, Function Item, LangChain Code and Git (ADR 0051). Any of them works in a workflow, HTTP Request and Code included. In the platform's n8n one runs only in a deployed version, with a System key the platform put on it. The class file labels each operation as a read or a change, for the workflow report and the risk notes. The run line and the canvas badge it `n8n block` and tag it with what it does, such as Reads Jira or Posts in Slack (ADR 0045, ADR 0061).
_Avoid_: built-in node, native node

**Task runner**:
The container where n8n runs the code a workflow gives Code, AI Transform, the Code Tool, Sort and Item Lists. The platform runs it apart from n8n, as `n8n-runners`, with none of n8n's secrets, only the token that lets it take n8n's tasks, and bootstrap refuses to start the platform while n8n would run code in its own container (ADR 0051, spike P9).
_Avoid_: worker, sandbox

**Held block**:
One of n8n's built-in blocks that n8n loads but that can't run on this platform, because it would reach past what a deploy approval covers: the sub-workflow blocks and the n8n block. The checker refuses each with Can't run on this platform, and the block catalogue marks it, so the workflow drafter never proposes it (`n8n_blocks.HELD`, ADR 0051). A block that would reach n8n's own secrets, disk or host isn't held but left out: n8n never loads it.
_Avoid_: blocked node, disabled node

**Platform key**:
Retired on 3 Dec 2026 (ADR 0061). It was a key the platform made in its own n8n that could only read or post. A System key took its place, and it may write.

**System key**:
The key for one system, such as Jira, GitLab or Slack, that any Admin adds on Settings, Systems, with no approval. It is kept sealed in the platform's database, or in Key Vault when the platform's settings give it, and in the platform's own n8n, never in the sandbox n8n, and only a deployed version runs where it is. The one for a Confluence the company hosts never goes into n8n at all: only our own page reads use it (ADR 0078). Google's, a service account's key, goes on the Google Sheets block alone, since one Google key type serves many products (ADR 0078). It decides what a workflow can read and change in that system. A change to its address or account pauses each live workflow that uses it until that workflow is deployed again (ADR 0061). So does removing it, which only an Admin can, and one the platform's settings give can't be removed on the page (ADR 0080). A system with a system sign-in has a lent token in n8n instead (ADR 0071).
_Avoid_: Platform key, write key, connection, credential, token

**System sign-in**:
The platform's lasting permission to use one system as one account, for a system that gives no plain key, such as Confluence Cloud. It comes from a person who signs in and agrees, or from a service account. Only platform-api holds it and refreshes it, and n8n gets a lent token. Signing in again with the same account, by the provider's own id for it, at the same address and for the same access or more is a renewal and pauses nothing (ADR 0071).
_Avoid_: connection, OAuth, login, session

**Sign-in app**:
The platform's registration with one provider, such as Atlassian or Microsoft, which a person needs before signing in to its systems. It has a client ID, a secret and a redirect address. Each environment has its own, and the team that runs the platform owns it, never one person (ADR 0071).
_Avoid_: OAuth app, client, integration

**Service account**:
An account at a provider made for a program, not a person. It keeps working when a person leaves, and it has its own access. A system sign-in uses one wherever the provider offers it (ADR 0071).
_Avoid_: bot, robot user, technical user

**Lent token**:
The short-lived access token platform-api puts in n8n for a system sign-in, and replaces before it ends, usually within the hour. It is all n8n ever holds of a system sign-in, and the sandbox n8n gets none of it (ADR 0071).
_Avoid_: credential, key, access token

**Credential sweep**:
The platform's look at every key in n8n, every minute, whenever a workflow opens in n8n and whenever one comes back. It deletes each key the platform did not make, makes one of its own keys anew when it was changed or moved, marks a workflow its holder added a key for, and takes off a workflow in the platform's project that would run with someone else's key. A key it plants each day proves it (ENGINE-PLAN E17).

**Tell flow**:
The team's one Power Automate flow that posts a Tell's card in the team's channel and emails the team's list. An Operator pastes its address on Settings, Teams posts, where it is sealed and never shown again; the deploy's `TEAMS_TELL_WEBHOOK_URL` is only a starting value (ADR 0063). Until one is set, a Tell goes to the practice copy. Only a different Tell flow pauses the workflows that tell. Setting it alone does not make "Posts in Teams and emails" ready. That waits for E14, when the Planner can lay out a Tell block. The words "Tell flow" never show on a page.

**Teams posts**:
The card on Settings, Systems where any Operator sets where the platform's own cards go: approval requests, Tell posts and team requests. Each row holds one Power Automate flow's address on the team's own environment (`TEAMS_FLOW_HOSTS`), sealed like a System key but never given to n8n. Every save sends a test post first. A flow's last 4 characters tell flows apart, and no page shows an address (ADR 0063).
_Avoid_: Teams webhook, Teams connection (Microsoft Teams is n8n's own Teams block, a separate system)

**Approval card**:
The Adaptive Card the platform posts in Teams for each approval request: what would be written, what the agents found, and who can decide. Its button, Open in AI Workflow Builder, opens the approval page, where the Approver decides. Once decided, the practice copy's card shows who approved or declined, and a real channel gets an outcome card. In the practice copy, an Approver who may decide a run's request also gets Approve and Decline under its card (ADR 0036). A deploy is never approved from a card in real Teams (ADR 0077).
_Avoid_: Teams message, notification

**Decision card**:
What an approval request says to the person who decides, the same lines in the app, the Teams channel and the practice copy: what will happen, what changed, the risk and why, how many records, who decides, and until when. Code writes those lines. An AI summary sits under them in its own box, as help and never the check (ADR 0075, not built yet).
_Avoid_: Approval summary, request form

**Not checked**:
The line on an approval that names what the run could not check, such as software it couldn't read or security advisories the platform can't read yet. It tells the Approver what their approval does not cover. On a live check, it marks a write the platform can't ask about, such as one to a system with no check yet or a value picked while the run runs (ADR 0067).
_Avoid_: Warnings, caveats

**Question on a request**:
A question an Approver who may decide asks the requester, on the approval request, before deciding. Only the requester answers, once, while the request waits for approval. The questions stay on the record, read only, once it is decided. A question or an answer decides nothing.
_Avoid_: Comment, chat

**Requester**:
The person a request is for: whoever started the run, or the workflow's owner when its schedule started it. They answer questions on the request and see the decline reason. They never decide their own request.
_Avoid_: Asker, submitter

**Decline reason**:
The reason an Approver may give when declining, such as "Wrong version". It is optional, and it shows with the declined record.
_Avoid_: Rejection note

**Declined**:
An approval request an Approver said no to. Nothing is written, and for a deploy approval nothing goes live. Every place that shows the run says who declined, that nothing was written, and the decline reason if there is one, in the same words.
_Avoid_: Rejected (in the app), cancelled

**Outcome card**:
The short card the platform posts in Teams once an approval request is decided, saying who approved or declined. A Workflows webhook cannot edit the approval card, so it posts this second card instead. It goes only to the channel that had the approval card. If the channel set up now does not match it, nothing is posted, and the run's activity says so.

**Stop card**:
The card the platform posts in the approval requests channel when a live workflow's run stops. It says what happened, what was written and what an Operator can do next, in the run page's words, and its one button opens that run in the app. It only reports, so it needs no approval (the Tell rule, ADR 0026). The same stop posts once a day until the workflow works again. A test run, or a workflow someone paused or deleted, posts none.
_Avoid_: Alert, failure notification

**Named Approvers**:
The people a use case names for one approval step: who is asked first and, if the Operator chooses one, a backup. Only they can decide that step.
_Avoid_: Assignee, reviewer

**Escalation**:
Asking a step's backup because the first Approver has not answered in time. It changes who is asked, never who may decide.
_Avoid_: Reassignment, handover

**Backup Approver**:
An Approver whom an Admin marks to be asked only when nobody else has answered. They may decide from the start like any Approver, and are never asked about their own work (ADR 0076).
_Avoid_: Deputy, delegate, stand-in

**Reminder**:
A message that an approval request still waits, sent in working hours to the people who may decide it. It stops when someone answers, and it never changes who may decide or approves anything (ADR 0076). At most two for each step: one after 4 working hours, and one when 4 working hours are left. When fewer people may decide the request than it needs, it tells the Admins too.
_Avoid_: Nudge, chaser, escalation

**Expired request**:
An approval request that nobody answered in time. Nothing is written, as when it is declined, and it never approves itself.
_Avoid_: Timed out (that means the workflow engine stopped answering)

**Safety checker**:
The code that reads a workflow version and says what it reads, what it changes and what looks risky, as risk notes. A risk note never stops a version. It stops only what guards the platform or can't run as written: a block n8n never loads or holds, one of our steps set to go on, a block before our first step, an address of the platform's own or one it can't read, a key the platform didn't make or bound elsewhere, a value shaped like a key, and what our blocks or n8n can't run, such as a setting still needed. A version with a stop can't run, and every other can, once deployed (ADR 0061, DG10).
_Avoid_: Flags (retired)

### Watching

**Live activity view**:
A run's page, which shows its steps twice: as an animated stage, the Planner above the steps with the work seen moving between them, and under it as a list that fills in live with the agent at each step, the hand-offs between agents, and where the run stopped (ADR 0081, points 10 and 12). Replay plays a finished run's stage again.

**Run line**:
The row of a run's steps, in plain words, whose links show where the run is: which step is at work, which waits for approval, where it stopped, and which steps are done.
_Avoid_: Progress bar, station strip

**Activity event**:
One recorded thing that happened in a run, such as an agent step, an approval decision or a failure. The live activity view and the AI troubleshooter both read activity events.
_Avoid_: Log line, n8n event

**AI troubleshooter**:
The agent that explains why a run failed and helps the Operator fix it. It answers three questions: what happened, what was affected, and whether a retry is safe.

**Failed part**:
The blocks the AI troubleshooter names as the cause of a stop, once code confirms that they exist in the version that ran and that the run stopped there (ADR 0055).

**Kind of failure**:
What stopped a run, as the AI troubleshooter picks it from a fixed list: not found, refused, no answer, wrong value, changed field, permission, limit, or unknown. Code checks the stop shows it, or shows unknown, and writes the cause people see from it, the failed part, the system and one name from the stop (ADR 0055).

**Missing field**:
A field that a step names and that none of the items it read has, as when a source renames one or a person misspells it. The run stops there and says which field and which step, unless the step says what to use instead (ADR 0064).

**Fix**:
A new version of a workflow that changes only the failed part, drafted by the Fix drafter and proven by simulation. A person asks for one on a stopped run, and it goes live through Deploy to live (ADR 0055, ADR 0061).

**Coordinator**:
The agent that runs one fix, behind the AI troubleshooter's face. It hands work to sub-agents, and its "done" counts for nothing until code agrees. It never writes (ADR 0055).

**Sub-agent**:
An agent the coordinator hands work to: the AI troubleshooter, the Fix drafter and the Scenario writer. The live activity view shows the Fix drafter and the Scenario writer as Orbs once they are brought in (ADR 0055).

**Hand-off**:
One piece of work the coordinator gives to one sub-agent, or to the simulation or the platform's check, and what code found of the result. Each one is an activity event on the stopped run (ADR 0055).

**Round**:
One pass of draft, check and simulate in a fix. A round makes progress only when more scenarios pass than in the round before, and none that passed now fails (ADR 0055).

**Hand back**:
How a fix ends without a fix: the person gets the cause and what was tried, and the workflow is as it was (ADR 0055).

**Refinement**:
The coordinator's loop run on a drafted workflow's Check, once its simulation failed a case or no case reached a block. Code names the blocks where a case failed, and the Fix drafter may change only those. A refined draft is a new revision that goes through the same Check, and it still goes live only through Deploy to live. An Operator asks for it with Refine it, only where Simulation mode's model is on (ADR 0054, section 7).

**Turn back on**:
Retired on 3 Dec 2026 (ADR 0061). It was the press that put an approved fix live after its test run. Deploy to live does both now.

**Scope check**:
Code's check that a fix's draft changes only the blocks the coordinator asked for, and there only the parameters each block's type lists. It refuses anything else, code, a query, an expression it can't read, and a change that adds a write, a system or a key, moves an Ask an Approver step, lets a block go past a failure or changes a person's setting (ADR 0055).

**Kept key**:
What platform-api puts in a plan where a key stood, before it sends the plan for a fix, so no key's value leaves it. A value counts as a key by its name as well as by its shape (ADR 0055).

**Replay of the stop**:
The scenario code adds to a fix before its first simulation, built from the stopped run's own facts. For a source that was not found, the place the run read is gone and every other place answers. The stopped version must fail it and the fix must pass it, so a set of happy paths can't prove a fix that fixes nothing (ADR 0055).

**Reached**:
What a simulated run tried to reach, read from the simulation gateway's record and n8n's run data: a source, an agent card, a change or a place to tell, a mock, or an address. A fix whose run reaches anything the stopped version neither names nor reached widens the change, and so does anything code can't read (ADR 0055).

**Copier**:
The part of run monitoring that copies each new activity event from PostgreSQL to Cosmos DB. It copies a run's events in order, and only one copier works on a run at a time. PostgreSQL keeps every event, so a copy that stops halfway goes on from the copied mark.
_Avoid_: Sync, mirror

**Copied mark**:
For each run, the highest sequence number the copier has put in Cosmos DB. PostgreSQL keeps it with the container's generation, a random value the copier writes into each new container. A new or emptied container has a new generation, so it is copied again from the start. Each copy wakes the live activity view's stream with the new mark.
_Avoid_: Checkpoint, watermark

**Activity reader**:
Where the live activity view, its replay and the AI troubleshooter read activity events: Cosmos DB or PostgreSQL. The setting `ACTIVITY_READER` picks `cosmos` or `postgres`. When Cosmos DB is set up, the copier runs whichever is picked. A place without Cosmos DB, such as a DevNet that does not allow it, reads PostgreSQL.

**Error workflow**:
The platform's own n8n workflow, `run_failure_reporter`, that n8n starts when any of our n8n workflows fails. Its Report a failure block tells our API which execution failed, and our API reads the block and the words from n8n's own record. n8n skips an error workflow that is not active, so bootstrap keeps it active.
_Avoid_: Error handler, alert workflow

**Daily self-test**:
The platform's own n8n workflow, `self_test_failure`, that n8n runs once a day at 06:00 in the team time zone and that fails on purpose. Its failure travels the error workflow to our API like a run's would, and our API keeps when it arrived. It is never a run. `/healthz/ready` warns when none arrived in 26 hours, because then the error workflow is not reporting.
_Avoid_: Heartbeat, canary

**Replica**:
One running instance of a platform service, such as platform-api in Container Apps. Several replicas share one database, and PostgreSQL wakes each one when events are added or copied, so any replica can stream any run. Call the activity log in Cosmos DB the copy, never a replica.
_Avoid_: Pod, node

**Trace**:
The record of one Planner turn, one agent run or one other job a model did, such as drafting a workflow, kept 60 days in Langfuse, which we host ourselves (ADR 0050). It names the person only by a pseudonymous id. Only a turn's and a run's trace holds words.
_Avoid_: Log (the activity log is a different record), transcript

**AI usage**:
The AI calls each workflow made in a month, with their tokens and estimated cost, on Settings, Advanced, for an Admin. The Planner's chat and the judge's calls have lines of their own. Langfuse counts them from the traces, and the platform only reads the numbers. It saves each day's totals before the day's traces are deleted, after 60 days. A cost is an estimate in US dollars from list prices, and a call with no known cost is counted as such, never as 0.
_Avoid_: AI bill, AI spend (some AI calls have no trace, so it is never all of them)

**Rating**:
The thumbs up or down a person gives a Planner answer on Home. It is stored on the answer's trace and nowhere else.
_Avoid_: Feedback, vote, like

**Code flag**:
A mark our code puts on a trace when an answer is likely poor, such as a "didn't follow" dead end or the person typing again within a minute. No model decides it.
_Avoid_: Alert, error

**Judge**:
The model that scores Planner answers against the eval's rubric. It is always a different model from the Planner (ADR 0047).
_Avoid_: Grader, reviewer (a reviewer is a person)

**Review queue**:
The list in Langfuse of traces a teammate checks: those with a code flag, a low judge score or a thumbs down. The teammate marks each one a real problem or fine.
_Avoid_: Inbox, triage list

**Regression case**:
An eval case made from a real problem found in the review queue. It is committed with the fix, and the eval runs it on every later change to the Planner, so the same miss cannot come back.
_Avoid_: Bug case, golden (the golden sets are written by the team)

### Setting up

**Connection**:
Retired on 3 Dec 2026 (ADR 0061). It was the platform's account in another system with its key, and Confluence's listed the only pages the platform could read. A System key took its place, and no list of allowed places limits what our Read block reads.

**Practice copy**:
A stand-in for Jira or Teams that the platform runs itself, so demos and tests write without touching a real system. Each one answers the same API as the real system, so moving to the real one is a change of settings (ADR 0035). The setting `PRACTICE_SYSTEMS` turns their own pages on or off.
_Avoid_: Mock (in the app), sandbox

**Team time zone**:
The zone the team works in, Singapore unless the setting `TEAM_TIME_ZONE` names another. Every time the Portal shows without naming a zone is in it, and so is a new schedule. Every workflow's own n8n workflow runs on it. The agents' today, the day a run started, and every day an agent searches Jira by are days in it, so a search "since 18 Oct" starts at midnight there.
_Avoid_: Server time, UTC day

**Confirmation**:
A second person's approval of a setup change before it takes effect, such as making someone an Approver or using a new AI model address. Any other Admin may confirm, but never the person who asked (ADR 0069).
_Avoid_: Approval (that is for a run's proposal), sign-off

**Who approved what**:
The file an Admin downloads for an auditor from Settings, People. It has a row for each decision in the days picked: each deploy, each Ask an Approver step in a run, and each setting a second Admin confirms. A request nobody answered is a row too, and so is a deploy or a step that asked nobody, with the reason. It is read from the records the platform already keeps, and the settings history names who took it (ADR 0070).
_Avoid_: Approvals export, audit report, audit log (the settings history and the activity log are the logs)

### Roles

**Operator**:
A support staff member who describes tasks, deploys workflows to live and starts runs. An Operator doesn't change Settings (ADR 0069).

**Approver**:
A person who decides deploy approvals and the requests of an Ask an Approver step. An Approver can never approve their own work. At least two people are Approvers.

**Admin**:
A person who owns Settings: the People list and roles, the systems and their keys, the AI model, Teams posts, team defaults and the approval control. Only an Admin changes them. Making someone an Admin or an Approver, a new AI model address, and moving approval to Ask by risk or Off each wait for a second Admin. At least two people are Admins. A person may hold any mix of Operator, Approver and Admin (ADR 0069).
_Avoid_: Owner, superuser

**Act as**:
An Admin, on a test environment only, using the app as another person on the People list without signing out. Every screen says so, the rules see the chosen person, and records name both people, as "Alice, acting as Carol" (ADR 0069).
_Avoid_: Impersonate, log in as, view as

**Sign-in attempt**:
One Admin's try at signing in to a system, from the press of "Sign in with Atlassian" to the save (ADR 0071). It works once, for the person who started it, and ends after 10 minutes. Nothing in use changes until its connection test passes.
_Avoid_: Session, connection request

**Help and tour**:
A short tour of the app for each role, opened from the foot of the rail, just above the person. A small card says one step, a ring marks the real button or box, and a step ticks off when the person does it. It never asks anyone to send, approve, change or delete. How far a person got is kept on their own device only.
_Avoid_: Onboarding, walkthrough, quest

**People list**:
The platform's own record of who may use it and which roles they hold. Sign-in only says who someone is; the People list gives them their roles. Someone who signs in but is not on it is told to ask an Admin.
_Avoid_: Users, accounts, app roles

**n8n access**:
A mark on an Operator in the People list that lets them see a workflow's n8n blocks and edit copies in the sandbox n8n, where a sandbox is linked. Only Operators can have it, because what they change there can become a workflow, and Approvers never can: gaining the Approver role ends it. The platform makes the person's account in the sandbox n8n with the same email, and never one in the platform's own n8n. Everyone else sees the workflow's plain steps. It is not a role (ADR 0043, ADR 0058).
_Avoid_: n8n role, n8n admin

**Service health**:
Whether the platform's own services answer, how often they fail and how slow they are. The team that runs the platform reads it in Grafana, never in the Portal (ADR 0073).
_Avoid_: Monitoring (Run monitoring is the context that shows runs), uptime

**Service alert**:
A Teams post that says one of the platform's own services is down, failing or slow, or is back to normal. It goes to whoever runs the platform and never names a workflow or a person. Jira or another outside system that doesn't answer never causes one. A workflow that stops gets a Stop card instead.
_Avoid_: Notification, incident, alarm
