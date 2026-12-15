"""The how-to notes the free reply reads beside the capability registry (ADR 0047).

Each line is one plain sentence about how to use the app. A test runs the free reply's own
checks on every line, so the notes never say that an unbuilt thing works, that anything was
done, or that anyone approves their own work."""

from typing import Final

HOW_TO: Final = (
    "To start, type what you want done in the box on Home, in your own words, such as Check "
    "LangGraph for new releases.",
    "A workflow is a task that runs again and again on a schedule, such as every Monday at 9am.",
    "The Planner is the assistant in the box on Home. You tell it a task your team does again "
    "and again, and it turns it into a workflow on a set-up card for you to check.",
    "Each part of the card has a tick, a cross, or a question for you to answer.",
    "An Operator can change any part of the card, then press Set up, which makes the workflow "
    "without putting it live.",
    "Before it is live, the workflow has one button, Send for approval. It checks the workflow "
    "first, then asks an Approver.",
    "A card you leave stays as a draft by itself. It shows on Workflows marked Draft, and "
    "opening it brings the card back to the chat.",
    "A workflow goes live only through Send for approval, which asks an Approver who didn't "
    "make it. When it needs no Approver, the button reads Deploy to live.",
    "Settings, Approval has three choices. Always ask has an Approver check every workflow "
    "before it goes live. Under Ask by risk, one that only reads and reports can go live without "
    "an Approver. Off asks nobody.",
    "A run waits for an Approver only at an Ask an Approver step. The card puts one before each "
    "write unless you ask for none.",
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
