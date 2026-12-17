# The AI usage page

Issue #520. An Admin sees how many AI calls each workflow made in a month and what they cost. The numbers come from Langfuse, which already records the calls (ADR 0050). The platform counts nothing again.

This page records what Langfuse knows today, what it doesn't, and what we decided. We checked it on 17 Dec 2026 against the source, the API reference and the price list of Langfuse 4.80.0, the version `deploy/compose.yaml` pins. We also read the traces our own code makes with the Langfuse Python SDK 5.2.0 and a fake model. We didn't check it against a running Langfuse, so do that once before you trust the page on a new deployment. [How to check it](#how-to-check-it-on-a-real-langfuse) says how.

## Does Langfuse know the price of our models?

For a model called by its plain name, yes. For a name with the gateway's `azure_ai/` in front, no.

Langfuse matches the model name a trace carries against patterns in its own price list, and works out the cost from the tokens when it stores the call. A trace carries the name in the provider's answer, which can differ from the name picked in Settings.

| Model name on the trace | Priced by Langfuse 4.80.0 |
|---|---|
| `claude-sonnet-5-5`, `claude-haiku-5-5`, `claude-opus-5-5`, `claude-haiku-4-5-20251001`, `claude-sonnet-4-6` | Yes |
| `anthropic/claude-…`, `global.anthropic.claude-…` | Yes |
| `gpt-5-mini`, `gpt-5.4-mini`, `openai/gpt-5.2`, `gemini-2.5-flash`, `gemini-3-flash-preview` | Yes |
| `azure_ai/claude-haiku-5-5` and every other `azure_ai/…` name | No |
| `azure/…`, `bedrock/…`, `vertex_ai/…`, `models/gemini-…` | No |
| A Claude 5.5 name with a date after it, such as `claude-sonnet-5-5-20260929` | No |
| Any Qwen model | No |

The AI Singapore gateway served both kinds in our own tests: `claude-sonnet-5-5` on 15 Nov 2026, and `azure_ai/claude-haiku-5-5` in the model bake-off. The Planner runs on `claude-sonnet-5-5` (ADR 0048), so its calls have a cost today.

The gateway publishes no prices. Langfuse uses the maker's list price, so every cost is an estimate, in US dollars. It is not the bill.

### What to add for a model with no price

Add a model definition in Langfuse. It is data in Langfuse's own database, not code or configuration in this repo, so it has to be added on each deployment.

- **By a person.** In Langfuse, open Settings, then Models, and add a definition with a match pattern such as `(?i)^azure_ai/claude-haiku-5-5$`, the unit `TOKENS`, and the prices per token for input, output, cache write and cache read.
- **By a step that is safe to run again.** Read `GET /api/public/models`, and send `POST /api/public/models` only for a pattern that isn't there. ADR 0050 plans a setup script for the score configs. That script is the place for it. It isn't built, and this change doesn't build it.

A definition counts only for calls stored after it was added. Earlier calls keep no cost, and the page goes on saying so.

The page names each model with no price, so an Admin knows which definition to add.

ADR 0032 expected a price list in git for this page. Langfuse came later and has a list of its own, so the platform keeps none.

## What ties a call to a workflow

No new trace field is needed. Each call carries its trace's name and session.

| Trace name | Session | What the page shows |
|---|---|---|
| `agent-run` | Our run id | The workflow. The platform looks the run up in its own database. The Software watchlist's summary is one of these. |
| `fix` | The id of the stopped run it mends | The workflow, the same way |
| `planner-turn` | The chat's id | "Planner chat", a line of its own. Most chats happen before a workflow exists. |
| `Execute evaluator: …`, in Langfuse's environment `langfuse-llm-as-a-judge` | None | "Checking the Planner's answers", a line of its own |
| Anything else: `workflow-draft`, `workflow-explain`, `agent-draft`, `agent-choice`, `practice-cases`, `practice-explain`, `stop-cause`, `refinement`, `model-test`, and any name added later | None, or a draft's id for `refinement` | "Not tied to a workflow", a line of its own |

These jobs mostly happen before a workflow exists, or carry no id that names one. A run the platform doesn't know, such as one from before a restore, also goes under "Not tied to a workflow". Nothing is spread across the workflows, and the total is the sum of the lines.

The judge scores a share of the Planner's answers, and ADR 0050 expects it to cost about as much as the Planner's chat. Langfuse makes those calls itself and traces them in an environment of its own. It prices them like any other call, and its price list has the judge's model, `claude-opus-5-5`. A Langfuse project has one judge, so when several environments share the project, the line holds the judge's calls for all of them. The judge isn't set up yet. Until it is, the page has no such line.

## What Langfuse never sees

Since #583 the agent runtime traces every model call it makes (ADR 0050, amended 17 Dec 2026). n8n's own AI blocks call the model without the agent runtime, so neither Langfuse nor the page has those calls.

Langfuse also traces what a teammate tries inside Langfuse itself, such as a prompt experiment, in other environments of its own. Those calls aren't the platform's, so the page leaves them out and says so in the same list.

The page lists both under the table, so nobody takes its total for the whole spend. It lists a third gap there. Drafting, explaining, practising and fixing a workflow, the Software watchlist's summaries, and model tests, left no trace before #583. So a month from before this page was added shows less than was spent.

Two smaller gaps have no line on the page. When a fix runs out of time with a model call still going, Langfuse misses that call. And the agent runtime stops recording new calls while more than 1,024 traces are open, or when a trace won't start.

## How the page stays honest

- **Langfuse is off.** It is off by default on Azure. The page says AI calls aren't counted on this platform, and shows no table and no zero.
- **Langfuse doesn't answer.** The page says so, with Try again. A failed read is never kept, so Try again asks Langfuse again. The month picker stays, so an Admin can pick another month.
- **A call with no cost.** The page counts it: "Cost not known for 12 calls". It never shows US$0.00 for it. Langfuse gives no cost to a model it has no price for, and to a call that failed.
- **The month is still going.** The month reads "December 2026, so far".
- **The month started before the first call Langfuse has.** The page says "Langfuse has no calls from before 14 November 2026." This covers a month before tracing was switched on. A day whose traces are gone still counts, because platform-api saves its totals before it deletes them (ADR 0050).

Langfuse adds up costs for a group of calls, and it can't say which calls in the group had none. A group is one run or one chat, with one model. When the cheapest call in a group cost nothing, the platform counts the whole group as not known. The total still holds every cost Langfuse worked out, so it equals Langfuse's own total. The difference shows only for a run or chat that was going on while a price was added.

Tokens written to Claude's cache count once. The trace has them twice, whole as `cache_creation_input_tokens` and split by how long they are kept, as `cache_creation_ephemeral_5m_input_tokens` and `cache_creation_ephemeral_1h_input_tokens`. Langfuse's own "input tokens" adds up every name with "input" in it, so for a call that wrote 5,000 tokens and sent 300 more it says 10,300. The platform asks for the tokens by name instead and leaves the split out, so it says 5,300, and the page can show fewer tokens than Langfuse's own dashboard. The cost was never affected, because Langfuse has a price only for the whole.

## What the platform reads, and what it doesn't

`GET /api/v1/settings/ai-usage?month=2026-12` answers only an Admin. It uses the Settings check from #517.

- It reads days older than 60 days from PostgreSQL, where platform-api saved their totals, and the rest from Langfuse. A month that is wholly saved shows even when Langfuse doesn't answer. A price added in Langfuse later doesn't change a saved day.
- It asks Langfuse's metrics API for counts and sums. It never asks for a prompt, an answer or a person.
- The Langfuse keys stay in the platform API. They are in no answer and no log line.
- It takes this month or one of the 12 before it, the months the picker can offer. Any other month gets a 422, and Langfuse isn't asked.
- Reading a month takes five small questions to Langfuse and has 10 seconds in all. They are the first day, then the calls and the tokens, for the platform and for the judge. The answer is kept for a minute and shared, so ten Admins asking at once make one read.
- Months follow the team's time zone.
- It counts the calls of its own `LANGFUSE_TRACING_ENVIRONMENT`, and the judge's. On Azure that is `azure-dev`, the one agent-runtime sends. A platform without the setting counts every environment but Langfuse's own, and the judge's.

Langfuse returns at most 1,000 rows. When a month has more than that, the platform splits the month in half and asks again, so it drops no run.

Tokens by name are the measure `usageByType` and the dimension `usageType`. They are in Langfuse 4.80.0's source and its dashboards use them, but its API reference doesn't list them. Check them again when you upgrade Langfuse. If they are gone, the page says the calls couldn't be read, and never shows a wrong number.

## Where it sits on the screen

It is a section on Settings, Advanced, right under AI model, and only an Admin sees it.

We decided against a tab of its own. ADR 0066 cut Settings to three tabs. The question "what does the model cost?" comes up where the model is chosen, so it sits there. We also decided against a place on Home or in the live activity view, since the number matters about once a month.

The section has one table and one month picker, and no chart. An Admin needs to compare a few workflows, which a sorted column does.

## How to check it on a real Langfuse

1. Start the stack with the `langfuse` profile, set the three Langfuse settings, and save a model in Settings.
2. Ask the Planner one question, and run one workflow that has an AI step.
3. Open Settings, Advanced, AI usage as an Admin. Both lines show, and the total equals the cost on Langfuse's own dashboard for the month.
