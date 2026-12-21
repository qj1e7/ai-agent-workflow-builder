# Chat first, on the desktop

**Status:** the design target since 13 Nov 2026. The team lead chose it on that day, and the app is built from it. Since 22 Nov 2026 it is drawn in the Mission control look, light (ADR 0052). Since 19 Dec 2026, Direction B (`docs/design/direction-b/`, ADR 0081) is the target for the look, the rail and header, Activity, Approvals, the Settings tabs and the workspace's layout. This sketch stays the target for flows, words and motion that Direction B doesn't show.

`prototype.html` is the clickable sketch "Chat first, on the desktop", version 3. Its shared copy is https://claude.ai/artifact/76LFBEeXhPxGKYdwB6EsRg. Open the file in a browser. It needs no server.

## How to use it

- It is the source of truth for screens, flows, words and motion. Build what it shows, in its words.
- Use the controls above the app window:
  - "View as" switches between Alice, Alice with n8n access, and Bob, an Approver.
  - "Play" runs each flow: Morning check, A run stops in Teams, Ask in my words, Change by talking, Something it can't do, Bob declines, Browse, Change in the sandbox, Draft a workflow, Bob approves a draft, Bob approves a change, Access review, Alice moves to Ask by risk, Bob turns approval off, Explain, Bob reviews an access review, A system’s address changed, A Jira project changed, Connect Confluence, and Confluence’s sign-in ended.
  - "Speed" set to Instant is best for screenshots.
  - "Tracing" turns the thumbs under each Planner answer on or off, as the capability registry will (ADR 0050).
  - "Approval" picks Always ask, Ask by risk or Off, as an Admin does on Settings, People (ADR 0070). "Erin confirms" plays the second Admin, whom the sketch has no screen for.
  - "New words" set to Show marks every label or sentence that is new against the sketch of 13 Nov, in place, and counts them. The team lead approves or changes them there.
- The lists under the window say what each flow is meant to show. The first, "Redrawn on 22 Nov 2026", covers the new look. "What's new in version 3" covers the flows, and its second part covers the workflow drafter screens from ADR 0051, added on 16 Nov 2026.
- The sketch uses sample data only. The demo bar, Play, Speed, Tracing and New words are for the sketch, not the app.

## Connect Confluence, 17 Dec 2026 (ADR 0071)

An Admin connects Confluence on Settings, Systems, without opening n8n. ADR 0071 is accepted, and nothing here is built yet. Where an older section says any Operator adds a system, read Admin (ADR 0069).

- **The address comes first, and it decides the rest.** At `atlassian.net`, the form offers a service account, marked Recommended, or signing in. At any other address the company hosts Confluence itself, so the form asks for an access token and says only our own Read block can read it.
- **Signing in.** "Sign in with Atlassian" opens a new tab. The form waits, then runs the test by itself. The test shows the site, the account, and whether the sign-in can read, or read and change.
- **No Atlassian app yet.** The form says so and asks for the two things Atlassian gives, beside the redirect address to copy. An Admin does this once.
- **Refused.** A cancelled sign-in and an account that can't open the site each say what happened, and that nothing changed. The same button tries again.
- **Ended.** The card says Not working and "Confluence does not accept the key.", as it does for any refused key, with Fix Confluence. The same account again, for the same access or more, pauses nothing. Another account pauses the live workflows that use it, and the form says how many before anything is saved.
- **The Site is set for you.** A Confluence block with no Site gets the one on the card. The draft's card, a change's list and the Approver's card under Systems each say "The platform set the Site in “Read the page” to https://codesparks.atlassian.net." Built, not drawn here, as no draft in the sketch uses Confluence.
- **Less access that n8n can't take in.** The old key leaves n8n before the save. When n8n doesn't answer, the form says "The platform couldn’t finish just now, so nothing changed. Try again in a minute." Not drawn.
- **Not drawn.** The page Atlassian sends the other tab back to. It closes by itself. If the browser keeps it open, it says "You can close this tab. The platform carries on in the other one." If no tab of ours answers it, it says "Nothing is waiting for this sign-in. Start again on Settings, Systems." Also not drawn: the date an access token or a Microsoft app secret ends, and the notice 14 days before. The form doesn't yet show going from Read and change down to Read, where it names each live workflow that changes Confluence, because saving pauses those. Teams, Outlook, Google Sheets and Salesforce keep the older drawing until their own step.

Where to click: play "Connect Confluence" and "Confluence’s sign-in ended". "Atlassian app" and "At Atlassian" in the bar pick the other states. To see the access token, press "Fix Confluence" and type `wiki.codesparks.example` in the address.

New words: "Where is your Confluence?", "How it connects", "With a service account", "By signing in", "What workflows may do", "Read", "Read and change", "Sign in with Atlassian", "Finish at Atlassian, in the other tab.", "Open it again", "The platform has no Atlassian app yet", "Save the app", "Change the Atlassian app", "This is another account.", "Nothing paused." and "None. This sign-in only reads."

## A Jira the company hosts, 18 Dec 2026 (ADR 0079)

Jira's form now asks for the web address first, as Confluence's does. At `atlassian.net` it asks for an email and an API token. Any other address is a Jira the company hosts, so it asks for a personal access token and the day it ends.

Where to click: on Settings, Connections, press "Update Jira" and type `jira.codesparks.example` in the address. An address that starts with `http` is refused before anything is sent.

New words: "Where is your Jira?", "Personal Access Token", "The token can do all its owner can. Use a shared account that can do only what workflows need.", "It needs Jira 8.14 or later. For Jira Cloud, use its atlassian.net address.", "Tested against a stand-in, not yet a real Jira your company hosts." and "Jira knows this token. Which projects it can use wasn’t checked."

Beside Deploy to live, for a step n8n can't do on such a Jira: "“Create ticket” sets labels, and n8n leaves them out on a Jira your company hosts. Take the labels out." The sketch doesn't draw that line.

## A stopped run in Teams, 16 Dec 2026 (issue #516)

When a run stops, Teams gets a card in plain words with one button, so an Operator can act without opening n8n.

**Built on 16 Dec 2026, as the team lead chose: the channel's card.** Its one button, "Open in AI Workflow Builder", opens that run in the app, where the person is signed in and their role is checked before they press anything. The card in an Operator's own chat, with Retry, Fix it for me or Pause on it, isn't built. In real Teams it never will be: each card there has one button that opens the app (ADR 0077, rejected on 17 Dec 2026). The sketch keeps the chat card in the practice drawer.

How the built card works:

- **It goes to the approval requests channel,** or to the practice copy when none is connected. Settings, Teams posts says so.
- **It says the next step** the app offers for that run: "An Operator can ask for a fix." only where Fix it for me could start, then "An Operator can change it in the app.", "An Operator can retry it.", or the run page's own advice, such as "Check GitHub’s key on Settings, Systems." Where the run page says to wait or check first, the card never says to retry. One thing only the page knows, because it reads it as it opens: with no AI model connected, it holds Retry back.
- **The same stop posts once a day** until the workflow works again or a new version goes live. A broken workflow that runs every 5 minutes would fill the channel otherwise. A different stop that day posts its own card.
- **These post nothing:** a test run, whose starter is watching, a workflow someone paused or deleted, and a run that goes on again before its card is posted.
- **When Teams is down,** the card is tried for a day.
- **A run a live check stopped** (ADR 0067) posts the same card, with the check's own words. So does an approved run that n8n couldn't carry on.

The rest of this section describes the whole sketch, the unbuilt chat card included.

- **What it says.** What happened, whether anything was written, and whether a retry helps. These are the run page's own words, from one place in the code.
- **The one button.** It is the one next step, picked by why the run stopped:

| Why it stopped | Button | What the card adds |
|---|---|---|
| The system didn't answer | Retry | |
| A field the workflow reads moved | Fix it for me | Nothing changes until an Approver approves the fix |
| The system refused the key | Pause | An Admin checks the key on Settings, Systems |
| The AI model refused the call | Pause | An Admin checks it on Settings, AI model |
| The approved name is now another repository | Pause | An Operator picks the right one in the app |
| A field moved, and Fix it for me is off here | Pause | An Operator can change it in the app |

- **After a press,** the same card says what became of it, such as "It ran, and now waits for an Approver." Where a person has something to do in the app, the button becomes "Open in AI Workflow Builder".
- **Who sees the button.** Only an Operator's own chat with the platform has it. The channel's card has only "Open in AI Workflow Builder", because Teams doesn't tell the platform who pressed there. A deploy's card works the same way (ADR 0061).
- **Where it differs from the run page.** When the AI model refused the call, the run page keeps Retry, for once the model works again. The card offers Pause, because a retry at that moment would be refused.
- **Not drawn.** A run that a live check stopped (ADR 0067) has no card in the sketch.

Where to click: play "A run stops, in Teams". "Why it stopped" picks the button, and "Fix it for me" set to Handed back shows a fix that needs an answer.

## Sign in to Confluence, 18 Dec 2026 (ADR 0071, build steps 8 and 9)

Drawn under the window, as its own section with a state picker.

- **Where.** The Confluence form, for an address at atlassian.net. The service account stays first.
- **The app.** An Admin enters the app's client ID and secret once. The form shows the exact address to copy into the app at Atlassian.
- **Another account than before** asks first, and says how many live workflows it pauses.
- **It renews itself** each half hour. When Atlassian says it is over, the card says "The sign-in has ended. Sign in again."
- **The form says** it was tested against a stand-in, until a person has tried a real Atlassian site.
- **The other tab** is the page Atlassian sends the person back to. It hands the answer to the form and closes.

## Sign in to Microsoft Teams, 18 Dec 2026 (ADR 0071, build step 13)

Drawn under Confluence's sign-in, with a state picker for what differs.

- **Which Teams.** This key is only for n8n's own Teams block. Notices and approval requests keep going through Teams posts. The form says so, and an approval never uses this key.
- **The directory comes first.** The form takes a directory's ID and no web address, so the platform calls only Microsoft's own hosts.
- **The app.** A person registers it at Microsoft, from the steps on the form. No step of ours makes or changes one.
- **The app's secret ends.** The form asks for the day, and the card warns 14 days before. A new secret needs no new sign-in.
- **Read, or Read and change.** Read can't post. A workflow that posts with n8n's Teams block then can't go live, and a live one stops before it starts.
- **More than we asked for.** An account may have agreed to more before, and Microsoft's token carries it all. A workflow may do only what the Admin picked and Microsoft gave, both. The test and the card name the rest: "The token itself can still do more, which no workflow may use: Mail.Read." They also say where a Microsoft admin withdraws it.
- **The form says** it was tested against a stand-in, until a person has tried a real Microsoft.

## Who approved what, 17 Dec 2026 (ADR 0070, issue #515)

An auditor wants to see who approved what without opening the app. So an Admin downloads one file.

- **Where.** Settings, People, under the approval choices. It is called "Who approved what".
- **What to press.** A From date, a To date and Download. The last three months are picked already. Two dates the wrong way round get one line that says so, and nothing downloads.
- **Who sees it.** Only an Admin, as nobody else may read everyone's decisions in one place. Anyone else doesn't see the section, so no button refuses them.
- **The file.** A CSV that opens in Excel, with one row for each decision: a deploy, a new schedule, going back to an older version, an Ask an Approver step in a run, and a setting a second Admin confirms. A high-risk deploy has a row for each Approver. A request nobody answered is a row too, and so is a deploy nobody had to approve, with the reason. Its last row says how many rows it holds and which days it covers.
- **The log.** "Downloads of who approved what", under "Changes to this setting", names who took the file. The two lists are apart, so many downloads never hide a change.

Where to click: view as Alice, open Settings, People, and press Download.

## Always ask, Ask by risk or Off, 16 Dec 2026 (ADR 0070)

This replaces the On and Off switch in every section below. Where one of them says "Approval switch", read the approval control.

- **The setting.** Settings, People has three choices under "Approval before a workflow goes live". Each says what it does in one line, and the one in use says "In use". Only an Admin can pick. Anyone else sees the one in use.
- **The rules stay folded.** "Rules for approval" opens three short lines: two Approvers for a workflow that deletes something or changes access, a second Admin for Ask by risk or Off, and a workflow's own approval step. The app folds "Rules for roles" under People the same way.
- **Picking asks first.** A pick sends nothing. It opens a question with Cancel and one button: "Use Always ask", which happens at once, or "Ask a second Admin". The focus stays on the choices, so the arrow keys can move past one.
- **While a request waits,** the choice in use stays, and the page says who asked and when the request ends. A second Admin sees Not now and Confirm. The one who asked sees Keep Always ask.
- **The draft.** Under Ask by risk, a workflow that only reads and reports has "Deploy to live" as its button, and its Approves row says "Nobody. It only reads and reports." Where a page has no such row, the line beside the button says it. Any other says why it waits: "It needs an Approver, because “Create ticket” changes something."
- **No banner under Ask by risk.** Off keeps its banner.

Where to click: play "Alice moves to Ask by risk", then press "Erin confirms".

## One decision card, 17 Dec 2026 (ADR 0075)

Status: **built.** The app's approval page, the run's approval, the Teams channel and the practice drawer all draw it.

An approval request says the same lines in the same order in the app, in the app's practice Teams drawer and in the Teams channel: what will happen, what changed, the risk and why, how many records, who approves, and when it ends. Code writes them. The AI summary has its own box under them.

| State | What the card says | Buttons |
|---|---|---|
| Waiting | "Waiting for approval", as its tag | As the list below says |
| Reminder | Above the title: "Still waiting for an Approver." and "Bob can decide it. So can Dan, the backup." The last one adds "This ends tomorrow at 10:00." | Only "Open in AI Workflow Builder". The message that asked keeps its own |
| Only a backup | Above the title, on the card that asks: "Only Dan, the backup, can decide it." | Only "Open in AI Workflow Builder" |
| Nobody can decide | Above the title, on the card that asks or on the next reminder: "Nobody else can approve this. Ask an Admin to add an Approver." and "The Admins are Alice and Bob." | Only "Open in AI Workflow Builder" |
| One of two approved | "Dan approved it first, at 11:05. It needs a second Approver." | The same, for the second Approver |
| Approved | Who approved, when, and what became of it | None |
| Refused | Who declined, when, why, and that nothing went live | None |
| Expired | "Nobody answered in time. Nothing went live." | None |
| Can't be approved | "It can't be approved.", why, and who to ask | None |
| Already answered | Who answered, and "Your press changed nothing." | None |

- **The buttons stay where they are today.** The app's page has Approve and Decline. The practice drawer is part of our own app, so a run's card there keeps Approve and Decline for an Approver who may decide (ADR 0036). When a run brings items to read, the drawer sends the Approver to the page instead. The channel's card only opens the app.
- **Not redrawn.** The Approver's page in the sketch keeps its older layout. Where its order or words differ from this card, the card wins. The access review's card in the Teams drawer is unchanged too.

Where to click: the first board under the app window. Press a button on one card and the others follow. The drawer shows a run's card with its buttons when you view as Bob while the FastAPI run waits.

## When nobody answers, 17 Dec 2026 (ADR 0076)

Status: **accepted and built.**

- **A reminder is a new message,** in the Teams channel and in the practice drawer. It is the request's own card with its lines above the title, because Teams folds a long card: why it comes again, and who may decide.
- **A backup is named as one.** "Bob can decide it. So can Dan, the backup." A backup who can't decide is said too: "Dan is the backup, but this is their own work."
- **The run's log** says "Reminded Bob. Asked Dan, the backup." From then on it is "Reminded Bob and Dan that the approval request still waits." A deploy's page says the same under its end time, with when.

"When nobody answers" sits on Settings, People, under the approval choices. An Admin changes "Remind after" and "Backup Approvers", and everyone else reads one sentence that says what is set. When one Admin changes either, the other Admins get a row in Needs you, "The approval settings changed", that says who changed what. It opens the setting, and "Put away" takes it off.

Where to click: open Settings, People as Alice and then as Bob. Then press "Erin changes the backup" beside "Approval" and look at Alice's Home.

## A button in Teams that acts: not planned, 17 Dec 2026 (ADR 0077, rejected)

The team lead turned this down. Every card in real Teams has one button, "Open in AI Workflow Builder", and people decide and act in the app. The board that drew a person's own chat in real Teams is gone from the sketch.

The practice Teams drawer is part of our own app, so an Approver keeps Approve and Decline there on a run's card. A deploy's card there has only the link, because a deploy is decided on its page (ADR 0075).

## Ask above a number, 16 Dec 2026 (ADR 0070, section 5)

An Ask an Approver step may ask every time, or only above a number of records. Our API counts them. At or under the number the run goes on and says nobody was asked.

The number counts only when code can show that each item changes at most one record, as n8n's Jira block does when it closes one ticket. An HTTP Request, a Code block or clearing a sheet can change many records at once, so a step before one of those asks every time and offers no number.

One example workflow carries the number everywhere: "Close old Jira tickets". Every Monday at 9:00 it reads the open tickets in MOCK that haven't changed for 90 days, asks an Approver above 20 records, and closes each one with n8n's own Jira block.

- **A draft.** Play "Ask above a number". The set-up card's "Approval step" row has "Every time" and "Only above [20] records". The 20 is the team's usual number, marked as a guess until it is changed. The Approves row says the number: "Then any Approver except you, only above 20 records." Type 0 or 150 to see "Use a whole number from 1 to 100.", and the button reads "Fix the number first".
- **When the count can't be trusted.** Play "Count can’t be trusted". This draft, "Send leavers to the HR API", changes data with an HTTP Request. Its row has no number: "Asks every time, because “Send to the HR API” can change many records at once."
- **Deploy to live.** Play "Bob approves above a number". For "Close old Jira tickets", "Asks an Approver" reads "Above 20 records. At 20 or fewer, nobody is asked."
- **A workflow's page.** Set "Close old Jira tickets" in the demo bar to "Live, asks above 20 records". Under Workflows the step reads "Bob or Dan, above 20 records". The Software watchlist is as before: it writes through our own block, so its step asks every time and shows no number (ADR 0061, section 6).
- **Runs.** Open History on that page. The run of Mon 7 Dec, 9:00 closed 12 tickets. The step passes with "Nobody was asked. 12 records, and it asks above 20.", drawn grey and dashed with "Not asked", never a green tick, and the lines into and out of it are solid because the run did go that way. The run of Mon 14 Dec, 9:00 has 37 records and waits.
- **The approval page for 37.** As Bob, "Needs you" and the run's "Review and decide" open it: "37 records. This step asks above 20." Below it, every ticket is shown in full, the way an access review shows its accounts. The 37 tickets are built by a small helper from a few lists, so each is different.
- **Settings, Advanced** (Team defaults) has "Records before an Approver is asked", with Change. A change adds a line under "Changes", the one list for all team defaults.
- Run pages between 641 and 1240 px wide draw their steps a little narrower so they fit.
- A step that was passed without asking (`.fn.skip`) joins its neighbours with solid lines. A done step has its green border again, and "Closes Jira tickets" no longer has a green box of its own.

