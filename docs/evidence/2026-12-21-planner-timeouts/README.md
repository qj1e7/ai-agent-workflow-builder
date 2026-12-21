# Planner timeouts: what the code and a simulation show

21 Dec 2026. Made on branch `fix/planner-timeouts` and merged into `feat/planner-conversation`. The progress and handover note is `docs/handover/planner-development-progress.md`.

The question is why the Planner's reading of a task timed out on 20 Dec (`TaskRead: the model call failed: OpenAITimeoutError` at 18:22:59.586 and 18:23:57.444 UTC, each followed within 12 ms by a 200 with the offline answer, on a runtime with a 12 second read timeout). Nothing here touched the real model or gateway. Everything was measured against a fake gateway on a local socket, through the runtime's real route and real model client. The real measurement is left to the laptop, with the script in section 6.

## In short

- **Each incident was one call that got no answer within 12 seconds.** A slow call is never asked again, so it logs one line and returns the offline answer at once, as on 20 Dec. Only three things the simulation can do give that: the first byte comes later than the wait, the headers come and the body comes later than the wait, or the connection is never accepted. The old log line named only `OpenAITimeoutError` for all three. A refused connection, a dropped one, a 429 and a 5xx all log twice, 1.5 seconds apart, so they don't match.
- **The log line format shows the runtime was in rules mode.** The AI-led Planner logs `ai_led: the reading failed`, and its reading waits 8 seconds whatever the setting says.
- **There are no hidden retries.** Every call is built with `max_retries=0`. The fake gateway saw one request for each try, a 500 included.
- **A turn could outlast platform-api's 35 second wait.** The retry that #642 added, followed by the question lane, the free reply and its verifier, took 36.7 to 44.8 seconds in the simulation. The person then saw the offline answer while the runtime went on calling the model. This is fixed: a turn's calls now share a 32 second turn limit.
- **The cause is now visible.** Each failed call logs one of 13 kinds of failure, such as `read_timeout`, `connect_timeout` or `rate_limited`. The runtime counts each offline answer by that kind, and the existing Grafana panel shows it.
- **What the evidence can't show** is where the 12 seconds went: the model, the gateway's queue, the corporate proxy or the connection. That needs the real gateway, so the laptop has to measure it.

## 1. Timing budget of one typed turn

### Rules mode (the default)

| Call | When it runs | Its wait | Asked again |
|---|---|---|---|
| `TaskRead`, the reading | Every turn | 8 s, or `PLANNER_READ_TIMEOUT_SECONDS` (1 to 25) | Once, after 1.5 s, when it failed, was unreachable or didn't parse. Never when it was too slow |
| `QuestionReply`, the question lane | When the reading points there (ADR 0042) | 8 s | No. When it fails, the first answer stands |
| `ReplyEnvelope`, the free reply | At a dead end (ADR 0047) | 8 s | No |
| `Verdict`, the verifier | After a free reply | 8 s | No. When it fails, the reply is never shown |

- **The model client:** `ChatOpenAI` with `max_retries=0`. The library's own defaults (2 retries, a 600 second wait) are never used.
- **The four waits:** connect, read, write and pool are each set to the call's wait. The read wait covers each read from the socket, not the whole answer (section 2, the trickle case).
- **The name lookup:** the address guard looks up the gateway's name (`getaddrinfo`) before every request, and no wait covers that lookup.
- **The worst totals before this branch:**
  - 8 + 1.5 + 8 + 8 + 8 + 8 = 41.5 s at the default.
  - 12 + 1.5 + 12 + 24 = 49.5 s at 12 s, as on 20 Dec.
  - 25 + 1.5 + 25 + 24 = 75.5 s at the top of the setting.
- **platform-api's limit:** it waits 35 seconds (`ANSWER_LIMIT_SECONDS`) for the facts read and the runtime's answer together. Its docstring counted four calls of 8 seconds and left out both the retry and the setting.

### AI-led mode

| Call | When it runs | Its wait | Asked again |
|---|---|---|---|
| `TaskRead`, the reading | Every turn, beside the lead | 8 s, whatever `PLANNER_READ_TIMEOUT_SECONDS` says | No |
| The lead | Every turn | 10 s | A second lead when the first call can't be used |
| `Verdict` | After each reply the lead writes | 8 s | No |
| `TaskRead` again | When `set_up_workflow` joins earlier messages | 8 s | No |

