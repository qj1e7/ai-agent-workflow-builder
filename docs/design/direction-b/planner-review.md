# The Operator reviews a plan before creating a draft

This extension to the Direction B workspace follows the conversational Planner
prototype. It covers a new plan on Home. The existing draft workspace takes
over when the Operator creates the draft. See [ADR 0086](../../adr/0086-the-planner-asks-for-endorsement-before-it-creates-a-draft.md).

## While collecting details

Keep the conversation centred. Start with the existing message box. The Operator
can say several things at once. The Planner asks one question about the next
decision. A short **Why ask?** explanation is available after the question. Leave
the message box usable throughout the conversation.

```text
  Kubernetes release check                       Chat  |  Chat + plan

                                      Watch Kubernetes releases.

  What should happen when there’s a new release?
  Why ask?

                          Open a Jira ticket after approval.
                          Check every weekday at 09:00.

  Which Jira project should receive the ticket?
  Why ask?

  ┌─────────────────────────────────────────────────────────────────┐
  │ Type a project key or reply in your own words…                  │
  │ Find project     Examples                                  Send │
  └─────────────────────────────────────────────────────────────────┘
  Discard plan                                               New chat
```

- Show one optional helper when precision matters. A picker changes only its
  own answer. Closing it keeps any unsent words. A time starts empty.
- **Chat + plan** opens the current details without scrolling through earlier
  answers. On a narrow window, switch between **Chat** and **Plan**.
- Show where an inferred choice came from. Ask which repository a search
  result means, even if the search found only one. Show the team time zone.
- If the Operator is unsure twice, offer a useful example or a pause.
- Keep restrictions visible. A Teams approval notice is distinct from an
  announcement. The Operator must deliberately allow a narrow exception.
  Changing the plan removes that permission.

## At review

Open the review as soon as the plan is complete. Show the source, effects,
destinations, time, approval step and what happens when there is nothing new.
A general draft can still need settings. Make that clear before the Operator
decides. Give an unsupported step a specific explanation and keep it open.

```text
  Chat                                   Review your plan

  Every Monday instead.                  Watch     kubernetes/kubernetes
                                         Action    Create a Jira ticket if newer
  I’ve kept the time and project.        Project   MOCK
                                         When      Monday 09:00 · Asia/Singapore
                                         Approval  Ask an Approver in Teams

  [ Reply or correct any detail ]        Change in chat      [ Create draft ]
```

Only the latest checked review offers **Create draft**. Edits, stale state and
unsent input must not endorse the version beneath them. A yes in chat is still
a message. Keep a lost response recoverable through **Check draft status**.
Show the saved draft as off and offer the existing way to open it. This step
never runs the workflow or authorizes deployment.

## Checks against the design principles

1. The Operator begins with the goal. One decision is in focus at a time.
2. Exact choices are optional. Matches, missing details and constraints are visible.
3. The server checks capability and timing. A side question keeps the current plan.
4. A distinct endorsement creates one inactive draft. Deployment keeps its own checks.
5. Progress, failure, retry and discard have visible outcomes. Earlier turns stay history.
6. Exercise typing, keyboard focus, Escape, reduced motion and small screens.
   Compare the number of questions for a sparse and a complete request. Use the
   resulting draft and absence of external writes as the completion check.
