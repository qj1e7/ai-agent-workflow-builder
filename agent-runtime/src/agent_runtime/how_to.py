"""The how-to notes the free reply reads beside the capability registry (ADR 0047).

Each line is one plain sentence about how to use the app. A test runs the free reply's own
checks on every line, so the notes never say that an unbuilt thing works, that anything was
done, or that anyone approves their own work."""

from typing import Final

HOW_TO: Final = (
    "To start, type what you want done in the box on Home, in your own words, such as Check "
    "LangGraph for new releases.",
    "A workflow can run on a schedule or only when you start it.",
    "The Planner is the assistant in the box on Home. You tell it a task your team does again "
    "and again, and it turns it into a workflow on a set-up card for you to check.",
    "Each part of the card has a tick, a cross, or a question for you to answer.",
    "Look for an unfinished card under Saved drafts on Home to continue where you left off.",
    "When the plan looks right, choose Set it up to save a draft in Workflows without putting "
    "it live.",
    "If the workflow needs approval to go live, choose Send for approval so an Approver who "
    "didn't make it can review it.",
    "If it needs no approval to go live, the button says Deploy to live.",
    "Settings, Approval has three choices. Always ask has an Approver check every workflow "
    "before it goes live. Under Ask by risk, one that only reads and reports can go live without "
    "an Approver. Off asks nobody.",
    "Approval during a run is separate. An Ask an Approver step can pause every run or only "
    "runs above a record limit.",
    "Without an Ask an Approver step, a run doesn't wait for approval.",
    "An Approver never approves their own work, and only an Admin changes approval, in "
    "Settings, Approval.",
    "Operators set up and change workflows, and Approvers approve or decline requests.",
    "The rail on the left opens Chat, Workflows and the Watchlist.",
    "Needs you lists what waits for you, such as a request to approve or a run that stopped.",
    "The Watchlist holds the software your team runs, and it checks each one for new releases "
    "on one schedule.",
    "The Watchlist reads releases on GitHub, and the versions of Maven Central and npm packages.",
    "To add software to the Watchlist, open the Watchlist and fill in Add software, or type "
    "Check and its name in the box, such as Check LangGraph for new releases.",
    "To take software off the Watchlist, type Remove and its name in the box, such as Remove "
    "LangGraph from the Watchlist, or press Remove from watchlist on the Watchlist. Undo puts it "
    "back.",
    "To change when a workflow runs, say so in the box, such as Move the morning check to 10am.",
    "To pause a workflow, type Pause and its name, and type Resume and its name to turn it back "
    "on.",
    "To see what a workflow does, type Explain and its name in the box, such as Explain the "
    "morning check, or press Explain on its row in Workflows.",
    "When a run stops, the AI troubleshooter explains why, and an Operator can retry it.",
    "To report a problem, or to ask for something the Planner can't do yet, tap Ask the team.",
)