- **The worst total from the code:** 10 + 8 + 10 + 8 = 36 s. That is a lead whose reply the verifier refuses, then a second lead whose reply is checked again. The simulation didn't reach it, because its verifier never refuses.
- **When the reading fails, the turn is offline even if the lead answered.** The turn also waits for the lead to finish first. With a 13 second gateway, the reading failed at 8.1 s and the turn ended at 10.1 s.

### Request size

Measured from what the fake gateway read:

| Call | Bytes sent |
|---|---|
| `TaskRead` | 18,837 to 18,910 |
| `QuestionReply` | 3,088 |
| `ReplyEnvelope` | 13,693 |
| `Verdict` | 6,979 |
| AI-led lead | 20,426 to 20,812 |

- **What makes up a `TaskRead`:** the system prompt (`ANSWER_SYSTEM`) is 9,749 characters (1,777 words) and the `TaskRead` schema 9,135 characters. That is about 5,000 tokens in. The answer is 440 to 600 characters, about 150 to 200 tokens.
- **The request's fields:** `messages`, `model`, `tools`, a forced `tool_choice`, `parallel_tool_calls: false` and `stream: false`. There is no `max_tokens`, so the gateway picks one.
- **Is that a lot?** It is a modest request. A cloud model should answer it in a few seconds, so 12 seconds or more points at time spent outside the model's writing (section 4).

### Calls that run without need

- **A 504 is asked again.** A 504 means the gateway already waited for its upstream, so a second try doubles the wait. It is still retried; the turn limit now caps the cost.
- **The verifier ran even when no time was left for it.** Now it is skipped, and the free reply falls back as it does when the verifier fails.
- **In AI-led mode, the lead runs on after the reading has failed.** Its answer is thrown away. That cost 2 seconds at most in the simulation, so it was left alone.

## 2. Simulation

**How it runs:**

- `agent-runtime/tests/fake_gateway.py` is an OpenAI-compatible server on a local socket. It can wait before the first byte, wait between the headers and the body, send the body in slow pieces, drop the connection, or answer a status. Two helpers give an address that refuses connections and one that never accepts them.
- `agent-runtime/tests/simulate_planner_timeouts.py` posts to the runtime's real `/v1/planner/answer` route. Each call goes through the real `ChatOpenAI`, `httpx2` and the address guard.

**The two scenarios:**

- **jira** is a typed task that needs one reading.
- **four_calls** is "what's the weather today?" with facts. It runs the reading, the question lane, the free reply and the verifier.

**The columns:**

- "Requests" counts the HTTP requests the gateway read. A refused connection reaches no request, so it counts 0.
- "Person sees" is what platform-api would show, using its own mapping from `_typed`. It shows offline when the runtime took more than 35 s. That check leaves out the time around the runtime's turn, which was 0.76 to 1.21 s on 20 Dec, so a turn over about 33.8 s was already at risk.
- "reply" after the turn limit is the free reply's own fallback, a question back or I didn't follow that, never the model's unchecked words.

To run it, from `agent-runtime`:

```
uv run python -m tests.simulate_planner_timeouts --mode rules --out rules.jsonl
uv run python -m tests.simulate_planner_timeouts --mode rules --read-timeout 12
uv run python -m tests.simulate_planner_timeouts --mode ai_led
```

Before is `feat/planner-conversation` at `2a431541`. After is this branch. In each cell, the numbers are seconds, then requests, then what the person sees.

### Rules mode, 8 second reading