New words: "Only above", "records", "Use a whole number from 1 to 100.", "Fix the number first", "Asks every time, because “Send to the HR API” can change many records at once.", "Bob or Dan, above 20 records", "Nobody was asked. 12 records, and it asks above 20.", "37 records. This step asks above 20.", "Above 20 records. At 20 or fewer, nobody is asked.", "Not asked", "Each ticket, in full.", "Asks an Approver", "Records before an Approver is asked" and "Changes".

## Less words, 15 Dec 2026 (ADRs 0052 and 0066, amended)

The team lead approved the drawings of four pages and of the run page's motion. The sketch now draws them. Turn on New words to see each new label marked in place. Where an older section below disagrees, this section wins.

### A run's stage moves

- A small token leaves one step, rides the line into the next, and the line fills behind it. The Planner's hand-off is a token of its own, down its own line.
- Every line has an arrowhead, so the direction shows with no motion. The Planner's lines leave from under its name, turn one rounded corner and drop straight into the step.
- A step at work has a ring that turns, and arrows flow into it along its line. The gate that waits has the same arrows, slower and in amber, with the pulse it had.
- A step that is done closes its ring in green and the tick pops in. When the run finishes while someone watches, one light crosses the whole line.
- A stop shakes once, then holds still and red, with a red dashed line into the step.
- What stays: the tries, the timer, the words under each step, the line to the system that failed, the AI troubleshooter, Replay, and the stage playing once when it opens. A change while you watch moves only the steps that changed. Moving that repeats (the ring and the arrows) pauses while the stage is out of view.
- Where to click: play "Morning check", then More details. Replay plays it again. Set Speed to Instant, or turn on reduced motion in the system, and the final state shows at once.

### A workflow's page

- No label above the title. The state pill stands beside it.
- A workflow that is simply live has no box. The next run is a quiet line under the title, and its one button (Change) sits beside More.
- The box stays for a stop, a pause with its reason, a live check that doesn't fit, a change waiting in n8n, and a change made outside. Each keeps its words and its button.
- "Steps · last run today 8:00" heads the steps. There is no legend, and no "No system access" or "Waits for approval" under a step.
- "History · approved by Bob", folded.
- The Ask an Approver step names who can approve: "Bob or Dan", or "You or Dan" to Bob. With two Approvers it says "Bob and Dan, in turn". Where the names don't fit, it gives a count, "Any of 5 Approvers", and where too few can approve, "Needs another Approver". There is no Who approves fold (team lead, 16 Dec 2026): it only repeated the general rules.
- Where to click: play "Browse" for a stopped run, then Workflows in the rail and "React release check" for a live one.

### The Workflows list

- A table with the columns State, Workflow, Runs, Last run and Next run. A dash stands where there is nothing. A stopped run reads "Stopped" and its date, with no reason. The reason is on the run.
- The filter chips stay above it. The count line under the title is gone.
- A row opens its page, from the name or anywhere on the row.

### The Approver's page for a deploy

- Three boxes: What it does (When, Does, Changes), Checks and Details. On a wide page Checks stands to the right.
- "Deploy to live, from Carol's draft" stands under the title, not above it.
- Checks holds the risk result, the practice line, then Approve and deploy over Decline. A risk is a line of its own in the box, above the buttons, and never hidden. The yellow warning for a system that isn't connected stays, above the boxes.
- Where to click: play "Bob approves a draft", and "Bob opens a draft, Slack not added" for a risk.

### Where the sketch is silent

- Practice Jira (the Jira page, shown only while no real Jira is set up) groups its tickets under To do and Done, and a row opens that ticket's own details. The app does this.
- What it can do is its own page, opened from the person menu, for Operators only (ADR 0066, amended). How it works no longer sits in Settings.
- Settings is not part of this. It waits for the lanes' issues #514 and #515.

### New words

Switch "New words" to Show to see each one in place.

- **A workflow's page.** "Steps", "· last run today 8:00", "Next run tomorrow, 8:00" and "· approved by Bob".
- **The Workflows list.** The columns "Runs", "Last run" and "Next run", and "Check stopped".
- **The Approver's page.** "What it does" and "Checks".

## One path, 12 Dec 2026 (ADR 0066)

The sketch now draws one way to build and four states. Turn on New words to see each new label and sentence marked in place. Older sections below describe earlier versions. Where they mention the board, the slim list, the In n8n tab, Test run or the sandbox, this section wins.

### Four states, one button

- Every workflow is Draft, Waiting for approval, Live or Paused. "On" is now "Live".
- Needs you is no longer a state. It is only Home's list. Its count shows on Home's rail item and nowhere else.
- A workflow's last run is one line under its state. It turns red when the run stopped.
- Each state has one main button. Draft: Send for approval (Deploy to live while the Approval switch is off), or Fix it when its practice check failed and a fix is offered (else Change), or Try again when nothing was tried, with Send anyway in More (Deploy anyway while approval is off). After the deploy's test run fails: Check again, for 7 days. Waiting for approval: none for the drafter, Review for an Approver. Live: Change, or Open the run when the last run stopped. When a live check doesn't fit (ADR 0067): Open in n8n for an n8n block's write where this person may open the copy, no button otherwise and none for our block's write, and Start again on the run page where a start may work. Paused by an Operator: Resume. Paused by the platform: Deploy to live again when a system changed, or Put back the approved version when the version changed outside.

### Home

- Home is the Planner's box with its chips, Saved drafts and Needs you. The board of workflow tiles and the slim list are gone.
- Needs you is one list. The "Do now" and "Set up" headings are gone.

### Workflows

- One calm table: state, workflow, runs, last run and next run. The "Less words" section above has the columns.
- Filter chips: All, Draft, Waiting for approval, Live, Paused.
- "New workflow" opens the Planner. The Needs you section and "Build it in the sandbox" are gone.

### A workflow's page, status first

- Name, state pill, and the one button. A live workflow shows only its next run as a quiet line. The sentence on where it stands sits in a box only for a stop, a pause, a live check that doesn't fit or a change.
- The steps sit on one line. History (runs and versions) is folded.
- More holds Run now, Pause or Resume, Change (when it is not the button), Roll back, Open in n8n (only for people with n8n access) and Delete last. Delete asks in the menu.
- Gone: the In n8n tab, the Summary tab, "Make a sandbox copy to change", "Edit in the sandbox", the "Opens in n8n as" lines and the long Who approves paragraph.
- The Software watchlist uses the same page and keeps its own list section.
- The page holds about 45 words and 4 controls when the last run stopped.

### The Planner's card

- Four rows: When, Does, Changes, Approves, one line each. Approves says who approves going live, and, only with an Ask an Approver step, who approves each run. A notice-only workflow reads "An Approver, once, before it goes live. Its runs ask nobody." With approval off: "Nobody. Approval is off."
- One button: Send for approval, or Deploy to live while the Approval switch is off. A quiet Never mind link sits beside it while the card is asking.
- Pressing it shows "Checking...". Then one line that claims only what practice showed: "Worked on practice copies. Sent to Approvers." when every step ran, "Not every step was tried: ... Sent to Approvers." when one didn't, "Practice copies aren't set up here, so nothing was tried." on an install without them, or "Check failed at Read release." with Fix it where a fix is offered.
- Gone: Test run, the side panel with n8n blocks, and the words "practice run", "practice cases" and "practice systems".
- The drafted-workflow card ("Draft a workflow") works the same way. A change made in n8n comes back as a card with the same four rows and the same one button.

### A run's page

- One line on what happened and one button. The In n8n tab is gone.
- The troubleshooter says one thing.

### Settings

- Three tabs: Connections (Systems and Teams), People (people, roles, the approval switch) and Advanced (AI model, team defaults).
- How it works leaves Settings. It is the page "What it can do", from the person menu, for Operators (see "Less words" above).

### Play flows

- "Change in n8n" (was "Change in the sandbox") goes through More, then Open in n8n, and ends with Send for approval.
- "Draft a workflow" and "Ask in my words" end with Send for approval.
- Bob's approval flows land on the same pages with the new words.
- The demo bar's old Test run control is gone. "Deploy's check" sets whether the check passes or fails. "n8n build" sets whether n8n built the draft.

### New words

- States: Live, Waiting for approval.
- Card rows: Does, Changes, Approves.
- Buttons: Send for approval, Deploy to live, Fix it, Try again, Check again, Open the run, Send anyway and Deploy anyway (in More), Done in n8n, Keep it, Withdraw, Discard.
- Lines: "Checking...", "Worked on practice copies. Sent to Approvers.", "Check failed at Read release.", "Any Approver except you, on each run.", "Approval is off, so it goes live as soon as it is checked.", "Open in n8n is in the More menu on its page."

## Live checks, 13 Dec 2026 (ADR 0067)

A live workflow's writes are checked against the real Jira each day, at the start of each run and when an Approver says yes. The sketch draws one example: the React release check, which creates a ticket in Jira project MOCK, and the change "Jira project MOCK now needs Component on new tickets."

### What is drawn

- **Needs you** on Home has one row for the workflow: "React release check can’t write its tickets". A run the check stopped changes the same row to "was stopped before anything ran". It is never two items. For n8n's own block the row's button is Open in n8n, only for a person the platform lets open the copy (ADR 0066, 13 Dec amendment). Anyone else has no button, and the line says "Someone with n8n access can change the step." For our block there is no button, and the line says a Jira admin can give Component a default or take it off the create screen. A key refused or no answer raises no row. A run the check stopped for one of those shows on Home as a stopped item: the check's own line, such as "Jira refused the key. An Admin checks it on Settings, Systems.", and one button, Start again, with See the run in its menu.
- **The workflow's page** says the same line and has the one button: Open in n8n for n8n's block where this person may open the copy, none otherwise and none for our block. For a key refused or no answer the one button is Open the run.
- **The run page** for a run the check stopped has three lines, one for each result: "Stopped before anything ran. Jira project MOCK now needs Component on new tickets.", "Jira refused the key. An Admin checks it on Settings, Systems." and "Jira didn’t answer, so nothing ran." Nothing was read or changed. The first step shows "Stopped by the live check". Start again is the one button for a key refused or no answer. Where the field is missing, Open in n8n is the one button for n8n's block where this person may open the copy, Start again is quiet, and our block has only the quiet Start again. A new run is checked again and needs no new approval. Run now stops the same way.
- **Bob's approval page**: when he presses Approve and the check doesn't fit, a line says why and "The request stays open." The yes isn't taken. Approve stays the one button. The same page with the check passing approves as before.

### Where to click

- Set "Live check of MOCK" to Fits, "Doesn’t fit, found today", "Doesn’t fit, run stopped", "Key refused" or "No answer". "React writes with" sets our block or n8n's block.
- View as Bob, open the approval, and press Approve to see the refusal.
- Play "A Jira project changed" walks the row for our block, the row for n8n's block, Open in n8n opening the copy, the stopped run, and Bob's refused yes.
- The sketch draws the row for the React release check only. Any other live workflow that writes to MOCK would get its own row.

### New words

- Buttons: Start again. Open in n8n (on the row, the workflow’s page and the run page) is new in those places.
- Needs you: "React release check can’t write its tickets", "React release check was stopped before anything ran", "Jira project MOCK now needs Component on new tickets.", "A Jira admin can give Component a default or take it off the create screen.", "Someone with n8n access can change the step."
- Run page: "Stopped before anything ran. Jira project MOCK now needs Component on new tickets.", "Stopped by the live check", "Asked Jira whether the ticket still fits.", "Last run stopped before anything ran. Jira project MOCK now needs Component on new tickets.", "Last run stopped. Jira refused the key. An Admin checks it on Settings, Systems.", "Last run stopped. Jira didn’t answer, so nothing ran."
- Approval: "Jira project MOCK now needs Component on new tickets, so your yes wasn’t taken.", "Jira didn’t answer, so your yes wasn’t taken. Try again in a minute.", "Jira refused the key, so your yes wasn’t taken. An Admin checks it on Settings, Systems.", "The request stays open."

## Matched to the app, 27 Nov 2026

The team lead asked for the sketch to match what main decided since 13 Nov. These changed:

- **No Watchlist in the rail.** The Software watchlist is a workflow (ADR 0053, item 4, and #361). It shows on Home's board, in the slim list and on Workflows like any other workflow, with its state, its next run and its last run. Its page is a workflow page, as the app's:
  - its title and state, with Run now and Pause on top (Resume while paused, and no Run now while the list is empty);
  - When with its quiet Change, Who approves and Next run;
  - its steps "with the last run": Read versions reads GitHub, Maven Central and npm;
  - "The list" with Add software, the filter chips and the rows, problems first;
  - Recent runs and Versions, and, for people with n8n access, the In n8n tab and Open in n8n.

  It has no Change button and no Delete. A software opened from the list goes back to it. The Planner's "See the watchlist" opens it beside the chat, and its card for the watchlist is titled "Software watchlist", with Open it.
- **Checked by, as the app's list says it.** While the watchlist is on, every software on it reads "checked by Software watchlist", FastAPI and React included. While it is paused, every one reads "not checked automatically". A software's page says Checked by "Software watchlist" (a link) or "Not checked automatically", with "last checked Mon 9:00". Its buttons are the app's: History, Remove from watchlist with Undo, and Ask the team for one GitHub can't find. "Watch for new releases" is gone. "Open the last check" opens the watchlist's Monday check, whose history says what OSV found.
- **Run now and More actions.** A workflow page has "More actions" last in its title row, with Run now while it is on, and Delete. Delete asks first, in the app's words, then goes to Workflows with "Deleted React release check." and Undo, which says "Put back.". Run now opens the run it starts. Its page leads with what was found, then the steps and the folded run history, and it joins Recent runs and the last run. A FastAPI run started while GitHub doesn't answer stops the same way.
- **Changing the watchlist from the chat**, as the app's edit card does. "Make the software watchlist run at 13:00" gets the change card, with "This changes when all 6 software on the watchlist are checked. Saving makes you the owner of this schedule. Its checks then count as your work, so you won't be able to approve them." Once saved: "Saved. Next run Monday, 13:00. You now own this schedule, so you can't approve its checks."
- **Practice systems** (ADR 0054, #372 and #376), in the app's words:
  - the set-up card says "Trying it on practice systems. Each case can take up to 2 minutes." while it builds, then "Tried 6 cases on practice systems: 6 passed.", each case, and "Turn on still runs the real test, which writes nothing.";
  - a drafted workflow's card shows the same result under In short, or "It will be tried on practice systems once every setting is filled." while a setting is missing;
  - a drafted workflow's page shows it while it is a Draft.
- **Drafted workflows on Home** say where they stand, as Workflows does, such as "Sent for approval at 9:05".
- **The Planner's cards in the app's words** (#353, #354, #356):
  - The release check card's Watch row reads "New releases of LangGraph", then the repository with "Found on GitHub" and Change, then "You run 0.2.60". Then reads "Create 1 Jira ticket", with no choice box.
  - Asking for a release check the person already has gets "You already have this one.": the workflow, "It already watches fastapi/fastapi, every day at 8:00.", and Set up another, which opens the card as "FastAPI release check 2", or Open it.
  - Any software, a package included, gets its own release check card. The package card is gone.
  - "Add Grafana to the watchlist" gets "Grafana is software, so it belongs on the Software watchlist, which checks the software on it for new releases.", where it is published, Version we run for a package, and Add Grafana or Never mind. Software already on the list gets "LangGraph is already on the Software watchlist." with its line and Open it.
  - "Add Kubernetes to the watchlist and check it every day" gets "Kubernetes isn't on your Software watchlist yet. The watchlist is a workflow that checks 6 software, every Monday at 9:00, and you asked for every day.", then "How should I add Kubernetes?" with "Add it, and check all 7 every day" and "Add it, keep Mondays".
  - "Can you check if React has a new release?" and "Check the latest version of LangGraph" get the version answer, not a card.
  - Add software on the watchlist's page hands "Add Grafana to the watchlist" to the Planner.
- **Jira at the rail's foot.** Teams, Jira, Settings and the person sit at the rail's foot. Jira opens the practice Jira, and shows only while no real Jira is set up, as the app has it. The sketch draws no Jira page, only its title and lead.
- **Four states** (ADR 0053, item 2, and #355). A workflow shows Needs you, On, Paused or Draft, on the board, the slim list, Workflows and its page. Needs you is only for the person who has something to do, the same rule as their Needs you list. Alice reads Needs you on a stopped run and "On · waiting for approval" while Bob decides. Bob reads Needs you while he can decide and "On · last run stopped" on a stop. A drafted workflow is a Draft, and Needs you for an Approver who may decide its set-up. The filter chips are All, Needs you, On, Paused and Draft. Run results (Stopped, Waiting for approval, Done, Declined) stay on runs, as before.
- **One Turn on** (ADR 0053, item 1, and #352). The set-up card's one button is Turn on. It runs the test, which writes nothing, and turns the workflow on if it passes, with no second button. How to start says "Press Turn on. I do a test run, which writes nothing, and turn it on if the test passes."

Already in the sketch, so unchanged: the Explain page's removal (#386), the run page that leads with the decision (#388), the set-up questions in their rows (#387), the Teams dialog, the build title and Change (#390), the approval words (#391), the Home heading "What can I help you with today?", Explain's plain sentence (#393), one Change button in the title row, with the When row's Change as a quiet text link, and the troubleshooter's white card with Retry under its answers (#396). The run page's boxed steps and folded history in #396 are the Portal's, and the light stage stays the target.

The 19 Nov and 22 Nov notes under "Since version 3" describe the package card, which this replaces.

New words, for the team lead to confirm:

- "The list", "with the last run", "Read versions", "Reads GitHub, Maven Central and npm" and "Create tickets".
- The watchlist's sentence: "Every Monday at 9:00, check each software on the list for a new release. If there is one, create an upgrade ticket in Jira project MOCK, after approval."
- On a run: "Today's run, just now", "Monday's run, 9:00", "Running now.", "Nothing new since the last check.", "Started by Alice with Run now.", "Found nothing new, so nothing was written.", "Version checker asked GitHub, Maven Central and npm for the newest version of 6 software." and "Couldn't read LangServe on GitHub: GitHub answered 404 Not Found.".
- In Recent runs: "Today, just now", "Mon, 9:00" and "Last Mon, 9:00".
- For the sketch only: "In the app, this page stays as it is today.".

Everything else added here is the app's own words: the state words, "Jira", "Practice Jira", More actions and the delete dialog, the software page, the practice systems lines, the edit card's note, and the Planner's answers.

## A run's page, decision first, 25 Nov 2026

The team lead chose this layout on 25 Nov 2026. A run's page and its side panel lead with the decision and fold the history.

- **Top line.** The workflow name and who ran it on the left, the status on the right in approval words: "Waiting for approval", "Approved by Bob", "Declined", "Stopped", "Done".
- **What was found.** One line built from the run's own facts, such as "FastAPI 0.121.0 is out (18 Nov).", never the agents' words.
- **What it wants to do.** "This run wants to create 1 Jira ticket in MOCK:", then the ticket as a small preview, its title and a one-line gist. "Show full text" opens the whole ticket exactly as it will be written.
- **Who decides.** "An Approver decides in the Portal (notice in Teams 9:01)." The person who started the run reads "You can't approve your own run." An Approver gets Approve, Decline and "Ask Alice" in the same block.
- **Run history (n steps).** Folded. Plain steps with their times: "Checked GitHub: found 0.121.0", "Drafted 1 Jira ticket", "Asked an Approver in Teams", "Bob approved", "Created MOCK-22". "Show agent messages" opens the agents' own words, for support.
- **Gone from this page.** "Summary by AI" and "Not checked". The AI's words live only under "Show agent messages".
- **A stopped run** keeps "What happened", "Affected", "Safe to retry" and Retry, so the folded history is "Run history", and the page never has two "What happened" headings.
- **A request opened from the chat** has the same shape in the side panel: the same found line, preview and decision, and no "Not checked".
- **A read that failed** says so in the steps ("Couldn't read Express on npm: npm couldn’t find that package."), named for its source (npm, Maven Central or GitHub) and its software. It never reads "no releases found".

New words, for the team lead to confirm: "Waiting for approval", "Approved by Bob", "Show full text", "Run history (3 steps)", "Show agent messages", "Hide agent messages", "An Approver decides in the Portal (notice in Teams 9:01).", "You can't approve your own run." and the found and wants lines above. Switch "New words" to Show to see them in place.

## Four fixes from the 25 Nov walk-through, 26 Nov 2026

- **Approval page.** The "Why you" line is gone. The person who started the run still reads "You can't approve your own run."
- **Teams practice drawer.** A "Teams" button in the rail's foot opens a dialog. It has a Close button with its word on it, closes on a click outside it, keeps focus inside and gives it back to the Teams button. A message that needs an approval shows Approve and Decline to an Approver who may decide it, and "Open in AI Workflow Builder" to everyone else.
- **Build panel title.** "Setting it up…" while it builds, "Set up. Version 1." when it is on. No title names n8n. The "Open in n8n" buttons stay.
- **Change on a workflow's page.** A secondary "Change" button, before Pause. It opens the Home chat with that workflow's edit card, which asks the day and the time with buttons and saves only on "Save change", as a saved draft reopens as its card.

New words, for the team lead to confirm: "Setting it up…", "Set up. Version 1.", "Change", "Close", "You approved this.", "You declined this." and "I couldn't open that workflow just now. Try Change again from its page."

## Mission control, light, 22 Nov 2026

The team lead chose this look on 22 Nov 2026 (ADR 0052). These are the Portal's style rules from now on. The earlier Calm look, on the branch `docs/sketch-calm-look`, was not merged.

### Layout

- **The rail** is dark navy and 92 px wide. It holds Home and Workflows, then Teams, Jira, Settings and the person at its foot (ADR 0052, amended 27 Nov 2026). The top bar is gone. Home's count is the Needs you count, red while anything needs the person. Workflows shows a quiet total. Jira shows only while no real Jira is set up. In a window 860 px wide or narrower the rail is a bar across the top.
- **Home, before a question**, is a board. It has a centred greeting and heading, the Planner's box with the Visor bot in it, three chips, then Needs you, then the person's workflows as tiles. Needs you shows as bright tiles in Do now and Set up, each with one button. When nothing needs the person, one line says so, with the next run. Each workflow tile shows its state, its next run and its last run as a small line of steps. The last tile points back to the box.
- **Home, after a question**, is a chat. The thread fills the left column, with "‹ Home" at its top and the box docked at its foot with the chips under it. A slim list docks on the right: the Needs you count, which opens Needs you beside the chat, then each workflow's name with its state mark, and See all. The full tiles stay on Home's board. "‹ Home", or Home in the rail, goes back to the board. The chat is kept, and typing in the box carries it on.
- **Narrower windows.** When the app is under 1080 px wide, the slim list gives way to the pinned line at the top of the chat.
- **The side panel** still shows what is opened from a card in the chat, beside the chat, in the slim list's place. Close brings the list back. More details opens the full page.
- **Full pages** open from the rail, a tile, or the side panel, with a back link at the top that names where it goes.
- **Workflows** is a title with filter chips, then Needs you, then one table: state, workflow, last run as steps, when and next run.
- **A workflow page** has its title, state and actions on top, then When, Who approves and Next run, then its steps as a light diagram with today's run on it, then Recent runs and Versions side by side.
- **A run's full page** is the light stage, with a side card for Now, what will be written, and the timed log. When the app is under 1240 px wide, the side card moves under the stage. The side panel stays a summary with the small run line.
- **The Software watchlist** is a workflow with no rail tab (#361). Its workflow page has The list: Add software by name, filter chips, then one list, problems first.
- **Settings** opens on Connections: one tile per system, with what uses it and Check now. The other tabs stay as the app has them.

### Tokens

- **Type.** Atkinson Hyperlegible Next only, in six sizes: 36 for the Home heading, 26 for page titles and the gate's timer, 18 for section heads, tile names and the Planner's lead line, 16 for body text, 14 for labels and buttons, and 13 for counts, the stage's key and the labels on a small step line. Weights 400, 600 and 700, with tabular numbers.
- **Neutrals.** Text is `#0f1a2b`, secondary text `#475569` and `#5d6a7e`, page `#f1f4f8`, surfaces `#ffffff`, lines `#dbe1ea` and `#c2cad7`. The main button is ink. Focus is a 3 px ink ring, white on the rail.
- **Status has one meaning per colour, always with a word and an icon.** Green `#1e9e58` is fine (On, Done, Working, Up to date), amber `#f0a21b` means a person needs to act (its text `#7a4500`, its lines on the stage `#c27803`), red `#e2483c` is stopped (its text `#b0261c`), blue `#3e6ff6` is at work right now, and grey `#5d6a7e` is paused, draft, declined or not reached.
- **Identity is never a status.** The faces keep today's agent colours. Violet `#7b5cff` marks the AI's hand-off lines and the agents' talk on the stage. The logo uses NCS blue, darkened to `#0b78a8` so its letters keep 4.5:1.
- **The stage** is a `#fbfcfe` card with a `#dfe5ee` dot grid. A done line is `#5d6a7e`, and a not-reached line is `#7d8899` and dashed.
- **Shape.** Radius 8, 12 and 16, soft shadows instead of borders, buttons 38 and 32 px high.

### Components

- **One pill** shows every state, as an icon and a word on a tint.
- **The small step line** draws a workflow's steps as circles, coloured by the last run. A step that was not reached is dashed.
- **The Needs you tile** has a coloured edge, a mark, what waits, and one button such as "Open the run" or "Review and decide".
- **The workflow tile** is on the board only. Beside the chat a workflow is one row, a state mark and its name. The mark's shape says the state as well as its colour: a filled dot for On, a clock for a wait, a cross for a stop, and a ring for paused or draft. Its word shows on hover and is read out.
- **The flow diagram** on a workflow page draws a box per step, under "Steps · last run", with a short note under a stop or a wait.
- **The light stage** has the tries, the Planner at the top, the agents' talk as bubbles, the steps with the agents' faces on them, the gate with Bob's initial and a timer while it waits, a red line to the system that failed, and the AI troubleshooter's card under a stop.
- **Faces** are today's Visor bot for the Planner and today's Orbs for the other agents. The Version checker is teal with a magnifier, the AI troubleshooter violet with a wrench. On the stage a face keeps its state: the Planner looks up with an amber clock while it waits, a done step smiles with a tick, and a stopped one frowns with a red mark.
- **Filter chips** with a dot and a count, the table, the connection tile, and one tab bar.

### Motion

- **Every movement has a purpose.** It shows a hand-off, a wait or a change, never decoration.
- **The stage plays once when it opens,** in about five seconds: a token rides each hand-off and the line fills behind it, each step has a ring that turns while it works and closes green when done, and each agent's words rise in. Replay plays it again. The "Less words" section above lists each movement.
- **What repeats is what is happening now.** A step at work turns its ring and flows arrows into it. The waiting gate flows slower amber arrows and pulses its ring every 2.2 s, and the timer counts up. A finished run holds still. A stop shakes once, then holds red and still. When the run moves on, only what changed moves.
- **Elsewhere, motion shows work and waits.** The thinking dots and the faces move while an agent works, dashes flow into a step at work, and a waiting step pulses. New cards rise in with a short fade. Buttons press to 0.96. The Visor bot on Home breathes twice, then holds still.
- **Reduced motion** stops every animation, and the final state shows at once. The token moves with `transform: scale()` and never the `scale` property, which would drag it off its line.

### Checks it keeps

Text is 4.5:1 or more, every focus stop shows a ring, nothing moves with reduced motion, the chat and its box work at 200% zoom, and nothing scrolls sideways from 800 px to 1920 px wide.

### New words

Approved by the team lead, 22 Nov 2026.

Switch "New words" to Show to see each one in place. Each is listed once, under the first screen that shows it.

- **The rail and Home.** "Home" (the rail's Chat, and the back link "‹ Home"), "Your workflows", "See all on Workflows", "See all", "Describe a new task in the box above", and the next run under "Next run" when nothing needs the person, such as "FastAPI release check, tomorrow, 8:00".
- **Workflows.** "All" on the filter chips, and the column "State".
- **A workflow page.** "with today’s 8:00 run" after Steps, and the key's "Stopped here" and "Not reached".
- **A run's page.** "Replay", "Tries", "Try 1 · 8:00", "Try 2 · 9:01", "GitHub, no answer", the steps' "Started 8:00", "Retried 9:01" and "Found 0.121.0", the key's "At work", "Waits for a person" and "Not reached yet", the bubble heads such as "Planner → Version checker" and "Bob → Planner", and two bubble lines: "Check FastAPI on GitHub for a new release." and "Asked for approval of 1 Jira ticket."
- **The Software watchlist.** The page title "Software watchlist" (the glossary's name for it), "Add software", the example "Grafana", and "Find it".
- **Settings.** The page is new to the sketch, so every word on it is marked. Most come from the Portal's Connections tab: the tabs "Connections", "People and permissions", "AI model" and "How it works", "A check only reads, so it never changes anything.", "Checked today, 8:02", "Practice copy", "Working", "Not set up", "What uses it", "Check now", and the uses "Read Jira tickets", "Create a Jira ticket after approval", "Check software for new releases on GitHub" and "Ask Approvers for approval in Teams". New in this look: "3 of 4 working.", "Never checked", "What would use it", "Read the Confluence pages the team allows" and "Ask whoever set up the platform to connect Confluence.". For the sketch only: "In the app, this tab stays as it is today."

## Approval words, 25 Nov 2026

The team lead's rule: "yes" is never a noun in anything a person sees. A run "Waits for approval", a write happens "After approval", a person "Needs your approval", "Bob approved.", and the gate block for a new workflow is "Ask an Approver". Workflows already in n8n keep "Ask for a yes", and the platform knows the block by its type, so both names work. Home's heading for an Operator is "What can I help you with today?".

## Since version 3

- 15 Nov 2026, ADR 0025's first part: a software can be published on GitHub, Maven Central or npm. Log4j core is now its Maven Central package, and Express is a known npm package. The Watch answer, the Source fact and the check's sentence name the source. The security can't says known vulnerabilities are looked up only for the Maven Central and npm packages on the watchlist.
- 19 Nov 2026: a release check of its own reads GitHub only, so asking to watch or check a Maven Central or npm package answers that the Software watchlist checks it, with Add to the watchlist or Open it, and builds no workflow. A package's watchlist row says it is checked by the Software watchlist.
- 22 Nov 2026: the package card asks for the version we run, optional, since known vulnerabilities are looked up only in a version someone gave; without one it says they aren't. A package's page has a Known vulnerabilities row: Open the last check, whose run says how many there are and names the worst, while an upgrade ticket lists each one; or, for a version nobody gave, that they aren't looked up. Its Checked by says the Software watchlist.
- 25 Nov 2026: the Explain page is gone, as the team lead asked. No row of Workflows, workflow page, version or side panel has Explain, an old Explain address opens the workflow's page, and a version that needs a fix says what to fix on its banner, in the safety checker's words. The draft card has no See the report: See them lists its flags. "Explain the FastAPI release check" still answers in the chat.
- 25 Nov 2026: a version no check has looked up yet, as one just added, says "Not looked up yet. The next check looks them up in this version." with no Open the last check, so the link never leads to a run without them.
- 26 Nov 2026: "Explain the FastAPI release check" answers in the chat with the sentence the workflow's page shows and Open the workflow, and no report. Code reads the request and builds the answer, with no model call. A name that matches none of the person's workflows, or several, is answered as before.

## Where the sketch is silent

The Jira page, sign-in, and the Settings tabs other than Connections keep what the app has today. The Teams drawer is drawn since 26 Nov 2026.

The workflow drafter screens don't yet show these parts of ADR 0051's first build step:

- the sender's note on each flag;
- the Teams card for a set-up approval;
- adding a write key in Settings.

The "Draft it as an n8n workflow" button is gone. The Planner now picks how to build a workflow, and the quiet "Build it with any n8n block" link on the card is drawn in `docs/design/simple-flow/prototype.html` (ADR 0053, item 5).

## Decisions for the workflow drafter screens

The team lead reviewed the drafter screens (ADR 0051) and the thumbs (ADR 0050) on 16 Nov 2026 and chose these. Build them as written.

1. **The report is a summary that opens.** In short comes first, then one row per section with a short gist, such as "3 for an Approver · 6 fixed for you · 6 passed". A row opens on a click, and Settings opens by itself while anything is still needed. Since 26 Nov 2026 no screen shows the whole report: the Explain page is gone, and the chat's Explain answer is the workflow's sentence. We also considered one page with every section open. It was easy to read once, but in a chat card it ran to several screens.
2. **A reason takes the place of a button that can't work yet, never a disabled button** (principle 9). A drafted workflow's Turn on shows "Answer 2 questions first", Approve shows "Accept 2 more flags first", the Planner's set-up card shows "Answer 1 question first", and a change card shows the same until its question is answered.
3. **Declining a set-up approval needs a reason,** picked from a short list, as ADR 0051 says. Declining a run keeps its optional reason, as before.
4. **The channel question uses Slack.** n8n's Microsoft Teams block can't run, because it posts only with a person's own sign-in (ADR 0051, section 2), and the ADR's examples use Slack.
5. **The draft card shows the workflow on the sketch's small step line,** not on an n8n canvas. "Start from the Portal" is a second trigger, so it appears only in the report's Step by step.
6. **A guess shows "I guessed" and Change,** as ADR 0051's settings table says, in place of principle 4's "Filled in by me".
7. **A key that the person asked an Operator for waits, and the next question comes up.** When only that key is left, the card says "Waiting for an Operator to add a key".
8. **A change asked for in the chat, or Done in n8n, makes a new revision card.** The older card settles into one line, so only the newest card asks anything. A new revision cancels a set-up approval that is still waiting.
9. **The optional reason under a thumbs down goes in the Langfuse score's comment,** masked as ADR 0050 masks traces. ADR 0050 itself writes only the rating. The drafter's own cards have no thumbs, because drafts have their own review queue (ADR 0051, section 10).
10. **Two new state words:** "Drafting" while the drafter works, and "In n8n" while a draft is open in the person's own n8n space. A sent draft is "Waiting for approval" on its card, and an approved one is a "Draft" on Workflows until someone turns it on. Since 23 Nov 2026 (ADR 0053), Workflows, Home and the page show four states: a drafted workflow is a Draft there, and Needs you for an Approver who may decide it.
11. **In the sketch, Dan approves first and Bob second,** because "View as" has no second Approver. If Bob approves first, the card says "You approved it. A second Approver decides next."
12. **"What I can do" lists drafting and Explain,** because the sketch shows them working. In the Portal they stay Planned until their pull requests land (ADR 0051).
13. **The set-up approval shows what the Approver decides on:** In short, the line about the steps that won't ask for approval on each run, the flags to tick, what it reads, writes and posts, who approves each write, its settings (the key for each write block among them, and every guess marked as guessed), and the safety checks, as Fixed for you and Passed. All of it is in view. Since 25 Nov 2026 there is no More details, and the steps and Approval rows of the report are not on it.
14. **The approval step line says who approves and where.** When Set up adds the approval step, the chat says "I added an approval step. Before each ticket is made, an Approver must approve it in the Portal." (the team lead's choice of 25 Nov 2026, in the Portal since #439), with the write's own noun for other writes, such as "each page update", or "each change".
15. **The Planner's set-up card shows every open question at once, in its own row, answered with buttons** (the team lead's design of 25 Nov 2026). Above the card the Planner says "Here's what I understood. Pick the 3 missing parts." ("Pick the missing part." for one). When asks "How often?" with Every day, Every weekday, Every week and Only when I run it, and on the same row "At what time?" with 8:00, 9:00, 13:00, 17:00 and Another time. The time is never guessed, and Only when I run it has no time. Then asks "Create 1 Jira ticket in which project?" with the platform's Jira projects as buttons (MOCK on the local stack) and Another project, which opens a small key box with the existing check, and says under it "Each ticket needs an Approver’s approval in Teams." The free-text Then box is gone from this path. The Watch row never asks the person to look up a repository: the software finder fills it only with exactly one match from its reviewed list (tick, the repository, "Found on GitHub" and Change), offers every other answer as buttons with what each is, its stars and, for a search result, "found by searching GitHub" (a search result is never picked for the person, even alone), or, when it knows none, shows only "Another repository" (the prototype's Repository finder control draws one match, several, none, looking, slow, can't reach GitHub, not checked and not an Operator, each in its own words) with "The public repository to watch, as owner/name." Picking a button ticks its row at once and moves the keyboard on. The footer reads "Pick 2 more to finish" beside Never mind, and Turn on shows when nothing is left. It runs the test and turns the workflow on if it passes (ADR 0053, item 1). Change on a filled row puts that row's buttons back.

## The n8n login line

Under every Open in n8n button the sketch says `Opens in n8n as {login}.`, with a made-up email. The Portal and n8n sign in separately, and Open in n8n moves the workflow into the n8n space of one account, so only that account can see it. The line names it. It shows nothing while the platform does not know the login. The sketch's Edit in n8n flow for a draft has no Open n8n button, and the Portal's has the same line under it.

## What it replaces

Prototype version 4 in `docs/design/ai-native-redesign/`, with its spec and build plan, is kept only as a record. So is version 3 of the earlier prototype in `docs/design/portal-routines/`.

## What still holds

- The product safety rules in `AGENTS.md`.
- The principles in `docs/design/ai-native-principles.md`.

Where following the sketch literally would break one of them, the rule wins, and the pull request says why.

## The sandbox n8n, 3 Dec 2026 (ADR 0058)

Two sketch switches above the window, "Sandbox" and "Changed outside", show the states. New words are marked as usual.

- **Draft card.** One line under In short says where the draft stands in the sandbox: building, built, refused (with n8n's words, after one fix), or no answer with Try again. "Edit in the sandbox" replaces Edit in n8n and shows only when it is built. With "None here" nothing about the sandbox shows, and no n8n button.
- **Workflow page.** "Make a sandbox copy to change" replaces Open in n8n, with "The live version keeps running until an Approver says yes." The editor is the sandbox, and its button is Send for approval. Pause stays.
- **Approval of a change.** A page that leads with What changed, then the checks. Play "Bob approves a change".
- **Changed outside the platform.** The workflow reads Paused, with a banner that says what changed. Its main action is "Put back the approved version", which makes n8n run the version an Approver approved again, with no new version. The workflow is then on again, or stays paused if an Operator had paused it. Where there is a sandbox, "Make a sandbox copy to change" is the second action. An Approver sees no button, only "An Operator can put back the approved version." Resume is not shown.

New words for the drift banner, for the team lead to confirm: "Put back the approved version", "Put back the approved version, or change it through the sandbox.", "Put back the approved version to undo the change.", "An Operator can put back the approved version.", and the message after it, "Version 4 is back as approved. It’s on again." or "… It stays paused."

## Discard a drafted workflow, 3 Dec 2026

A drafted workflow that isn't set up has Discard, last among its card's buttons, for the Operator who drafted it (principle 9). It asks first, in the same way as Stop editing: "Discard this draft? You can’t get it back.", or, while it waits for approval, "Discard this draft? Its waiting approval is withdrawn, and you can’t get it back.", with "Keep the draft" and "Yes, discard it". Discarding withdraws an approval that still waits, removes the sandbox copy, and takes the draft off Workflows and Home. The record stays, with who discarded it and when. The card then reads "Discarded. Nothing was set up."

The approval page reads "Withdrawn" with "Withdrawn, because the draft was discarded. Nothing was set up.", and has no Approve. The Teams card reads "Withdrawn before an answer". Discard isn't offered while the draft is drafting, open in the sandbox (Stop editing comes first), approved or set up.

New words for the team lead to confirm: "Discard", "Discard this draft? You can’t get it back.", "Discard this draft? Its waiting approval is withdrawn, and you can’t get it back.", "Yes, discard it", "Discarded. Nothing was set up.", "Withdrawn", "Withdrawn, because the draft was discarded. Nothing was set up." and "Withdrawn before an answer". "Keep the draft" is the words of a saved card's Discard.

## Systems, team defaults, picks and checks, 3 Dec 2026, round 2 (designed, not built)

Status: **designed, not built** (principle 5). None of these screens exists in the Portal. Each shows in the sketch only, and the app must not claim any of it until it ships.

An n8n block needs a system it can reach, and a few choices and IDs that are hard to find. These screens take that work off the person. One sketch switch above the window, "Test connection" (Passes or Fails), plays the test result. Round 1 had two options for where setup starts, and a "Carol, Admin" demo person. Both are gone.

**The page's name is "Systems".** "Tools" already means one thing an agent can do in the GLOSSARY, so it would clash. "System" is how the GLOSSARY and AGENTS.md already speak of Jira, GitLab and Teams ("another system"). The button reads "Add a system".

- **One page for any system n8n can connect to.** n8n describes, for each system, the fields its connection needs, so the form is drawn from that description and never designed per system. Settings, Systems lists every system that is added, with "Add a system" above it. The picker shows 21 real n8n systems, with a search box. Ones already added read "Added" and can't be picked again.
- **The flow.** Add a system, find one, the form appears, fill it in, Test connection, Done. The key is never shown back.
  - Jira asks for an address, an email and an API token.
  - GitLab asks for a server address and an access token.
  - Microsoft Teams has no fields, only "Sign in with Microsoft".
  - Other systems ask for what n8n says they need, for example Slack a bot token, Postgres a host, database, user name and password.
- **One flow, two doors.** Settings keeps the full list. The chat opens the same form as a card when a draft needs a system that isn't added: "Slack isn’t added yet, so I can’t check #eng-housekeeping." with "Add Slack". Both end the same way, and the draft's checks update at once.
- **No Admin.** The product has two roles, Operator and Approver. Any Operator adds, updates or fixes a system. Each row says who did it, for example "Added by Carol, today 10:02", and "Updated by Alice, today 10:07" after a change. Bob, Approver, only reads.
- **What workflows can do with it.** Each row says so in plain words, in two groups: Reads (for example "Read Zendesk tickets") and Changes (for example "Update a ticket", or "Post a list in a Slack channel"). Since ADR 0061, nothing there mentions an approval on each run, and nothing is listed as one workflows can’t use.
- **Limits relaxed.** Adding or updating a system, changing team defaults and picking places need no approval, and the sketch has no approval wording there. Since ADR 0061, the only approval is at Deploy to live.
- **Team defaults** (kept from round 1). A second tab in Settings holds the Jira project, the Teams channel, the time zone and who approves. Each is chosen from chips, or set to "Ask each time". The draft card shows them in one "Defaults" row as grey guesses with a change. A run time is never guessed. Operators change them.
- **Pick instead of type** (kept). A question about a place shows chips with names from the real system, and "Paste a link". A pasted link becomes the named choice, such as "Confluence page: Release notes", marked "From your link". A link that names nothing the system holds is refused in words.
- **Checks before sending** (kept). One line per check against the real systems. A system that isn't added or isn't working reads "Slack isn’t added yet, so I can’t check #eng-housekeeping." with "Add Slack" or "Fix Confluence". Send shows only when every check passes, and until then the footer says "Fix 1 check first".

Where to click:

1. Settings, then the Systems tab. Press "Add a system", type "zen", pick Zendesk, fill the three fields, Test connection, Done. Set "Test connection" to Fails, then press "Fix Confluence" to see the failure.
2. The three example forms: press "Renew Jira" (address, email, API token), "Update GitLab" (server address, access token) and "Update" on Microsoft Teams (Sign in with Microsoft). Each opens the same form inside its row.
3. In the chat, type the "Close stale GitLab issues" request from the Draft a workflow task, answer the two questions, and press "Add Slack" in the checks.
4. As Bob, Approver, Settings, Systems is read only. Team defaults is the second tab.
5. For picks and checks, ask for "Remove leavers from GitLab", answer the time, then use "Paste a link" on the page question.

Other changes made while here (round 1, still true):

- The draft card's footer words match the Portal: "Answer 1 question first", or "Answer this question, then N more".
- The "Draft a workflow" task starts with Slack added, so it still plays end to end.
- The Jira key page no longer says "Ask the admin". It says any Operator can renew it, and its button opens "Renew Jira" in Settings, Systems.
- The line "An admin can add it in Settings" about n8n access is gone.

Open questions for the team lead:

- The key row on a draft still says "An Operator adds them in Settings." That is a write key for a block. Does it join Systems?
- Should "Paste a link" cover Slack? A Slack link holds an ID, not a name, so the sketch leaves it out.
- The Teams channel for approvals is a new question on the stale-issues draft. Does an approval go to a channel, or to each Approver?
- "Not labelled yet" is one reason for every unlabelled action. Does the platform know a better reason for each?
- The sketch fills the fields from n8n's own description. In the app, who checks that n8n's description is right for a system the team hasn't tried?

New words for the team lead to confirm (switch "New words" to Show to see them in place): Systems, Add a system, Find a system, "Pick the one you want workflows to use. n8n tells us what it needs.", Added, Pick another system, "Fill in what Jira needs", "n8n says Jira needs 3 things.", "Sign in with Microsoft", "Sign in with Microsoft first", "Fill in Address first", Test connection, Update, Renew, "Added by Carol, today 10:02.", "Updated by Alice, today 10:07.", Reads, Posts messages, "Changes data, each change asked to an Approver first", Not available yet, "Not labelled yet, so workflows can’t use it.", "Any Operator can add, update or fix a system.", "Operators add, update and fix systems.", "Nothing called “x” in n8n’s list.", "isn’t added yet", Add Slack, Fix Confluence, Team defaults, Defaults, "Filled in from your team’s defaults. Change any of them.", Paste a link, Use link, From your link, Checks before sending, "Pick one of these.", "Fix N checks first".

## Deploy to live and the approval switch, 3 Dec 2026

Status: **accepted, not built** (ADR 0061, accepted 3 Dec 2026). Where it differs from an earlier section of this README, this section wins. The two answers of the team lead are drawn (4 Dec 2026, DG0): the block is named "Ask an Approver", and the Planner's set-up card goes through Deploy to live in place of Turn on. Where an earlier section says Turn on for a new workflow, or "Ask for approval", read this section.

The decision: Operators build any workflow, with the AI's help. The one approval is when a version goes from the sandbox n8n to the platform's n8n, and a switch in Settings can turn it off.

- **Draft card.** The main action is "Deploy to live". While approval is on, it goes to an Approver who didn't make it, and the card says "Waiting for an Approver. You can’t approve your own draft." While it is off, the card says "Approval is off, so it goes live as soon as you deploy it.", and pressing it puts the draft live at once. Either way, Deploy to live runs the real test, which writes nothing, and turns the workflow on if the test passes.
- **What looks risky.** The checker's findings are plain notes, "3 things look risky." with See them. Nothing needs a tick or a reason, and nothing blocks. "Accept 2 more flags first" is gone (decision 2 of the drafter screens), and so is the second Approver at deploy (decision 11).
- **The Approver's page,** "Deploy to live, from Alice’s draft", leads with In short, then What it reads and changes, then What looks risky, with one line on whether anything waits for an Approver on each run. Then Decline and "Approve and deploy". Settings and "What the platform added and checked" sit under the decision. This replaces decision 13's list of flags to tick.

### The Approver's page, redrawn 6 Dec 2026 (W16a)

The order and headings here are replaced by "The Approver's page in three rows" below (I2, 7 Dec 2026).

The team lead called the first page ugly. New order: the title and pill; a warning when a system the workflow posts to or changes isn't connected ("Slack isn’t connected, so it won’t post anything yet.", Teams in the app), which also counts as a risk; In short in plain words with no grey chips; one line "Practice run: all 6 cases passed" with See cases (a failed case shows the line plainly and opens the list); "Deploy to live still runs the real test, which writes nothing."; What looks risky with the one line on whether a run waits for an Approver; then Decline and "Approve and deploy"; then one folded "Details" with What it reads and changes, Settings and What the platform added and checked. No service address, account or key renewal shows. The six practice cases have plain names everywhere: Normal run, Nothing new to report, Source can’t be found, Source too slow, An Approver says no, Unusual data.

Where to click: play "Bob approves a draft" for the page, and "Bob opens a draft, Slack not added" for the warning.

New words for the team lead to confirm: "Slack isn’t connected, so it won’t post anything yet.", "Practice run: all 6 cases passed", "See cases", "Details", "Posts nothing yet", and the six case names above.
- **The Teams card** leads with the same facts: "Deploy to live: Close stale GitLab issues, from Alice’s draft.", "Reads GitLab. Changes GitLab, Jira and Slack.", and Looks risky with each note. Its one button, for everyone, is "Open in AI Workflow Builder" (ADR 0075).
- **Settings, Approval.** A new tab with one switch, "Approve each deploy to live", on by default. Only an Approver sees the switch. An Operator sees its state and "Only an Approver can change this." Turning it off asks first, with "Keep it on" and "Yes, turn it off". Every flip is in "Changes to this setting" with who and when.
- **The banner.** While approval is off, a quiet line across the top of every screen says "Approval is off. Workflows go live without an Approver. Bob turned it off today 10:12." An Approver also gets "Change it in Settings".
- **Systems rows** say what workflows can read and change, in two groups, Reads and Changes, as the section above now says.
- **The sandbox editor** shows every block as usable, HTTP Request and Code included, and its button is "Deploy to live". A change to a live workflow goes through the same approval, led by What changed and What looks risky. Removing "Ask an Approver" is a risk note, not "Writes refused", and the "can’t write without approval" banner and Needs you row are gone.
- **The access review's approval step.** Play "Access review". Alice's words ask for 2 Approvers, so the draft has the step "Ask 2 Approvers", marked "From your words". It is our Ask an Approver block, set to 2 Approvers, which an Operator chooses and the platform never adds. "Remove the step" takes it out, the checker notes "Removes access with no approval on each run", and "Put it back" undoes that.
- **The Planner's set-up card.** Play "Ask in my words". After the Planner builds it and tries it on practice systems, the card's one button is "Deploy to live". Its last line is the waiting line ("Waiting for an Approver. You can’t approve your own draft.") once pressed, or the approval-off line ("Approval is off, so it goes live as soon as you deploy it.") with approval off, where one press runs the real test and turns it on. For each write the card has an "Approval step" row with "Ask an Approver", "Remove the step" and "Put it back". While the step is removed, the card notes "Creates each ticket with no approval on each run".
- **The Teams deploy card** has "Open in AI Workflow Builder" only, in the practice drawer and in the channel. An Approver decides on the page (ADR 0075).
- **Typing "turn approval off"** in the chat gets "Only an Approver can change this in Settings, Approval." The switch is not in the chat. Bob, an Approver, also gets the requests waiting for him under it, to open and decide one by one, as "approve it for me" gives him (team lead, 11 Dec).
- **What doesn't change in the sketch.** The FastAPI release check keeps its Ask an Approver step, so the run stage, Bob declines and the Teams run card stay as they were. Fix it for me isn't redrawn: under ADR 0061 a fix also goes live through Deploy to live and follows the switch.

Where to click:

1. Play "Draft a workflow", then "Bob approves a draft". Open the Teams drawer as Bob before approving to see the Teams card.
2. Play "Bob turns approval off", or set "Approval switch" to Off. Then switch "View as" to Alice and play "Draft a workflow": it goes live at once, and its deploy log says approval was off.
3. Settings, Approval as Alice (read only) and as Bob (the switch and its confirm).
4. Settings, Systems for the Reads and Changes rows.
5. Play "Access review", then press "Remove the step" and "Put it back".
6. Play "Change in the sandbox" for the editor, then "Bob approves a change".
7. Play "Ask in my words" for the set-up card's Deploy to live and its Approval step row. Press "Remove the step", then "Put it back". Press "Deploy to live" for the waiting line, and set "Approval switch" to Off first to see it go live in one press.
8. Play "Bob approves a set-up", which opens Bob's Teams drawer on Alice's set-up card. Its one button opens the card in the app, where Bob approves it.
9. Type "turn approval off" in the chat.

New words, for the team lead to confirm (switch "New words" to Show to see them in place): "Deploy to live", "Approve and deploy", "Approval" (the tab), "Approve each deploy to live", "While it is on, an Approver who didn’t make a workflow checks what it reads, what it changes and what looks risky, then approves it before it goes live. While it is off, a workflow goes live as soon as an Operator deploys it.", "Only an Approver can change this.", "Only Approvers can change this.", "Turn approval off?", "Workflows then go live as soon as an Operator deploys them, and nobody else looks first. The log keeps your name, and everyone sees a banner while it is off.", "Keep it on", "Yes, turn it off", "Runs don’t wait for anyone, unless a workflow has its own approval step. This switch never turns those steps off.", "Changes to this setting", "Turned off", "Turned on", "Since the platform was set up.", "Approval is off. Workflows go live without an Approver.", "Change it in Settings", "Approval is off, so it goes live as soon as you deploy it.", "Approved by Bob, and deployed to live", "Deployed to live with approval off", "The test run passed, so it’s on.", "Nothing went live.", "3 things look risky.", "What looks risky", "Nothing looks risky.", "What it reads and changes", "Reads", "Changes", "Deploy to live, from Alice’s draft", "This needs your approval to go live.", "What the platform added and checked", "You asked for it and deployed it.", "Deploy log", "Not asked. Approval was off", "Risk notes at deploy", "It runs only after it goes live.", "Approval on each run", "Nothing waits for an Approver on each run.", "Approval step", "Remove the step", "Put it back", "Ask an Approver" (the block, in its line, palette and inspector), "Set it up", "It waits for an Approver on each run, before each ticket is made.", "None. You removed it, so nothing waits for an Approver on each run.", "There is no approval step, so nothing waits for an Approver on each run.", "Chat · AI Workflow Builder · signed in as Bob", "Only an Approver can change this in Settings, Approval.", "Alice set this up. It needs your approval to go live.", "Approved by Bob, and deployed to live" on the set-up card, the Teams chat and channel cards, and "Bob approves a set-up" (a Play button, for the sketch only), "Deploy to live still runs the real test, which writes nothing.", "Looks risky", "Deployed to live", "Not deployed", "Every n8n block works here, HTTP Request and Code included.", "The live version keeps running until you deploy the copy.", "Deploy to live, a change from Alice’s sandbox copy", "Creates each ticket with no approval on each run", "Without “Ask an Approver”, nobody sees a ticket before it is made.", "You made it and deployed it.", and the decline reason "Too risky as it is".

Gone from the sketch: "Send for approval", "Flags to accept", "Tick each one, and say why you accept it.", "Accept N more flags first", "1 of 2 approved, waiting for a second Approver", "Second Approver", "Posts messages", "Changes data, each change asked to an Approver first", "Not available yet", "Not labelled yet, so workflows can’t use it.", "Writes refused: there’s no approval step before the ticket.", "can’t write without approval" and "n8n’s own app, HTTP and Code blocks are off."

Open questions for the team lead, besides ADR 0061's own:

- Answered on 17 Dec 2026: in the practice drawer, a run's card keeps Approve and Decline, because the drawer is our own app, and a deploy's card has only the link (ADR 0075). Nobody decides in real Teams (ADR 0077, rejected).
- "Put back the approved version" reads wrong for a version deployed while approval was off. "Put back the deployed version"?
- Should turning approval off need a second Approver to confirm, as a new Approver does today?

## Four sections the app now has, 4 Dec 2026 (DG15b)

Status: **built or being built**. Where it differs from an earlier section of this README, this section wins. Words come from the Portal source where it exists, and from the plan (`DEPLOY-GATE-PLAN.md`) where it does not yet.

### Discard a fix nobody has decided on

On the run's AI troubleshooter card, an Operator has Discard, last among the fix's buttons, while the fix is ready (waiting with no decision) or handed back. It asks first, as a drafted workflow's Discard does: "Discard this fix? You can’t get it back.", or while it waits for approval "Discard this fix? Its waiting approval is withdrawn, and you can’t get it back.", with "Keep the fix" and "Yes, discard it". The record keeps who: "Discarded by Alice. Nothing changed." The fix's approval page reads "Discarded" with "Withdrawn, because the fix was discarded. Nothing changed." and no Approve, and the fix leaves Bob's Needs you. An Approver who isn't an Operator has no Discard. Discard isn't offered while the fix is drafting, approved, testing, on, failed or declined.

Where to click: set "Why it stopped" to "A field moved", open the run as Alice, press "Fix it for me", then "Discard". Set "Fix it for me" to "Handed back" first to see it on a handed-back fix. To see the withdrawn approval, press "Review the fix" as Bob before Alice discards.

Open point: after a discard the sketch offers "Fix it for me" again, as it does after a decline. The plan does not say.

New words for the team lead to confirm: "Discard", "Discard this fix? You can’t get it back.", "Discard this fix? Its waiting approval is withdrawn, and you can’t get it back.", "Keep the fix", "Yes, discard it", "Discarded by Alice. Nothing changed.", "Alice discarded the fix. Nothing changed." (the log line), "Discarded" (the pill) and "Withdrawn, because the fix was discarded. Nothing changed."

### Settings, Systems shows Jira twice (DG13)

Two cards. "Jira" is Jira's System key, where our reads and n8n's Jira block go. It keeps Update, Renew and Check now, and says "Workflows read whatever this key can read, for anyone who builds them. Use a key that sees only what the team should read." (the Portal's words, from the system catalogue). Its key changes nothing, so its Changes row says "None with this key. See Jira, for approved changes." "Jira, for approved changes" is the account our Make the approved changes block writes with. It names its address and account, as the deploy record does, and lists what that block changes there. It is set in the platform's settings, so it has no form, no Update and no status. Everyone sees both, and an Operator can change only the first.

Where to click: Settings, Systems, as Alice and as Bob.

Open points: the sketch's canvas still names the block "Make approved changes", and the brief says "Make the approved changes". Which one? The Portal leaves out "after an Approver says yes", since with approval off a workflow with no Ask an Approver step writes with no yes.

New words for the team lead to confirm: "System key. Our reads and n8n’s Jira block go here.", "Jira, for approved changes", "Set in the platform’s settings, not here.", "The account our Make the approved changes block writes with." and "None with this key. See Jira, for approved changes." The "Workflows read whatever…" sentence is the Portal's.

### Deploy to live again, after a system changed (DG9)

When a system a deployed version names changes address or account, the sweep turns the workflow off, and the workflow page says "Jira’s address or account changed. Deploy to live again to turn it back on." Under it, each system that changed is one line: "Jira: https://acme.atlassian.net as ops@acme.test, now https://acme-new.atlassian.net as ops@acme.test". An Operator has the button "Deploy to live again". It moves nothing: the same version goes live with today's places.

- **Approval on.** The press shows "Waiting for an Approver. You can’t approve your own deploy." A Bob who is not a party gets a Needs you row and opens its page, titled "Deploy to live again, after a system changed". The page leads with What changed (the same lines), then "The workflow itself didn’t change.", then What it reads and changes, What looks risky, "What the platform checked" and "Approve and deploy". Decline keeps the workflow off and gives the Operator the button again.
- **Approval off.** The press shows "It’s being deployed to live now." Then the real test run, which writes nothing, and "Deployed to live with approval off. The test run passed, so it’s on." After an approval the line reads "Approved by Bob, and deployed to live. The test run passed, so it’s on."
- **An Approver who isn't an Operator** sees the banner and the lines, with no button.
- Resume is not offered. The Teams drawer has no card for this yet.

Where to click: press the Play button "A system’s address changed" (it turns Jira's address and runs the sweep, then opens the workflow page). As Alice press "Deploy to live again". Switch "View as" to Bob, open Needs you, then Approve and deploy. Set "Approval switch" to Off first to see the one-press path. "Start over" clears it.

Open points: the Teams drawer needs a card for this approval if the team lead wants one (principle 6 open question applies). A renewed token that keeps the address and account turns nothing off, so the sketch does not draw it.

New words for the team lead to confirm: "Jira’s address or account changed. Deploy to live again to turn it back on.", the line "Jira: https://acme.atlassian.net as ops@acme.test, now https://acme-new.atlassian.net as ops@acme.test", "Deploy to live again", "Waiting for an Approver. You can’t approve your own deploy.", "Alice asked to deploy it to live again. It waits for your approval.", "It’s being deployed to live now.", "Deployed to live with approval off. The test run passed, so it’s on.", "Approved by Bob, and deployed to live. The test run passed, so it’s on.", "Bob declined it. It stays off.", "Declined by Bob. It stays off.", "Approved by Bob. It’s being deployed to live now.", "Deploy to live again, after a system changed", "What changed", "The workflow itself didn’t change.", "It is the same version that was approved before.", "You can’t approve your own deploy. You pressed it.", the Needs you row "Alice asks to deploy FastAPI release check to live again", and the Play button "A system’s address changed" (sketch only).

### Ask an Approver with items and next steps (DG-ASK)

A run that waits at an Ask an Approver step with nothing proposed has an approval page that says "Its next steps wait for your approval.", and for a two-Approver step "Step 1 of 2. It needs two Approvers, one after the other." (the Portal's `turnWords`). Step 2 reads "Step 2 of 2. Bob approved first." It then lists the next steps it guards, each by name with its system: “Remove from group” Could change data in Microsoft Entra. Then it shows every item that reached the step in full, here 3 Microsoft Entra accounts with four fields each, and a kind beside any value that isn't text ("number", "true or false"), so the number 112 never reads as the text "112". Bob, who is not a party, has Decline and Approve at step 1. Alice sees "Waiting for an Approver. You can’t approve your own work." After Bob approves, Bob sees "Waiting for another Approver. You approved the step before, and no one approves twice." (the Portal's words). The Teams card shows the first two items in short, "and 1 more", and "See all on the approval page, in full, before you decide." It has "Open in AI Workflow Builder" only, with no Approve or Decline.

**A list as rows (team lead, 11 Dec 2026).** Every field name reads as plain words: `userPrincipalName` is "User principal name" and `software_id` is "Software id". A list or fields with something in them read as rows with those labels, one block per entry, under the field's own label and across the full width, with list or fields beside that label. A list or fields inside a row stay compact, as the platform writes them, with their kind, and wrap inside the box. Each account here has "Member of", its groups as rows. Labels are compared as the eye reads them: case, invisible characters, extra spaces and look-alike letters such as Cyrillic о don't count. When two would read the same, such as `software_id` and `softwareId`, both show as they are written, quoted, with any character outside plain ASCII shown as its code (“software_\u200bid”), so no two labels look alike. A name with a character that hides, such as a bidi control or a zero-width space, always shows that way, clash or not. "Show field names" puts each field's own name under its plain label, small, for anyone who needs to match it to n8n. Every field stays and every value is exact, with no marks taken out (DG-ASK). The Teams card says the same in plain text, and quotes a text that holds one of its separators, or any character outside plain ASCII, as JSON does, with a character that hides as its code: "Label: value" with " · " between fields, a list's entries one after another, each value cut to 80 characters and each item to 300.

The example is the access review on Microsoft Entra, as the plan's golden test has it, because n8n's GitLab block can't remove a member. The sketch's own "Access review" draft still removes people from GitLab, so the two examples differ.

Where to click: play "Bob reviews an access review" (it opens Bob's page), press Approve, then switch "View as" to Alice and open the Teams drawer, then "Open in AI Workflow Builder". The Teams drawer shows the short card.

Open points: Erin, the second Approver, has no view in the sketch, so step 2 stays waiting. The Portal's page for this does not exist in the base, so the section names ("The next steps it guards", "What reached this step") are mine.

New words for the team lead to confirm: "Its next steps wait for your approval.", "Step 1 of 2. It needs two Approvers, one after the other.", "Step 2 of 2. Bob approved first.", "The next steps it guards", "“Remove from group”", "Could change data in Microsoft Entra", "What reached this step", "3 accounts, each in full.", "Item 1" to "Item 3", the kinds "number" and "true or false", "Declined by Bob. Nothing was removed.", "Waiting for another Approver. You approved the step before, and no one approves twice.", "Waiting for another Approver.", the Teams card ("Access review: its next steps wait for approval.", "“Remove from group” Could change data in Microsoft Entra.", "ana.lim@acme.test, 112 days", "and 1 more", "See all on the approval page, in full, before you decide."), and the Play button "Bob reviews an access review" (sketch only).

## Runs that read and tell, 6 Dec 2026 (W16b)

A run page tells the truth about what the run did, so nobody has to trust a green Done (principles 7 and 8). Open the three examples in the sketch with `prototype.html#run=staleThree`, `#run=staleNone` and `#run=staleDenied`.

- **It leads with what the run found**, in the Read's own words, then the tickets by key and title (five, then "Show all 7"), then where the notice went, then "Changed nothing." in plain grey. The old headline "Nothing to write" is gone from the run page and the side panel.
- **Found nothing:** "Found no tickets in Jira, so nothing was posted." The Tell step says why it did not run: "Nothing was found to post".
- **Teams isn't connected:** "Teams isn’t connected, so nothing was posted." The step says "Teams isn’t connected". The words "Tell flow" are never shown.
- **Refused at the start** (the safety checker said no): "Stopped before anything ran. This version failed the check." The stop sits on the first step, and every later step is Not reached, never Done or Stopped. The line under it reads "Nothing was read or changed."
- **The Planner stays on every run page**, as in the sketch, but its face shows a state only when the Planner took part in the run. A run started with Run now with no agents shows it calm, with no tick or cross.

## A deploy whose test run didn't pass, 6 Dec 2026 (W16c)

Only Deploy to live tests a draft (ADR 0061), so a draft's page has no Test run. When the deploy's test run didn't pass, the draft's page says "The test run didn’t pass, so it never went live. The workflow stays as it was. Open the run to see why it stopped. Deploy to live runs a new test run, which writes nothing." Its buttons are Open the run and Deploy to live. Recent runs names the stopped test run. When it stopped at one of our blocks, the line is our platform's words with the block, as "Test run stopped: in “Read the leavers page”, only a listed Confluence page can be named by its title". A stop at one of n8n's own blocks keeps the usual line.

Where to click: set "Deploy’s test run" to Fails, then play "Bob approves a draft". Switch "View as" to Alice and open the workflow to see the buttons.

New words for the team lead to confirm: "Deploy’s test run", "Open the run to see why it stopped. Deploy to live runs a new test run, which writes nothing.", "Test run didn’t pass · never went live".

## Test a draft again after its deploy's test run failed, 6 Dec 2026 (W16d, item 1)

ADR 0061, amended 6 Dec 2026, replaces W16c's refusal. When a deploy's test run didn't pass, the draft's page says "The test run didn’t pass, so it never went live. The workflow stays as it was. Open the run to see why. Test run tries it again and writes nothing." Its buttons are Open the run, Test run and Deploy to live, which stays the one main button. Test run writes nothing and asks nobody. It is there for 7 days after the failed test, until someone presses Deploy to live, the draft changes, a system it uses changes, or an Approver turns approval on after a press with it off. Then Test run goes and the page says why, as "Its last test was over 7 days ago. Deploy to live tests it again." Do a test run again on Home and on the stopped run shows only when Test run would start too. A draft's stopped test run never offers Retry.

Once such a test run passes, the page says "Test run passed. Deploy to live puts it live." in place of the failed deploy's words. A pass puts nothing live, and the draft stays a draft.

Where to click: set "Deploy’s test run" to Fails, play "Bob approves a draft", switch "View as" to Alice and open the workflow. Set "Test run again" to Passed to see the page after a pass, or to Over 7 days to see it once it may no longer be test-run.

New words: "Test run again" and "Can start" and "Passed" and "Over 7 days" (sketch only), "Test run passed. Deploy to live puts it live." (the ADR's words), "Open the run to see why. Test run tries it again and writes nothing.", "Its last test was over 7 days ago. Deploy to live tests it again.", "Started a test run. It writes nothing and asks nobody."

## One set of words for the same facts, 6 Dec 2026 (W16d-a)

Principle 7: the same words mean the same state everywhere. The Approver's page and the Teams approval card now lead with a short summary built from the version's own blocks (never a model's guess), for example "Reads open tickets in Jira project “MOCK” that haven’t changed for 3 days, and posts them in the team’s Teams channel. It changes nothing." The draft card keeps its In short. A search the platform can't read says "tickets its own search picks". A run that wrote nothing reads "Changed nothing" on Home, Recent runs and the run line, as on the run page. The not-connected risk counts the same on the card and the page, in the words "Teams isn’t connected, so it won’t post anything yet." A Tell to Teams and email on the practice copy reads "Posted in CODESparks Ops in the practice Teams copy, not the real Teams. No email was sent." The Tell step's note when nothing was found is "Nothing to post". In the sketch, open any draft's approval page to see the summary.

## A read its source refused, 6 Dec 2026 (W16d)

When a system refuses the read itself, as Jira refusing a query (400), a retry asks the same and is refused again. So the run can't be retried. Safe to retry says "No. This kind of stop can’t be retried. Change the query or setting through a sandbox copy." The one next step is Change it, never Retry. A timeout, a 5xx, a 408 or a 429 can still be retried.

Where to click: set "Why it stopped" to Refused the read, then open the stopped FastAPI run.

New words: "Refused the read" (sketch only), "GitHub refused the read".

## Shorter words, 6 Dec 2026 (W16e)

The team lead's list of 42 sentences went into the app so each fact reads one way everywhere: a run waiting for Approvers ("Waiting for Bob or Erin to approve."), a version that isn't live ("This version isn't live."), a failed deploy test ("Open the run to see why. Deploy to live tests it again." in the sketch), Fix it for me hand-backs ("The fix changed what a block does, so the platform refused it. Nothing changed."), troubleshooter advice, "Built by hand in the sandbox.", "Who approves changes", "n8n said: ...", the never-went-live notes, and the checker notes. Words stored on old runs, notes and deploy rows stay as they were.

## One wording per fact, 6 Dec 2026 (W16f)

Walk 17's wording flags, in the app and the sketch. A run that wrote nothing says "Changed nothing." (a run's history "Done. Changed nothing.", a test run "Test run passed. Changed nothing."); a declined run keeps "Nothing was written." A deploy's test run that stopped says "The test run stopped, so it never went live." Deploy to live's second test says "Deploy to live tests it once more first. That test changes nothing." A copy read back says only "Read back from the sandbox." and the practice-run line follows once. The Run history count says what it counts: "Run history (3 updates)", since the diagram counts steps. Home's tile says how the last run went when it did not stop ("Today 8:00: changed nothing"). A change's approval page leads with What changed, then the summary, then what looks risky, the decision, and the checks last. The all-passed check shows once, as the practice run's own count. A refused read says "Jira refused to read MOCK in “Read stale open tickets”." with no status code. A change's Teams card carries the workflow's summary before what changed. The Teams notice ends "From AI Workflow Builder. No action needed." The People page says the n8n rule once for the list, not under each Approver. Words: "updates", "tests it once more first", "From AI Workflow Builder. No action needed.".

## No HTTP codes in GitHub's words, 6 Dec 2026 (W16g)

A GitHub read that fails says what to do, never a code. A repository GitHub can't find reads "GitHub couldn’t find that repository, or its key can’t see it." A refused read reads "GitHub refused the read. Check GitHub’s key on Settings, Systems." Any other problem reads "GitHub had a problem.", and a read tried again says "GitHub had a problem three times in a row." "GitHub could not be reached." and the rate limit words stay. The sketch's run log and Quick answer use the same words. npm and Maven Central keep their own words for now.

## A step practice no longer checks, 6 Dec 2026 (ADR 0055, amended)

A version whose only step after the Ask an Approver step is an HTTP Request, a Code step or a post written out in full now counts as no write, so a practice case passes even when the run never reaches the Ask. The safety checker says so in one risk note, under What looks risky on the draft's card and on the deploy, fix and change approval pages: "Practice doesn’t check that “Send to the HR API” waits for approval." It never stops anything, and the practice line keeps its count.

Where to click: type "Draft a workflow that every Monday reads the leavers page and, once an Approver approves, sends the names to the HR API", or pick "Send leavers to the HR API". Open See them on the card, then send it to see the Approver's page. Remove the step and the note goes, since no Ask guards the step.

New words: "Practice doesn’t check that “A” waits for approval." (“A” and “B” wait, for two or more), and its line "A practice case passes even when the run never reaches the approval step."

## A step practice didn't run, 6 Dec 2026 (W16h A4)

A step that calls a real address, or one no practice system stands in for, never runs in practice. Practice puts a stand-in answer in its place, even after an Ask an Approver step lets the run go on. The card and the Approver's page say so in plain words, with no "simulation", "mock" or "pinned".

Where to click: pick "Send leavers to the HR API". The practice result and the Approver's page both read the line under the cases.

New words: "Tried 6 cases on practice systems: 6 passed, but practice didn’t run “Send to the HR API”." and "Practice didn’t run “Send to the HR API”. It calls a real address, so practice used a stand-in answer."

## A declined draft stays a draft, 6 Dec 2026 (W16h A2)

Once an Approver declines a draft's deploy, the draft stays a Draft. It stays on Home and Workflows with what happened, and its card keeps every way forward: Ask for a change, Edit in the sandbox (for an Operator with n8n access), Deploy to live, and Discard. Deploy to live asks an Approver again, under the same rules, and the person who pressed can't approve it.

Where to click: send "Send leavers to the HR API", switch to Bob, Decline with "Not needed", then switch back to Alice.

New words: "Bob declined it: Not needed." on the list, and "Bob declined it: Not needed. Nothing went live." on the card and the Approver's page. The old "Declined by Bob: not needed." and the Declined pill on a draft are gone.

## Change a draft whose test run stopped, 6 Dec 2026 (W16h A1)

A new workflow's draft whose deploy's test run stopped had no way to be changed by hand. Its page now offers Edit in the sandbox, for an Operator with n8n access, beside Test run and Deploy to live. While it is open, the page shows "Open in the sandbox editor, with practice keys only." with Stop editing and Done in the sandbox. Done makes the draft's next revision, on its card in the chat. The page still draws the revision the deploy moved, so it then says "Revision 3 is newer than this page. Deploy it from its card." with Open the draft. Deploy to live on the card puts the new revision into the same n8n workflow as its next version, after an Approver's yes, and runs its own test run. The card offers no Discard once a deploy moved the draft: Delete on its page removes it.

Where to click: make a draft whose test run stops, open its page as Alice with n8n access, and press Edit in the sandbox.

6 Dec 2026 (W16h, part B): words from walk 18. A new workflow's failed deploy says "The test run stopped, so it never went live." with no "stays as it was" (a fix or change keeps it). A stop names the block ("“Edit Fields” failed.") and says what n8n said. Deploy to live is the only button a result points at. Who approves says who and how many once, and the own-work rule sits in the section with no heading. Teams panel times are 24-hour with two digits for the hour ("09:05").

## Fix it for me on a change whose test run failed, 6 Dec 2026 (ADR 0055, amended)

A change whose Deploy to live test run didn't pass is offered Fix it for me. The fix starts from the change's version and goes live beside the version in use, as any fix does. Its approval page leads with what differs from the version in use: the change's lines first, then the fix's part. The scope line reads "The fix stays inside the blocks where the change’s test run stopped." The lines about settings and Ask an Approver steps count the change too, so a change that lowered a step shows "An Ask an Approver step was removed or asks fewer Approvers." as Did not pass. The read list counts the change's reads too, so it sits right under the section's first line, never under the fix's part (Fable review of D4, m3).

Where to click: in the controls, set Fix it for me to "Of a change" and Why it stopped to "A field moved". Press Fix it for me on the stopped run, then open the approval as Bob.

New words: "Fixes a change that didn’t pass its test run.", "What differs from the version in use", "From Carol’s change", "The fix’s part", and the Teams card's "A fix for a change that didn’t pass its test run." Four refusals are new on the run page: "This draft isn’t live yet, so a fix can’t help. Edit it, then deploy it.", "This test ran a draft. The workflow is live now, so change it through a sandbox copy." (a draft's test run after the workflow went live, with the sandbox copy as its next step), "Its test run is still ending. Try again in a moment." (the seconds before a change's deploy settles its failed test run) and "This version isn’t live, so a fix can’t help."

## Teams posts on Settings, Systems, 6 Dec 2026 (ADR 0063)

Any Operator connects where the platform's own Teams cards go, with no approval: approval requests, Tell posts and team requests. Each is one row on the Teams posts card under the systems. Every save sends a test post first and saves only if the flow takes it. The address field is write-only: it is never filled back, and no page shows an address. A flow's last 4 characters tell flows apart. Only a different flow for Tell posts pauses workflows, and the row says how many before it saves. A new approval requests flow warns when approvals are waiting. Disconnect asks first and pauses nothing. Bob, an Approver, sees the card with no buttons.

Where to click: Settings, Systems, scroll to Teams posts. Connect Team requests, try a Teams channel link first, then an address like `https://<env>.environment.api.powerplatform.com/powerautomate/automations/direct/workflows/<id>/triggers/manual/paths/invoke?…&sig=…`. Change Tell posts to a flow with another id to see the pause warning. Set "Test connection" to Fails to see a refused test post, and "Teams environment" to Not named to see the card with no Connect.

New words: Teams posts, Approval requests, Tell posts, Team requests, "The platform’s own cards in Teams. Workflows’ own Teams steps use Microsoft Teams above.", "Connected by Carol, today 10:02. Flow …a1b2, posting in CODESparks Ops.", "Set in the platform’s settings.", "Renewed by Alice, today 10:20.", "Emails support@codesparks.example.", "Not connected. Team requests go to the approval requests channel.", "Not connected. Cards go to the practice Teams copy.", "Can’t open the saved address. Paste it again.", Flow address, Channel name, "Emails, one a line", Test and save, "Paste the address from your flow’s first step.", "Leave empty to use the approval requests channel.", "Ask whoever runs the platform to name your Power Automate environment first.", "That isn’t your team’s Power Automate flow address.", "Sent a test post. Check CODESparks Ops and your inbox.", "The flow didn’t take the test post (404). Nothing changed.", "Wait a minute before the next test post.", "This pauses 2 live workflows until each is deployed again.", Keep the old flow, Save and pause them, "3 approvals are waiting. Their cards stay in the old channel, and nobody is nudged in the new one.", Save anyway, "Disconnect tell posts?", "Nothing pauses. Tells then post nothing.", "Disconnected. Nothing paused.", "Any Operator can connect these. Each save sends a test post first. Nobody sees an address after it is saved.", "Operators connect these."

The app shows these too, on pages the sketch draws without a Tell: the deploy approval page says "Teams, through flow …a1b2", or "Teams isn’t connected. Once it is, posts go out with no new approval.", or after a first flow "Teams, through flow …a1b2, connected by Carol on 12 Dec, after this deploy." A renewal reads "Teams address renewed by Carol, today 10:02." on the workflow, and "The Teams address was renewed by Carol on 12 Dec, 10:02, after this version was deployed." in the run log. A workflow paused by a new Tell flow says "Teams posts go through another flow now."

## Crosses above a drafted card, 11 Dec 2026 (ADR 0057, I17)

A request with a part the Planner didn't follow goes to the drafter whole. The team lead chose to keep the Planner's crosses: they stand above the drafted card, in the set-up card's look, and the workflow keeps them as Left out, as a card from our blocks does. A part only our blocks couldn't run without, and a watched software's time of its own, are the set-up card's and are never left out of a draft. A draft the drafter couldn't make, or one discarded, draws no crosses: its card says why, once, with one Ask the team.

In a narrow window the drafted card's step line wraps onto more rows, two for five steps at 390 px, so nothing scrolls sideways (team lead, 11 Dec 2026).

Where to click: send the sample draft's words with ". Colour them by team" added, then open the drafted workflow's page. Make the window narrow to see the line wrap.

New words: none on the card. On the drafted workflow's page, the app's own "Left out: “Colour them by team”. It was set up without that part."

Changed 16 Dec 2026, with the number on an Ask an Approver step (ADR 0070, section 5): on a drafted workflow's page that line now reads "The Planner wasn’t sure about “Colour them by team”. Check that the steps cover it." The drafter reads the whole request, so it may have built the part. The old words told a person that "asks an Approver only above 22 records" was missing from a workflow whose step asked only above 22. A card from our blocks keeps "Left out", which is true there.

The chat follows, as the team lead chose on 16 Dec 2026. While the first draft is being made, the crosses stand above its card as before. Once it is ready they give way to the same line, with each part named: "The Planner wasn’t sure about “post each ticket in Slack” and “ask an Approver only above 22 records”. Check that the steps cover them." Before, the chat said "I can’t put results in Slack" above a draft that posts in Slack. When the Planner crossed every part, the line says "The Planner wasn’t sure about the request. Check that the steps cover it.", here and on the workflow's page, so it never repeats the whole request. The line stays while a change to the draft is made. It has no Ask the team of its own, since Ask for a change on the card is the next step.

## A live workflow stays on the approved repository, 13 Dec 2026 (I18)

A live workflow reads the GitHub repository that was approved, by the id GitHub gives it, which stays the same through a rename or a move to another owner (ADR 0065).

- When the same repository moved, the workflow keeps running. Its page and Needs you say so, until a version that reads the new name goes live.
- When another repository now has the approved name, the read stops before reading anything from it. The run page and Needs you say why, as for any stopped run. Retry would stop again, so Change it is the one next step.

Where to click: set "React's repository" to "Moved", then open Home and the React release check. Set "Why it stopped" to "Name taken", then open the stopped run.

New words: "facebook/react moved to react/react. It still reads the same repository.", "React release check reads a repository that moved", "fastapi/fastapi is now a different GitHub repository than the one approved, so I read nothing from it.", "Another repository has the approved name", and "facebook/react wasn’t checked when this version was approved, so I read nothing from it." for a repository the approval didn't record.

## A repository that moved, 11 Dec 2026 (I10)

When GitHub answers that a repository moved, its check before Deploy to live follows the move and passes if the new repository answers. The line says where it went, once. Runs read the new repository too. The draft keeps the name the person gave.

A check whose system answered never says it didn't. The line says what the system answered instead, and Deploy to live still waits. A mark that isn't a pass or a miss reads "Not checked" to a screen reader.

Where to click: draft "React releases to Slack", one of the sample drafts, then look at Checks before sending.

New words: "facebook/react moved to react/react.", "I can’t check facebook/react. GitHub says that repository moved, but its new address couldn’t be read.", and the same start before GitHub's own two lines, "GitHub is limiting how often we can ask it. Try again later." and "GitHub refused the read. Check GitHub’s key on Settings, Systems."

## The Approver's page in three rows, 7 Dec 2026 (I2)

The team lead found the page too wordy. The badge alone says "Needs your approval". Under the title stand three rows, When, Does and Changes, built by code from the version being approved. Changes names every write, then "Nothing else.", or says "Nothing.". Then two ticks, "Nothing looks risky." and "Practice run: all 6 cases passed", then Decline and "Approve and deploy". Who approves each run moves into Details with the rest. The rows have one text size and the labels one muted size, with no heading above Details.

A risk is never hidden: each one is a line of its own in place of the tick.

The practice tick means every case passed, and since 12 Dec every step ran too. When a case failed or couldn't be tried, or a step never ran, the line stands with no tick and the cases stay open under it.

Where to click: play "Bob approves a draft" for the page, and "Bob opens a draft, Slack not added" for a risk in place of the tick.

New words: "When", "Does", "Changes", "Nothing else.", "Practice run: 5 of 6 cases passed, 1 not tried" and "Practice run: 1 of 6 cases failed, 1 not tried". The last two are the app's, as the sample drafts pass every case.

## Test run on every draft, 9 Dec 2026 (ADR 0061, amended, I6)

An Operator may press Test run on a draft before Deploy to live. It tries the draft's practice cases again on practice systems, writes nothing, and puts the new result where the last one was. It stands beside Deploy to live on a drafted workflow's card, and on a Planner draft's page and panel. Deploy to live stays the one main button.

Test run shows only when a press would start one. It goes while a try is going, and while a deploy of the draft is on its way, so the result the Approver decides beside stays. Once the deploy's test run stopped, the page's Test run is the one in the section on 6 Dec (W16d).

Where to click: draft one of the sample drafts as Alice, answer its questions, then press Test run. Press Deploy to live, and Test run is gone.

New words: none on the sketch. A press that comes too late says "It’s on its way to live, so its practice result stays as it is." or "Deploy to live tested it since, so it isn’t tried on practice systems again."

## Edit a Planner-built draft in the sandbox, 12 Dec 2026 (ADR 0058, I1)

A draft the Planner laid out offers Edit in the sandbox beside Deploy to live, for an Operator with n8n access. The app shows it on the draft's page. The copy holds the draft's own blocks, and nothing about a live version is said, since there is none. Done keeps the copy as the draft's next version, tries it on practice systems and says which version it kept. The panel leaves with the copy, so the line is the page's own message.

- A version that can't run on the platform is refused at Done, with why, and the copy stays open to fix.
- A Deploy to live that waits for an Approver ends at Done, since it asked about the version before. Opening the copy changes nothing.
- Everyone who edited the draft is a party to its Deploy to live, so none of them can approve it.

Where to click: view as "Alice, with n8n access", set up a release check from Home, then press Edit in the sandbox and Done in the sandbox on its card.

New words: "Kept as version 2 of the draft. Deploy it to live when it’s ready." The refusal at Done and "Open in your sandbox copy." are the words a live workflow's change has.

## Four fixes from a browser walk, 12 Dec 2026

A walk of the drafter branch as Alice, Bob and Carol found four screens that said less, or something else, than the platform knew.

- **Whose draft, and who sent it.** The Approver's page and Needs you row named the person who pressed Deploy to live as the draft's maker. When Carol presses Deploy to live on Alice's draft, they now read "Deploy to live, from Alice’s draft, sent by Carol". When the maker sends it, they read "Deploy to live, from Alice’s draft", as before. The Teams card names only the sender, "from Carol.", which was already true, so it stays.
- **Waiting for approval.** While a draft's Deploy to live waits for an Approver, its pill reads "Waiting for approval" on its page, on Workflows, in the rail and on Home's board, as its card in the chat already did. It still counts under Draft. An Approver who may decide it reads "Needs you" in the sketch, as before.
- **A draft's versions.** A Planner draft's page lists its versions under Versions, as a live workflow's page does, so an edit kept from the sandbox shows: "Version 2" with "Today, 9:12. Changed through a sandbox copy. Now runs every day at 7:30. Carol." Version 1 reads "The version it was set up with." A draft runs nothing, so no version reads "in use", and no Roll back shows, since the platform refuses one on a draft. This follows the sketch's drafted workflow page, whose Versions lists its revision with ", in use" only once it is live.
- **The Planner's fallback.** When the Planner can't read a task, it offered three starters, and two of them, "Weekly summary of closed tickets" and "Follow up stale bug tickets", had nothing to press: a task goes to the Planner, which just failed, and New workflow is gone. They are left out. The answer offers the Software watchlist alone and says so: "The Planner couldn’t read your task just now. Try again, or start from the Software watchlist." The sketch has no fallback answer.

Where to click: play "Bob opens a draft Carol sent" for the heading. Play "Draft a workflow" as Alice and press Deploy to live, then open Workflows, for the pill.

New words: "sent by Carol" after the heading's draft, "The version it was set up with.", and the fallback's three lines: "No AI model is connected, so the Planner can’t read your task yet. Connect a model in Settings, or start from the Software watchlist.", "The Planner took too long to read your task. Try again, or start from the Software watchlist." and "The Planner couldn’t read your task just now. Try again, or start from the Software watchlist."

## One state per draft, and the true names, 12 Dec 2026 (walk)

A second walk found a draft that read two states, and pages that named the wrong person.

- **A stopped test run while Deploy to live waits.** While a draft's Deploy to live waits for an Approver, a test run that stopped before it no longer puts the draft under Needs you for its maker. Deploy to live tests the draft again before it goes live, so the stop is nothing they must do now. Everyone reads "Waiting for approval" on its page, on Workflows, in the rail and on Home. The stop comes back if the request is declined, withdrawn or ends.
- **Why you can't decide it.** The waiting line names the first rule that stops the person reading, as the approval gate checks them. An Operator who is not an Approver reads "Waiting for an Approver. You sent it, and only an Approver can decide it." when they pressed Deploy to live, and "Waiting for an Approver. Only an Approver can decide it." when someone else did. An Approver who made the draft reads "Waiting for an Approver. You can’t approve your own draft." as before. An Approver who sent someone else's draft reads "Waiting for an Approver. You sent it, so you can’t approve it." Anyone else on it, who changed it, saved its time, answered its questions or asked for a fix, reads "Waiting for an Approver. You helped shape it, so you can’t approve it." An Approver who may decide it reads "It waits for your approval." on the drafted card.
- **Who set the time.** A time changed in the sandbox is saved as a time saved on the page is, so When reads "Set by Carol" after Carol moves it: on a draft when she presses Done, and on a live workflow once her change goes live. If she is no longer an Operator by then, it keeps its owner, so it keeps running. Whoever set it before, or took it over by saving it again, stays a party to its runs.
- **Who a scheduled run starts as.** A scheduled run starts as whoever deployed the version in use to live, not as whoever set the time. Who approves says so: "A scheduled run starts as Alice. Carol, who set its schedule, can’t approve it either." On a draft, which runs nothing yet: "Once it’s live, a scheduled run starts as whoever deployed it."
- **A change put back as it was.** Done compares the copy with the live version as n8n runs it, never what was done in between. A copy changed and put back reads "Nothing changed yet." and nothing is sent, as for a copy nobody touched. In this walk, the copy was not put back: n8n's editor wrote "Newer?" again with strict type checking in place of loose, so "conditions changed" was true.

The sketch's Alice is an Operator, so its waiting lines read "You sent it, and only an Approver can decide it." The sketch draws no When or Who approves lines, so their words are here.

Where to click: play "Draft a workflow" and press Deploy to live, then open the draft's page.

New words: "You sent it, and only an Approver can decide it.", "Only an Approver can decide it.", "You sent it, so you can’t approve it.", "You helped shape it, so you can’t approve it.", "It waits for your approval.", "Carol, who set its schedule, can’t approve it either." and "Once it’s live, a scheduled run starts as whoever deployed it."

## One line per fact on a draft, 12 Dec 2026 (third walk)

- **Done with nothing changed.** A draft's Done in the sandbox compares the copy with the revision it was opened from, as a change's Done does. When they match, Done says "Nothing changed yet.", keeps no revision, and the copy stays open. Something typed there that the platform can't take still makes a revision, so the card says why it asks again. Sticky notes, where blocks sit and the time zone are laid out again, so a copy that changes only those matches too. Done then leads with "Nothing to save.", because she did change something, and names what isn't kept in one line, such as "Nothing to save. Sticky notes aren’t kept." A time zone of n8n's "DEFAULT" runs on the team's zone, so it is not named. Two edits go unnamed: one to Start from the Portal or Record the run, which the layout adds again, and a retry set on one of our blocks. Any other note or n8n setting on a block still makes a revision, and the card says why. Done asks to undo it, as before.
- **Why you can't decide it, on the approval page.** The approval page gives the person reading the same line as the draft's card. Carol, who sent her own draft and isn't an Approver, reads "Waiting for an Approver. You sent it, and only an Approver can decide it." in both places. A change or a fix, which is no draft, keeps the gate's words.
- **The last test, on the approval page.** Deploy to live was pressed already there, so the practice run's closing line says the last test comes after the yes: "Once it’s approved, it’s tested once more before it goes live. That test changes nothing." On a failed case, "A failed case doesn’t stop Deploy to live. You decide." shows only to the person who decides.
- **A declined line belongs to its version.** "Bob declined it: Not needed. Nothing went live." speaks of the version Deploy to live was pressed on. Once the draft is a newer version, or a time saved on it changed that version, the line goes and Deploy to live can be pressed again. A drafted workflow's newer revision already worked this way.

Where to click: play "Draft a workflow", press Edit in the sandbox, then Done in the sandbox with nothing changed. Play "Bob opens a draft Carol sent" for the approval page's lines. Play "Tidy a draft in the sandbox" for the line that names what isn't kept.

New words: "Once it’s approved, it’s tested once more before it goes live. That test changes nothing." "Nothing to save. Sticky notes aren’t kept." "Nothing to save. Where blocks sit isn’t kept." "Nothing to save. The time zone isn’t kept." "Nothing to save. Sticky notes and where blocks sit aren’t kept." "Nothing to save. Sticky notes, where blocks sit and the time zone aren’t kept."

## What Done doesn't keep, 13 Dec 2026 (I28)

- **A live workflow's change, tidied only.** A change's Done keeps no sticky note and no block's place, as a draft's Done doesn't. A copy that changed only those leads with "Nothing to save." and names them in the draft's words, such as "Nothing to save. Sticky notes and where blocks sit aren’t kept." A change keeps its copy's time zone, so it is never named there.
- **A draft's Done that keeps a revision.** The layout puts the time zone back as the team's, also when Done keeps a revision. The revision's notes say "The time zone isn’t kept.", the words Done uses when nothing is kept.

Where to click: play "Tidy a live workflow in the sandbox" and "Set a time zone in the sandbox".

New words: none. Both reuse the 12 Dec lines.

## An AI model that refuses its calls, 12 Dec 2026 (walk)

When the saved AI model's provider refuses its calls, every screen that says the model's state says so. The agent runtime tells the platform what each request's model calls found, and the platform never calls the model only to check it. A refusal shows at once. One answered call puts everything back. A model saved again starts with no history.

- Settings, AI model: the pill reads "Needs attention" in place of "Connected", with the reason under the model's name. Its test when saved stays as history.
- How it works: each line that needs the AI model leaves Ready, with the same reason and fix, and Open Settings goes to the AI model tab.
- Home: Needs you lists the AI model with the reason, and See it in Settings opens the AI model tab. The Planner's fallback offers "Check the AI model". Connect a model shows only while no model is connected, and a slow or failed answer has no Settings button.
- The run page names the cause, and Safe to retry says a retry is refused the same way until the model works.

The sketch draws the run page. The Settings tabs, How it works and the Planner's fallback keep the app, so their words are here.

Where to click: set Why it stopped to "AI model refused".

New words: "Anthropic refused the last call: your credit or quota is used up.", "Add credit with the provider, then try again.", "Anthropic does not accept the key.", "Paste a new key under Settings, AI model.", "Nothing to change yet. Try again in a few minutes.", "Check the AI model", "The AI model refused the call, so the Planner can’t read your task. Check the AI model in Settings, or start from the Software watchlist.", "The AI model refused the call, so I can’t answer questions just now. An Operator can check it in Settings.", "The AI model refused the call, so the agents couldn’t finish.", "Yes. Wait until the AI model works again. A retry before then is refused the same way. Nothing was written, so a retry is safe.", "Ask an Operator to check Settings, AI model." and "I couldn’t draft that. The AI model refused the call." The provider's own words never show. The platform reads them only to tell used-up credit from a refused key.

## Fix it for me off here, 12 Dec 2026 (walk)

Where Fix it for me would be offered but isn't turned on here, one line says so in place of the button. It shows on a stopped run and under a change's failed practice cases. An Approver reads nothing, as when it is on. A stop that a fix couldn't help anyway says why, not that it is off. A drafted workflow's Refine it does the same under its practice result, in the words its own refusal has: "Refining isn’t turned on here."

Where to click: set Why it stopped to "A field moved" and Fix it for me to "Off here".

New words: none. "Fix it for me isn’t turned on here." is now the one wording, on the run page too, in place of "Fix it for me is off here."

## The practice result and the Planner's crosses, 12 Dec 2026 (walk)

A browser walk found two claims the platform's own results didn't back.

- **One wording for the practice result.** The draft's card, a workflow's page and both approval pages, a deploy's and a change's, say the practice run in the same words. A step practice never ran comes first: one with a stand-in answer in its place, one after a write, or one no case reached. Then the count, where a case practice couldn't try is counted, never passed. The tick shows only when every case passed and every step ran. Anything less is the same line, plain, with the cases open. A change's page has no separate "All practice cases passed." row any more, since its practice line says it.
- **A part the draft does is never crossed.** The Tell block posts in the team's Teams channel and emails the team's list, so a draft does what "I can’t post in Teams channels yet" says the Planner can't. The registry marks that entry as the drafter's, and the Planner ticks the part when it sends the task to the drafter. No cross or Ask the team for it stands above the drafted card, and it is never left out. A cross stays only for what neither the watchlist nor the draft does, as a part the Planner didn't follow. The sketch already drew no such cross. For the same reason the chat's What I can do card no longer lists Teams channels and email under Not yet: it reads "Not yet: Confluence changes."
- **A step no case can reach.** A read that practice has nothing for, such as our Read of Jira tickets, which no allow list covers, gives no items in every case. So no case, old or new, reaches the steps after it. Those steps are named with the steps practice didn't run, with why, and Refine it isn't offered for them, since more cases can't reach them.

Where to click: pick "Send leavers to the HR API". "Send to the HR API" never ran, so its card leads with that step, and once sent the Approver's page shows the line with no tick. Make a sandbox copy of a live workflow, send it, and open it as Bob for a change's practice line.

New words: "Not every step was tried: “Send to the HR API” never ran.", "Practice run: all 6 cases passed.", "Practice run: the case passed.", "Practice run: 1 of 6 cases failed, 1 not tried.", "Practice run: 2 of 4 cases passed, 2 not tried.", "Practice run: no case could be tried." and, under the cases, "Practice didn’t run “Tell the team”. No case reached it." or, where no case can, "No case can reach it, as practice has nothing for “Read open tickets” to read." They replace "Tried 6 cases on practice systems: 6 passed" and its ", but practice didn’t run …".

## Leftovers from the 12 Dec walks, 13 Dec 2026 (I26)

Small fixes, one wording for one fact. Nothing here writes anything or loosens approval.

- **One state, one wording.**
  - A workflow's own name keeps its letters on Home. Only a change's or a fix's phrase, such as "a change to Release check", starts with a capital in Needs you.
  - Who approves names everyone the rule below it names: the owner, whoever a scheduled run starts as, and whoever set the time. "Any Approver but Carol and Alice, in the Portal."
  - A failed case says which way it went: "It ran to the end, turning away at “Is it new”." or "It ran to the end, last at “Is it new”."
  - A case that passed while a step never ran says so under its tick: "Passed, but some steps never ran, so this is no proof of them."
  - The chat's Not yet note says "Confluence changes", so it never reads against "Read Confluence pages".
  - A condition's filter version that n8n's editor rewrites is no change, so a version never reads "conditions changed" for it.
- **Settings.**
  - Teams posts lead: "A workflow’s own Teams steps use their own Microsoft Teams key, set in Systems."
  - An unconnected Tell row says "Not connected, so Tells go nowhere." and its email line says "No one is emailed."
  - Team defaults says "Workflows post to one Teams channel, so there is nothing to pick yet.", with no word about a connection.
  - A link to How it works, for someone who isn't an Operator, shows Systems with "How it works is for Operators, so this shows Systems."
  - The sandbox n8n's set-password line says "The link is on your row in Settings, People." (18 Dec 2026: the tab is People.)
- **Screens.**
  - In a window 640 px wide or less, a workflow's Steps stack in one column. The strip never scrolls inside its card and no step is cut. The link between two steps runs down.
  - A press the platform refuses reads the change again at once, so a dropped copy's panel goes away without a reload.
  - An agent's report ends at its last whole sentence, and the agent is told the page takes no reply, so it never ends with an offer.
  - Deploy to live waits while Fix it for me works on a change, and says "Fixing it on practice systems."
  - A draft that waits for an Approver gives that Approver "Review and decide" on its workflow page.

## Needs you for the person who may decide, 13 Dec 2026 (I26)

- **One pill per person.** A workflow, a fix or a change that waits for an Approver reads "Needs you" to each Approver who may decide it, as Home's row does, and "Waiting for approval" to everyone else. A workflow's page, the Workflows list and the board draw it from the same list as Home.
- **One title per kind.** Needs you and the approval page lead with the same words: "Deploy to live, from Carol’s draft", "Deploy to live, a fix from Alice’s request", "Deploy to live, a change from Alice’s sandbox copy" and "Deploy to live again, after a system changed". The Home row says which kind it is, so the Portal never guesses it.

## What Fix it for me changed, 13 Dec 2026 (I27)

When Fix it for me made a change's candidate, the Approver's page and the change panel said only what differs from the version in use, such as "Changed the note.". Nothing said the AI made it, or what it set. Now each block the fix changed gets one line after the code's own lines, in the same list: the block, then what it set, with "again" when that is what the version in use has. The code's lines stay as they are and still list everything that differs from the version in use. The fix's line is help for the reader, never the check (principle 6). The Teams card's In short names it too.

A value shows only where it is never secret: a condition's comparison, in n8n's own words such as "is true", and the settings a change line may show (a place, a repository, an address's host, what a Tell posts). Every other setting is named and never shown, such as "the title changed", since it may hold what a person typed. At most 3 settings show for a block, and the rest are counted.

Where to click: Tours, "Bob approves a fixed change".

New words: "Fix it for me changed “Newer?”: the check is “is true” again.", and for the other settings a fix may change, "the value the check compares with", "what the check reads", "a field’s value", "the place it reads", "the place it proposes in", "the title", "the text", "the subject", "it posts …" for a Tell, "the agent’s input", "the address", "a query value", "the owner", "the repository" and "the message", each followed by "is …" where its value may show, else "changed", or "was removed".

## A change whose details can't be read, 13 Dec 2026 (I27)

A change's practice result counts only once the platform can read the workflow's details: which of its agents can propose a change. When it can't, nothing runs on practice systems, so the change no longer says "Trying it on practice systems." beside Deploy to live. It says why Deploy to live waits. The page reads the change again every few seconds, and each read tries again, so the person has nothing to press. Deploy to live stays refused until the details can be read. The sketch doesn't draw this state, as it draws a change after Done only once it is checked.

New words: "The platform can’t read this workflow’s details right now, so Deploy to live waits. It tries again by itself."

## An approval request ends with its deploy, 13 Dec 2026 (ADR 0061, I19)

A deploy can end without going live while its request is still out: the person who pressed is no longer an Operator, the draft changed, n8n refused the move, the test run failed, or a new press or a discard withdrew it. The request now ends with it.

- **Nobody decided yet.** The request leaves Bob's Needs you. Its page reads "Cancelled", with the deploy's own line under it, the words the draft's card shows: "The person who pressed Deploy to live is no longer an Operator, so it never went live. An Operator can press Deploy to live again." The Teams card reads "Cancelled before an answer." with the same line. A late Approve and deploy is refused with that line.
- **Bob had said yes.** The page keeps "Approved by Bob." with the same line under it, and the Teams card says it too, after "Approved by Bob".

Where to click: send a draft for approval, then set Who pressed to "No longer an Operator" and open the approval as Bob. For the approved case, set Who pressed first, then approve it as Bob.

New words: "Cancelled before an answer." and, new to the sketch, "The person who pressed Deploy to live is no longer an Operator, so it never went live. An Operator can press Deploy to live again."

## A practice run with no answer, 13 Dec 2026 (I21)

When the practice systems are busy and don't answer a change's try, the change no longer says it was checked on practice systems. It leads with "The practice systems didn’t answer, so nothing was tried." and offers Try again to an Operator. A try that ran out of time leads with "It didn’t finish on practice systems in time, so there is no result." and offers Try again too. Done in the sandbox on the same copy also tries it again. Deploy to live stays, as for a failed case: practice blocks nothing, and the Approver's page shows the same line. Once Deploy to live is pressed, the result stays as it is.

Where to click: set Practice systems to No answer, play "Change in the sandbox" and press Done. Try again shows the same line while No answer is set, and the practice run once Answer is set.

New words: none. Each line is the app's own: "Read back from the sandbox", "The practice systems didn’t answer, so nothing was tried.", "It didn’t finish on practice systems in time, so there is no result.", "Trying it on practice systems." and "Try again".

## The Planner when the AI model's calls fail, 14 Dec 2026 (#476)

When the provider fails the saved AI model's calls, Settings, AI model says so with the provider's status. The Planner's fallback now says the same, word for word, in place of "The Planner couldn’t read your task just now." It does so only once Settings does, after two failed calls in a row. Any other failure keeps the old line.

- An Operator reads "The Planner can’t read your task." and then Settings' reason and fix, such as "AI Singapore gateway answered 400 to the last call. Connect again under Settings, AI model, and save to test it." Check the AI model sits under the Software watchlist.
- Anyone else reads "I can’t answer questions just now.", the same reason, and "Ask an Operator to fix the AI model in Settings.", with nothing to press. For a 5xx or a 429 the fix changes nothing in Settings, so everyone reads it: "Nothing to change yet. Try again in a few minutes."

The sketch has no fallback answer, so its words are here. The provider's own words never show, only its status.

New words: "The Planner can’t read your task.", "I can’t answer questions just now." and "Ask an Operator to fix the AI model in Settings."

## The person menu and Act as, 15 Dec 2026 (ADR 0069, proposed)

The round initial at the foot of the rail opens a menu: your name and roles, then Act as, My notifications, Help and tour, and Sign out last. On a narrow window it drops down from the top bar.

- Act as is for an Admin on a test environment. In the sketch Alice is an Operator and an Admin. She picks Bob and sees the app as Bob without signing out. Every screen says "Acting as Bob, Approver." with "Back to me", and a gold ring shows round the initial.
- The rules see Bob, so one person can draft as Alice and approve as Bob. What they do is recorded as Bob, with Alice's name beside it.
- Set "Environment" to Production and Act as is gone. Bob isn't an Admin, so his menu never has it.
- My notifications picks Teams, Email, or both. Help and tour starts the tour (see the next section). Sign out signs you out, and you sign in again with your Microsoft account.

Act as and the Admin role wait for ADR 0069 to be accepted. Until then this is only a sketch.

New words: "Act as", "Back to me", "Acting as Bob, Approver.", "My notifications", "Help and tour", "Operator and Admin".

## AI usage in Settings, 17 Dec 2026 (#520)

An Admin reads how many AI calls each workflow made in a month, and about what they cost. It is a section on Settings, Advanced, between AI model and Team defaults. Operators and Approvers don't see it. `docs/design/ai-usage-page.md` says where the numbers come from and why the section sits there.

- **One table, one month picker.** Workflows come first, the dearest on top. Then the Planner's chat, the calls that check the Planner's answers, and any calls not tied to a workflow, such as drafting one, each on a line of its own, and the total.
- **A cost is an estimate.** It is in US dollars, from list prices, and the line above the table says so. A call with no cost reads "Cost not known for 12 calls", never US$0.00. The line under the table names the model with no price.
- **What isn't counted.** "Some AI calls aren't counted yet" opens a short list: AI blocks n8n runs itself, prompt experiments the team runs inside Langfuse, and the calls that left no record before this page was added.
- **No numbers.** When Langfuse doesn't answer, the section says so with Try again. The month picker stays, so another month can be picked. When the platform doesn't count AI calls, it says that, with no table and no zero.

Where to click: as Alice, Settings, Advanced. Pick November 2026 for the call with no price and the day the numbers start. Set "AI calls" to No answer or Not counted here for the other two states.

New words: "AI usage", "What AI calls cost each month, in US dollars. Costs are estimates from list prices, not the bill.", "Month", "December 2026, so far", "AI calls", "Tokens in", "Tokens out", "Estimated cost", "Planner chat", "Checking the Planner's answers", "Not tied to a workflow", "All AI calls counted", "Cost not known for 12 calls", "Langfuse had no price for azure_ai/claude-haiku-5-5 when these calls were made. Once the team that runs the platform adds one, new calls show a cost.", "3 calls failed, and Langfuse gives a failed call no cost.", "Under US$0.01", "Deleted" beside a deleted workflow, "No AI calls counted in December 2026 yet.", "Langfuse has no calls from before 14 November 2026.", "Some AI calls aren't counted yet" and its list, "The platform couldn't read the AI calls just now, because Langfuse, which records them, didn't answer." and "AI calls aren't counted on this platform. The team that runs the platform can turn this on."

## Help and tour, 17 Dec 2026 (issue #519)

Help and tour in the person menu starts a short tour that a new person does on the real app. It follows the team lead's choice of 25 Oct, the small card and the ring.

- **The card** sits at the bottom right and says one step. It moves to another corner when it would cover what the step points at.
- **The card never covers** Approve, Decline, a confirm button or an open menu. It moves first. Where no corner has room, as in a narrow window or at 200% zoom, it folds to one line with Show more, and folds again when the person goes back to the page. When an open menu fills the window, the card is out of sight until the menu closes.
- **While a page loads,** the card says only the step's name. It says nothing about the thing until it knows whether the thing is there.
- **The ring** sits on the real button or box. The page is never dimmed, and everything on it still works. The ring is not drawn while a menu is open over it.
- **A step ticks off when the person does it.** There is no Next button. Skip this step, Leave the tour and Start again are always there.
- **On another page,** the ring shows the way first, such as Home in the menu.
- **When there is nothing to point at,** such as no workflow yet, the card says so in plain words, and the step can be skipped.
- **Escape leaves the tour too.** An open menu, the Teams drawer or a dialog takes the first Escape, and the tour takes the next one.
- **Leaving keeps the place,** on the person's own device. Help and tour opens it again at the same step. Two tabs show the same step, and neither takes back what the other did.
- **No step asks anyone to send, approve, change or delete.** The furthest it goes is typing in the Planner's box and opening pages.

Each role has its own steps. A person with two roles gets both, and a step they share shows once.

| Step | Operator | Approver | Admin |
|---|---|---|---|
| Say what you want done | Yes | | |
| See what needs you | Yes | Yes | Yes |
| Read before you approve | | Yes | |
| Look at Teams | | Yes | |
| Open a workflow | Yes | Yes | |
| See what it has done | Yes | Yes | |
| See what it can do | Yes | | |
| Open Settings | | | Yes |
| See who can do what | | | Yes |
| Find the AI model | | | Yes |
| Find Act as | | | Yes, on a test environment |

"See what it can do" is in the app only, because the sketch's person menu has no What it can do.

Where to click: press the round initial, then Help and tour. View as Bob for the Approver's tour, and set Environment to Production to see the Admin's tour without Act as.

New words: each step's title above and the sentences on its card, "Step 1 of 8", "Done", "Skip this step", "Leave the tour", "Start again", "That’s the tour", "You did all 8 steps.", "You did 4 steps and skipped 1.", "To open it again, press your round initial, then Help and tour.", "It isn’t on this page right now. You can skip this step.", "Show more", "Show less" and, in the app only, "Help and tour didn’t load. Reload the page, then try again." The Teams drawer’s own note is now "Practice copy. Nothing reaches the real Teams. But Approve and Decline are real." It says so for everyone, in the tour or not.

## What changed since it last worked, 17 Dec 2026 (#516, step 3)

A stopped run's page says what changed since the workflow last worked, so a person who isn't technical knows where to look. It sits last in the AI troubleshooter's card, under the answers and their button, so no button moves when it is read. The code works it out from the platform's records. No AI model has a part in it.

- It names three kinds of change: a new version that went live, a connection that was changed (its address, account or key), and what the steps passed on. Each says when and who, where the platform recorded it. A change made in the platform’s settings says so and names nobody.
- How a new version's steps differ waits behind "More about this version".
- With no change found, it says so and names the system the stopped step calls. If something couldn't be checked, it says that instead, with why. It never calls an unknown "nothing changed". A key the settings took away or replaced after the stop is an unknown, since the old key may have stopped working before that.
- A workflow that never finished a run has nothing to compare, and the page says so.
- Everyone on the team reads the same lines. A test run doesn't have them, and neither do the side panel and the chat's card.

Where to click: open the page of the FastAPI release check's stopped run, then set What changed to each choice. "As the cause says" follows Why it stopped.

New words: "What changed since it last worked", "More about this version", "What we couldn’t check", "It last worked on 18 Nov, 08:00.", "Nothing we record changed since it last worked on 18 Nov, 08:00. Check GitHub next.", "Jira’s address was changed in the platform’s settings. We have no record of when.", "GitHub’s key was renewed in the platform’s settings on 18 Nov, 17:30.", "GitHub’s key was removed from the platform’s settings on 19 Nov, 09:10, after this run stopped, so we can’t tell if it matters here.", "We can’t tell if GitHub’s key was renewed in the platform’s settings.", "We don’t record when Confluence’s key is renewed in the platform’s settings. Check Confluence next.", "We don’t record when the Teams flow’s address is renewed in the platform’s settings. Check Teams next.", "We found no change since it last worked on 18 Nov, 08:00, but we couldn’t check everything." and "This workflow hasn’t worked yet, so there’s no earlier run to compare."

## Confluence your company hosts, and Google Sheets, 17 Dec 2026 (ADR 0078)

Both get the key form the other systems have, on Settings, Connections and in the chat. ADR 0078 is accepted. Both are built. Where an older section says any Operator adds a system, read Admin (ADR 0069).

- **Confluence** asks for a web address and an access token. An address at `atlassian.net`, or one that starts with `http://`, is refused on the form, before anything is sent. The card says our Read block only reads, and that n8n's own Confluence block can't reach this server.
- **Google Sheets** asks for a service account's email and its private key. There is no sign-in window any more. The card says to make an account for this alone, with no roles and no domain-wide delegation, and to share only the sheets workflows need with its email. This key can do more than a Slack token, so the card says so before anyone gives it. The key can be pasted with its line breaks or without them. Someone who pastes Google's whole key file is told which part to paste, and nothing is sent.
- **A Google Sheets step that isn't on the service account** says what to do next. With no key yet, an Admin adds Google Sheets. With a key added later, or after someone set the step to sign in with Google, a person opens it in n8n and presses Done. If someone sets a step back to a person's own Google sign-in, Done keeps the key, and the draft card says so.
- **What to know before giving the key** shows on the form and on the card, in four or five short lines. The last one says we tested it against a stand-in. It goes once a real server or account has answered and the evidence is saved.
- **ADR 0071 changes Confluence's form again.** The sketch draws that form. It asks for the address first, and adds two ways to connect at `atlassian.net`. A Confluence the company hosts keeps these fields and these four lines.
- **When the token ends** (ADR 0071, build step 6, 18 Dec 2026). The form asks for the day. An Admin can also say that it has none, or that they don't know. The platform never guesses. From 14 days before, the card says so and Needs you has one row, as a Jira key's does, until a new token is saved.

Where to click: Settings, Connections, then "Fix Confluence" and the address `wiki.codesparks.example`, or "Add a system" and Google Sheets. Set "Test connection" to Fails to see a refused key.

New words: "Access token", "Service account email", "Private key", "None. Our Read block only reads.", "Token end date", "Pick a day", "It has none", "I don’t know", "Day it ends", "The token ends on Mon 14 Dec. Add a new one before then.", "The token has no end date.", "Nobody said when the token ends, so no warning comes first.", "n8n has no Confluence key here. Our Read block reads Confluence.", "The platform’s settings name a Confluence already. Adding one here pauses the live workflows that read it, until they are deployed again.", "That isn’t a service account’s email. Paste client_email from Google’s key file. It ends in gserviceaccount.com.", "That’s more of Google’s key file than its key. Paste only the value of private_key, from BEGIN PRIVATE KEY to END PRIVATE KEY, with the dashes at both ends.", "That isn’t a whole private key. Copy the value of private_key from Google’s key file again, from BEGIN PRIVATE KEY to END PRIVATE KEY, with the dashes at both ends.", "Open it in n8n and press Done, and the platform sets it to sign in with the key on Settings, Systems. Share the sheet with the service account’s email.", "“Read the sheet” signs in with the key on Settings, Systems, not as a person. Share the sheet with the service account’s email." and the lines about each key.

## Read or Read and change, and the live workflows a key touches, 18 Dec 2026 (ADR 0071, #514)

- **What workflows may do.** Signing in to Confluence offers Read, and Read and change. Read is picked at first, or what the sign-in in use may do. A service account has no such choice, since Atlassian fixes its access. The test says what it may do.
- **Which live workflows it touches.** Changing any system's key first lists the live workflows that use it. No list shows when there are none.
- **It asks before it pauses any.** When the test finds another account, another address, or a sign-in that may do less, the form names the live workflows that would pause. Nothing is saved until the Admin says yes.

## An Admin removes a system's key, 18 Dec 2026 (ADR 0080, #514)

- **Remove key** is last on each card on Settings, Connections, and only an Admin sees it. It isn't in the chat.
- **It always asks first.** The question takes the place of the card's buttons. It names every live workflow that uses the system, and says where to end the key at the system itself.
- **In the app only:** a key from the platform's settings has no Remove button, and the card says why. If another workflow went live meanwhile, the question comes back with the new list.

Where to click: Settings, Connections, then "Remove key" on any card.

New words: "Remove key", "Remove Jira’s key?", "Keep the key", "Remove Jira’s key", "Jira’s key is removed.", "No live workflow pauses.", "The key still works at Jira until someone revokes it there.", "Atlassian still lists our app. The person who signed in as Support bot removes it under Connected apps in their Atlassian account.", "The service account’s credential still works at Atlassian. An Atlassian admin revokes it under Service accounts.", "The platform’s settings give Jira a key too. It is used again once this one is removed.", "Jira’s key is set in the platform’s settings, so it can’t be removed here.", "Confluence’s key was removed after this was pressed. Press Deploy to live again.", "Confluence: its key was removed" and "Any Admin can add, update, fix or remove a system."

## A change is read against the last approved version, 17 Dec 2026 (ADR 0074)

Built: the part of the app's page under the card, with what differs from the version in use and a link to the earlier approval. Built too: the decision card's What changed row starts from the last version an Approver approved, and not from the version in use. Its first line says which version that is, who approved it and when. Then come each edit, what can't be shown, and the versions that went live without an Approver since. Right after it comes each system that moved and each new one, on every kind of request. The Risk row says which risks are new.

- **Risk keeps every line.** New ones come first. An older one says it was there before, and whether its system’s address, account or key, or a step before it, changed. When a record is missing, it says we can’t tell.
- **The approval covers the whole version,** and a version that deletes or changes access still needs two Approvers.
- **On the page, one press away:** the whole version, what differs from the version in use, and the earlier approval.

Where to click: under "One decision card", set Asks about to A change or Never approved before.

New words: "What differs from version 6", "Version 6 was in use when this was sent.", "The last version an Approver approved is version 4. Bob and Dan approved it on 3 Nov 2026.", "Open that approval", "Its approval page wasn’t kept.", "Since version 4, approved by Bob and Dan on 3 Nov:", "The new value isn’t shown, because it may hold a secret.", "Versions 5 and 6 went live without an Approver.", "It was in version 4 too.", "2 differences from version 6 are on the page.", "It was in version 4 too, but GitLab’s address changed.", "It was in version 4 too, but a step before it changed.", "It was in version 4 too. We can’t tell if GitLab’s account is the same.", "Version 4’s risk level wasn’t recorded. By today’s rules it is high risk.", "No version of this workflow was approved before, so read all of it.", "The same as version 4, which Bob approved on 3 Nov.", "The risk rules changed since version 4 was approved. It counts as high risk now." and "We can’t compare this with version 4, so read all of it."

New words, once the card was built: "The rest of the address isn’t shown, because it may hold a secret.", "GitLab is new: https://gitlab.codesparks.example as gitlab-admin.", "Jira: was address and account not recorded, now https://acme.atlassian.net as ops@acme.test.", "It was in version 4 too, but the step itself changed.", "It was in version 4 too, but the workflow changed." (for a risk of the whole workflow), "It was in version 4 too, but the order its blocks run in changed." (or another setting of the workflow, such as the error workflow), "We can’t tell if its key is the same." (for a step whose system code can’t name), "Goes back to version 2, as it was. No Approver approved that version." and "Goes back to version 2, as it was. Bob approved that version on 12 Oct."

## What the local walk found, 18 Dec 2026

The app changed these after a walk of every flow on the local stack. The sketch is silent on most of them, so the app's words are the record.

- **Act as and n8n's password.** On the chosen person's row, the People tab says the link to set their n8n password is theirs alone. Open in n8n says the same.
- **Someone else's change.** A person who can't open n8n reads who has a change open and since when. Discard names whose change it is before it drops it.
- **A repository that moved** keeps its Needs you row, now with one action: "Use react/react" makes a new version that reads the new name, which goes live through Deploy to live. While it waits, the row says so and opens the workflow (ADR 0065, amended).
- **Waiting for approval.** Whoever may approve a draft finds it on Workflows too, in Home's words, and its row opens the approval.
- **Team defaults.** The Teams channel row's value is "The team’s channel".
- **A system the platform can't add** gets no "Add it in Settings, Systems" link on a draft.
- **The practice Teams drawer** dates a card older than this week.
- **AI usage** says why it shows nothing where Langfuse isn't set up.
- **A decided approval** keeps no Until row. **Run history** has its open arrow. An open change says "It’s open in n8n."

New words: "Set your password for n8n first. The link is on your row in Settings, People.", "Carol hasn’t set a password for n8n yet. Only Carol sees the link, on their own row in Settings, People.", "Only Carol sees the link to set it, when Carol signs in. n8n’s sign-in stays Carol’s under Act as.", "Carol is changing it in n8n since Wed 16 Dec, 14:48.", "Discard Carol’s change and its sandbox copy?", "Use react/react", "Use react/react makes a new version for Deploy to live.", "A new version that reads react/react waits for Deploy to live.", "A new version that reads react/react waits for an Approver.", "A new version that reads react/react is being deployed to live.", "facebook/react moved again since this change was made, so it can’t go live. Discard it, then use the new name.", "Reads react/react, the new name of facebook/react on GitHub.", "Needs your approval to go live.", "The team’s channel", "It’s open in n8n.", "Tested against a stand-in, not yet a real Microsoft account." and "AI calls aren’t counted here, because Langfuse, which records them, isn’t set up."

## A slow or failed read of a task, 21 Dec 2026 (C16)

When the Planner took too long to read a task, or couldn't read it, its fallback pointed at the Software watchlist, whatever the task was. Scenario C16 in `docs/handover/planner-development-plan.md` asks for an honest way on that fits the task. The platform has no reading of the task at that point, so it offers no starter now. The words say what happened, that nothing was done, and what Try again does. A missing or refused AI model keeps the Software watchlist, as before.

- A first failure keeps Try again as the main button, with Change it first and Build it with any n8n block.
- A second failure in a row for the same words, in the same chat, says so, and Change it first becomes the main button. Try again stays.

The sketch has no fallback answer, so its words are here.

New words: "The Planner took too long to read your task. Nothing was saved, started or sent. Try again sends the same words.", "The Planner couldn’t read your task just now. Nothing was saved, started or sent. Try again sends the same words.", "The Planner took too long again. Nothing was saved, started or sent. You can change your words first, or try them again." and "The Planner couldn’t read your task again. Nothing was saved, started or sent. You can change your words first, or try them again."

## Try again keeps the conversation, and a lost answer is told apart, 21 Dec 2026 (C10, C11)

Try again after a slow or failed read used to send the person's last words alone, with nothing before them. The Planner then read "Friday at 9 am" without the task it answered. An offline answer reads nothing, so the chat now passes over it: Try again, a changed request, or a second failure in a row all still carry the task and the question the person was answering. New chat still starts with nothing before it.

When no answer comes back at all, the platform may still have done what was asked, such as starting a draft. "That didn’t send. Try again." was not true then. Every turn now carries a key, and sending the same words again in the same chat reuses it, so the platform finds the draft that turn started rather than making a second. A refusal from the platform keeps the old words, because nothing happened.

New words: "No answer came back, so this may have gone through. Send it again to check. It won’t make a second draft."

## What they asked it never to do stays on the card, 21 Dec 2026 (ADR 0083, proposed, behind PLANNER_TASK_STATE)

With the Planner's task state on, a set-up card keeps the constraints the person stated, such as "Never post to Teams" or "Ask before creating it", rather than crossing them as things it can't do. Under the card, in the same plain text as "The rest of your request:", the chat lists them in the person's own words. When something on the card needs what a constraint rules out, the note beside it says so, so the person decides and nothing is dropped in silence (principle 4). The sketch has no such list. It adds no control: the card's own Ask an Approver step is where they keep or remove the step.

New words: "Kept as you said:" and "The Ask an Approver step sends the Approver a notice in Teams before the ticket is made. Keep the step and let that notice go, or remove the step."