| Scenario | Gateway does | Before | After | After, the log's kind |
|---|---|---|---|---|
| jira | answers at once | 0.3, 1, setup_card | 0.4, 1, setup_card | none |
| jira | first byte after 1 s | 1.1, 1, setup_card | 1.1, 1, setup_card | none |
| jira | first byte after 5 s | 5.1, 1, setup_card | 5.1, 1, setup_card | none, and "answered after 5.1 s of its 8 s" |
| jira | first byte after 9 s | 8.1, 1, offline, too_slow | 8.1, 1, offline, too_slow | read_timeout |
| jira | first byte after 13 s | 8.1, 1, offline, too_slow | 8.1, 1, offline, too_slow | read_timeout |
| jira | first byte after 40 s | 8.1, 1, offline, too_slow | 8.1, 1, offline, too_slow | read_timeout |
| jira | headers at once, body after 1 s | 1.1, 1, setup_card | 1.1, 1, setup_card | none |
| jira | headers at once, body after 5 s | 5.1, 1, setup_card | 5.1, 1, setup_card | none |
| jira | headers at once, body after 9 s | 8.1, 1, offline, too_slow | 8.1, 1, offline, too_slow | read_timeout |
| jira | headers at once, body after 13 s | 8.1, 1, offline, too_slow | 8.1, 1, offline, too_slow | read_timeout |
| jira | headers at once, body after 40 s | 8.1, 1, offline, too_slow | 8.1, 1, offline, too_slow | read_timeout |
| jira | body in 8 pieces, 5 s apart | 40.2, 1, offline (35 s limit) | 40.1, 1, offline (35 s limit) | none, and "answered after 40.1 s of its 8 s" |
| jira | drops the connection | 1.6, 2, offline, trouble | 1.6, 2, offline, trouble | connection_dropped, twice |
| jira | refuses the connection | 1.6, 0, offline, trouble | 1.7, 0, offline, trouble | connect_failed, twice |
| jira | never accepts the connection | 8.1, 0, offline, too_slow | 8.1, 0, offline, too_slow | connect_timeout |
| jira | 429 | 1.6, 2, offline, trouble or model_failing | 1.6, 2, offline, trouble or model_failing | rate_limited, twice |
| jira | 500 | 1.6, 2, offline, trouble or model_failing | 1.6, 2, offline, trouble or model_failing | provider_error, twice |
| jira | 504 | 1.7, 2, offline, trouble or model_failing | 1.7, 2, offline, trouble or model_failing | gateway_timeout, twice |
| four_calls | answers at once | 0.2, 4, reply | 0.3, 4, reply | none |
| four_calls | every call after 7 s | 28.2, 4, reply | 28.2, 4, reply | none |
| four_calls | 1st drops after 7 s, then every call after 7 s | **36.7, 5, offline (35 s limit)** | **32.1, 5, reply** | connection_dropped. Turn limit: Verdict given 2.3 s, falls back |
| four_calls | 1st 504 after 7 s, then every call after 7 s | **36.8, 5, offline (35 s limit)** | **32.1, 5, reply** | gateway_timeout. Turn limit: Verdict given 2.3 s, falls back |
| four_calls | reading after 11.5 s, others after 7.5 s | 8.1, 1, offline, too_slow | 8.1, 1, offline, too_slow | read_timeout |
| four_calls | 1st drops after 11 s, then reading after 11 s, others after 7 s | 8.1, 1, offline, too_slow | 8.2, 1, offline, too_slow | read_timeout |

### Rules mode, 12 second reading (as on 20 Dec)

| Scenario | Gateway does | Before | After | After, the log's kind |
|---|---|---|---|---|
| jira | answers at once | 0.3, 1, setup_card | 0.3, 1, setup_card | none |
| jira | first byte after 1 s | 1.1, 1, setup_card | 1.1, 1, setup_card | none |
| jira | first byte after 5 s | 5.1, 1, setup_card | 5.1, 1, setup_card | none |
| jira | first byte after 9 s | 9.1, 1, setup_card | 9.1, 1, setup_card | none, and "answered after 9.1 s of its 12 s" |
| jira | first byte after 13 s | 12.1, 1, offline, too_slow | 12.1, 1, offline, too_slow | read_timeout |
| jira | first byte after 40 s | 12.1, 1, offline, too_slow | 12.1, 1, offline, too_slow | read_timeout |
| jira | headers at once, body after 1 s | 1.1, 1, setup_card | 1.1, 1, setup_card | none |
| jira | headers at once, body after 5 s | 5.2, 1, setup_card | 5.1, 1, setup_card | none |
| jira | headers at once, body after 9 s | 9.1, 1, setup_card | 9.1, 1, setup_card | none |
| jira | headers at once, body after 13 s | 12.1, 1, offline, too_slow | 12.1, 1, offline, too_slow | read_timeout |
| jira | headers at once, body after 40 s | 12.1, 1, offline, too_slow | 12.1, 1, offline, too_slow | read_timeout |
| jira | body in 8 pieces, 5 s apart | 40.1, 1, offline (35 s limit) | 40.1, 1, offline (35 s limit) | none, and "answered after 40.1 s of its 12 s" |
| jira | drops the connection | 1.6, 2, offline, trouble | 1.7, 2, offline, trouble | connection_dropped, twice |
| jira | refuses the connection | 1.7, 0, offline, trouble | 1.6, 0, offline, trouble | connect_failed, twice |
| jira | never accepts the connection | 12.1, 0, offline, too_slow | 12.1, 0, offline, too_slow | connect_timeout |
| jira | 429 | 1.6, 2, offline, trouble or model_failing | 1.7, 2, offline, trouble or model_failing | rate_limited, twice |
| jira | 500 | 1.6, 2, offline, trouble or model_failing | 1.7, 2, offline, trouble or model_failing | provider_error, twice |
| jira | 504 | 1.6, 2, offline, trouble or model_failing | 1.7, 2, offline, trouble or model_failing | gateway_timeout, twice |
| four_calls | answers at once | 0.2, 4, reply | 0.2, 4, reply | none |
| four_calls | every call after 7 s | 28.2, 4, reply | 28.2, 4, reply | none |
| four_calls | 1st drops after 7 s, then every call after 7 s | **36.7, 5, offline (35 s limit)** | **32.1, 5, reply** | connection_dropped. Turn limit: Verdict given 2.3 s, falls back |
| four_calls | 1st 504 after 7 s, then every call after 7 s | **36.8, 5, offline (35 s limit)** | **32.1, 5, reply** | gateway_timeout. Turn limit: Verdict given 2.2 s, falls back |
| four_calls | reading after 11.5 s, others after 7.5 s | 34.2, 4, reply, but over the limit once the facts read is added | 32.1, 4, reply | Turn limit: Verdict given 5.3 s, falls back |
| four_calls | 1st drops after 11 s, then reading after 11 s, others after 7 s | **44.8, 5, offline (35 s limit)** | **32.0, 4, reply** | connection_dropped. Turn limit: ReplyEnvelope given 1.4 s, falls back |

### AI-led mode

The AI-led reading always waits 8 s, so `--read-timeout` doesn't apply. Requests are the lead's and the reading's together.

| Scenario | Gateway does | Before | After | After, the log's kind |
|---|---|---|---|---|
| jira | answers at once | 0.3, 2, setup_card | 0.4, 2, setup_card | none |
| jira | first byte after 1 s | 1.1, 2, setup_card | 1.1, 2, setup_card | none |
| jira | first byte after 5 s | 5.1, 2, setup_card | 5.1, 2, setup_card | none |
| jira | first byte after 9 s | 9.1, 2, offline, too_slow | 9.1, 2, offline, too_slow | read_timeout (the reading) |
| jira | first byte after 13 s | 10.1, 2, offline, too_slow | 10.1, 2, offline, too_slow | read_timeout, the reading and the lead |
| jira | first byte after 40 s | 10.1, 2, offline, too_slow | 10.1, 2, offline, too_slow | read_timeout, the reading and the lead |
| jira | headers at once, body after 1 s | 1.1, 2, setup_card | 1.1, 2, setup_card | none |
| jira | headers at once, body after 5 s | 5.1, 2, setup_card | 5.1, 2, setup_card | none |
| jira | headers at once, body after 9 s | 9.1, 2, offline, too_slow | 9.1, 2, offline, too_slow | read_timeout (the reading) |
| jira | headers at once, body after 13 s | 10.1, 2, offline, too_slow | 10.1, 2, offline, too_slow | read_timeout, the reading and the lead |
| jira | headers at once, body after 40 s | 10.1, 2, offline, too_slow | 10.1, 2, offline, too_slow | read_timeout, the reading and the lead |
| jira | body in 8 pieces, 5 s apart | 40.1, 2, offline (35 s limit) | 40.1, 2, offline (35 s limit) | none |
| jira | drops the connection | 0.1, 2, offline, trouble | 0.1, 2, offline, trouble | connection_dropped, both |
| jira | refuses the connection | 0.1, 0, offline, trouble | 0.1, 0, offline, trouble | connect_failed, both |
| jira | never accepts the connection | 10.1, 0, offline, too_slow | 10.1, 0, offline, too_slow | connect_timeout, both |
| jira | 429 | 0.1, 2, offline, trouble or model_failing | 0.1, 2, offline, trouble or model_failing | rate_limited, both |
| jira | 500 | 0.1, 2, offline, trouble or model_failing | 0.1, 2, offline, trouble or model_failing | provider_error, both |
| jira | 504 | 0.1, 2, offline, trouble or model_failing | 0.1, 2, offline, trouble or model_failing | gateway_timeout, both |
| four_calls | answers at once | 0.1, 3, reply | 0.1, 3, reply | none |
| four_calls | every call after 7 s | 14.1, 3, reply | 14.2, 3, reply | none |
| four_calls | 1st drops after 7 s, then every call after 7 s | 7.1, 2, reply | 7.2, 2, reply | connection_dropped (the lead) |
| four_calls | 1st 504 after 7 s, then every call after 7 s | 7.1, 2, reply | 7.2, 2, reply | gateway_timeout (the lead) |
| four_calls | reading after 11.5 s, others after 7.5 s | 8.1, 2, offline, too_slow | 8.1, 2, offline, too_slow | read_timeout (the reading) |
| four_calls | 1st drops after 11 s, then reading after 11 s, others after 7 s | 10.1, 2, offline, too_slow | 10.1, 2, offline, too_slow | read_timeout, the reading and the lead |

**What the tables show:**

- **Before, every timeout logged the same thing.** A connect timeout and a read timeout both logged `OpenAITimeoutError`. A 429 and a 504 logged `OpenAIRateLimitError` and `OpenAIAPIError`, with no status in rules mode.
- **A slow body behaves like a slow first byte.** The read wait is per read, so a gateway that sends headers and then stalls fails the same way.
- **A trickled body is not cut.** In the trickle case the body came in 8 pieces, 5 s apart, so no single read waited 8 s. The call ran 40 s, the runtime answered, and platform-api had already shown offline. The log now flags it ("answered after 40.1 s of its 8 s"). It was not fixed, because nothing shows the real gateway does this (section 5).

## 3. How a failure is classified now

`agent_runtime/call_failures.py` names the kind of each failure. It reads the error's HTTP status first, then the type of each error in the chain the client wraps. It never reads the provider's words.

| Kind | What happened | How it shows in the old log |
|---|---|---|
| `connect_timeout` | No connection within the wait, as through a proxy or a network that drops packets | `OpenAITimeoutError` |
| `read_timeout` | Connected, then no byte within the wait, before the headers or between pieces of the body | `OpenAITimeoutError` |
| `other_timeout` | The write or pool wait ran out, or the client gave no detail | `OpenAITimeoutError` |
| `connect_failed` | The connection was refused, or TLS failed | `OpenAIConnectionError` |
| `connection_dropped` | The other side closed the connection mid-answer | `OpenAIConnectionError` |
| `address_refused` | Our address guard refused the gateway's address, or couldn't look its name up | the guard's own error |
| `gateway_timeout` | Status 504 or 408 | `OpenAIAPIError` |
| `rate_limited` | Status 429 | `OpenAIRateLimitError` |
| `gateway_refused` | Another 4xx, such as a refused key | the client's status error |
| `provider_error` | Another 5xx | `OpenAIAPIError` |
| `unusable_answer` | An answer that doesn't fit the schema | its own line |
| `turn_limit` | The turn had less than 1 s left, so the call wasn't made | new |
| `ours` | Anything else: a fault in our own code | the error's type |

**Where the kind shows:**

- **A line for each failed call.** For example, `TaskRead: the model call failed: read_timeout (OpenAITimeoutError) after 12.1 s, try 1 of 2`. In AI-led mode: `ai_led: the reading failed: rate_limited (OpenAIRateLimitError) (status 429, rate_limit_error) after 0.1 s`.
- **A line for a slow call that still answered**, when it took over half its wait. For example, `TaskRead: answered after 9.1 s of its 12 s`.
- **A line for a call the turn limit cut short.** For example, `Planner turn: a model call gets 2.3 s of its 8 s`.
- **One line at the end of each turn.** For example, `Planner turn (rules) took 12.1 s and 1 model calls: the offline answer, too_slow, read_timeout`.
- **A counter.** The runtime's `wab_planner_offline_answers_total{kind}` counts each offline answer by the kind of the reading's last failure. Every kind starts at 0, so the label set stays fixed. The runtime's wire answer to platform-api is unchanged: its models forbid extra fields, so a new field would break platform-api.
- **Grafana.** The panel "Planner fallback replies in 10 minutes" on the platform-api dashboard draws a line for each kind above zero ("Runtime: read_timeout"), beside the platform's own total. Only the total includes platform-api's own 35 s limit and a runtime that doesn't answer. The panel is the same size, and there is no new dashboard.

**What never goes in a log line:** prompts, keys, the provider's message, and anything about the person. The tests check that the key and the provider's message never appear.

## 4. Root cause: what the evidence shows and what it can't

**What it shows:**

1. **The incident was one try that got nothing in 12 s.** A `too_slow` is never asked again. The 200 came 12 ms after each line, so each turn made one call that hit the 12 s wait. In the simulation only three faults look like that: a first byte later than the wait, a body later than the wait, or a connection never accepted.
   - The two turns took 12.76 and 13.21 s end to end (`2026-12-21-desktop-review.md`). With nothing after the timeout but 12 ms, the other 0.76 and 1.21 s came before the wait ran out: the trip, the facts read, the name lookups and, for a read timeout, the time to connect.
2. **It was not a status from the gateway.** A 429, 500, 502 or 504 has its own error type, and is asked again 1.5 s later, so it logs two lines. The incident logged one.
3. **It was not a refused or dropped connection.** Those log `OpenAIConnectionError` and are asked again.
4. **It was not the client retrying behind our back.** With `max_retries=0`, the gateway saw one request for each try.
5. **It was not platform-api's 35 s limit.** That gives no runtime line and takes 35 s.
6. **The runtime was in rules mode.** The line's format is the one `ask_model` writes.
7. **The request is modest.** About 5,000 tokens go in and 150 to 200 come out. A cloud model writes that in a few seconds. Waiting 12 s for the first byte means time went somewhere other than the model's writing:
   - a queue at the gateway or the provider;
   - reasoning the gateway turns on by default;
   - the proxy holding the connection;
   - a slow TLS handshake through the proxy (a connect timeout).

**What it can't show:**

- **Which of those it was.** The old log can't separate a connect timeout from a read timeout.
- **How often it happens.** Two incidents give no rate.
- **Whether the gateway answers a repeated prompt from its store.** `scripts/p95.py` notes it does. If so, a first-time prompt is slower than an eval rerun suggests.
- **How long the name lookup took.** No wait covers it, and it adds to a turn without raising this error.

**What it would take:** the real gateway from the laptop, with the script in section 6 and the new log lines.

## 5. What changed, and what didn't

**Changed:**

- **The kinds of failure.** `agent_runtime/call_failures.py` is new. `ask_model` (`drafting.py`) and the AI-led reading and lead (`planner_led.py`) log the kind, the time taken and the try, and note the kind for the turn.
- **The turn limit.** `agent_runtime/turn_time.py` gives a turn's calls 32 s in all. Each call waits at most what is left. A call with under 1 s left isn't made and fails as a slow call does, into the fallback each part already has. The verifier is never skipped silently: without it the free reply falls back.
  - **Why 32 s:** platform-api waits 35 s. On 20 Dec the two turns took 12.76 and 13.21 s end to end with a 12 s reading, so 0.76 and 1.21 s went to the trip, the facts read and the runtime's own work. 32 s leaves 3 s, room for twice that.
  - **What the simulation showed:** the five turns over 35 s now end at 32.0 to 32.1 s with an answer.
  - **Per-call waits are unchanged:** 8 s, 10 s and `PLANNER_READ_TIMEOUT_SECONDS`.
- **The route.** `api.py` runs the turn under the clock, logs the turn line, and counts offline answers by kind.
- **Monitoring.** The Grafana panel gained a second query on the existing counter's name, from agent-runtime. ADR 0073's metrics table has a row for it. `GLOSSARY.md` has Turn limit and Call failure. The docstring of platform-api's `ANSWER_LIMIT_SECONDS` points at the turn limit.
- **The measurement tools.** The fake gateway, the simulation and the laptop script, each with tests.

**Left alone, with the reason:**

- **No timeout value changed.** No measurement shows what the real gateway needs. With the turn limit in place, raising `PLANNER_READ_TIMEOUT_SECONDS` no longer risks platform-api's 35 s. It only leaves less time for the calls after the reading, which then fall back. So the laptop's numbers can decide it safely.
- **A trickled body is not cut.** A total deadline would need a streaming read or a watchdog. The script's `total_s` minus `headers_s` shows whether the real gateway ever does this.
- **The AI-led reading still ignores the setting and isn't retried.** Nothing points at AI-led mode for the incident.
- **AI-led mode still waits for the lead after the reading failed.** That costs 2 s at most.
- **The name lookup still has no wait.** The script measures it as `dns_s`.

## 6. Steps for the laptop

These steps run with the real gateway and your own key. Nothing is pushed, and nothing changes the stack's settings.

1. **Start the stack from this branch.** `git checkout feat/planner-conversation`, then start it as usual with `scripts/up.sh`. That rebuilds agent-runtime, and adds `deploy/compose.proxy-ca.yaml` when `deploy/local-certs/ca-bundle.pem` exists, as it should behind the company proxy. The script refuses to run on an image from before this branch.
2. **Put the gateway and key in the shell, keeping the key off screen and out of history:**

   ```
   export AGENT_MODEL_BASE_URL=https://<the gateway>/v1
   read -rs AGENT_MODEL_API_KEY && export AGENT_MODEL_API_KEY
   ```

   If the gateway's host is in a private network, also export `AGENT_MODEL_PRIVATE_HOSTS` as the runtime has it.
3. **Run four measurements, a few minutes apart.** Each line runs the runtime's own reading call from inside the agent-runtime container, so it takes the runtime's network path and certificates:

   ```
   scripts/planner-latency.sh --count 20 > taskread.csv
   scripts/planner-latency.sh --count 10 --shape tiny > tiny.csv
   scripts/planner-latency.sh --count 10 --timeout 12 > cut-at-12.csv
   scripts/planner-latency.sh --count 10 --same-text > same-text.csv
   ```

   - The first lets each call wait 60 s, so a slow answer is measured instead of cut off.
   - The second sends one short question with no schema. It shows the gateway's own time.
   - The third cuts calls where the runtime did on 20 Dec.
   - The fourth sends the same words each time, to see whether the gateway answers repeats from its store.
   - Add `--model <name>` if the gateway names the model differently from `claude-sonnet-5-5`.
4. **Read the CSV.** It has one row per HTTP request. The summary on stderr gives the median, the 90th percentile, the most, and how many requests went over 8 s and over 12 s.
   - **`headers_s` close to `total_s`:** the gateway sends the answer in one piece, so the wait is the model and the gateway together.
   - **`tiny` fast but `taskread` slow:** the time is the model reading and writing the larger request. Check `completion_tokens`, and `reasoning_tokens` if the gateway reports them.
   - **Both slow:** the gateway or the network.
   - **A large `dns_s`:** the name lookup. The column is empty for a host in `AGENT_MODEL_PRIVATE_HOSTS`, which isn't looked up by us.
   - **The outcome column:** `connect_timeout` points at the proxy or network. `read_timeout` points at the gateway or model. `rate_limited` and `gateway_timeout` are the gateway's own answers.
   - **`request_id`:** the gateway's id for the call, for its owners.
5. **Watch real turns.** Type the Jira sample in the Planner's box a few times. Then run `docker compose -p wab logs agent-runtime | grep -E "Planner turn|model call failed|answered after"`, and look at the Grafana panel "Planner fallback replies in 10 minutes".
6. **Send back the four CSV files and those log lines.** They hold no key, prompt or answer. With them, decide whether `PLANNER_READ_TIMEOUT_SECONDS` should change, or whether the request should shrink or stream.

## How this was checked

These commands ran in Docker (`python:3.14` with uv, and `postgres:17`), on copies of the worktree:

- `uv run pytest tests/test_planner_timeouts.py tests/test_planner_latency.py` and the Planner, metrics, model access, guard, tracing and drafter test files: 1,786 passed, 1 skipped, 18 xfailed.
- `uv run ruff check .`, `uv run ruff format --check .` and `uv run --with 'pyright[nodejs]' pyright` in `agent-runtime`: clean.
- `python -m unittest discover -s scripts -p test_service_health.py` for the dashboard queries: 7 passed.
- The simulation runs above, before and after.
- `scripts/planner-latency.sh` against the fake gateway inside a container. The key was in neither output.
