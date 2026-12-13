# One path walk, 12 Dec 2026

Evidence for ADR 0066.

- `walk.mjs` signs in to the local stack as Carol (Operator) and Bob (Approver), opens every page without pressing anything that changes data, and measures each page's main area: words, buttons, links, headings, text sizes, boxes and how deep boxes sit inside boxes. Run it with `node walk.mjs <portal dir> http://localhost:8080 <out dir>`.
- `sketch-walk.mjs` opens the chat-first sketch in a headless browser, plays every flow, presses every demo-bar control and checks 77 states, such as a failed check, Try again, Send anyway, Check again, a step that never ran, Fix it for me off and Put back. Run it with `node sketch-walk.mjs <portal dir> <absolute path to docs/design/chat-first/prototype.html>`. On 13 Dec 2026 it passed all 77 with 0 console errors.
- `metrics.json` is what it measured on the drafter branch at `ce9a0151c`.
- `before-live-workflow.png` is the page of a live workflow that day: 388 words and 21 things to click.
- `after-status-first.png` and `after-card-only.png` are the layouts the team lead chose from the throwaway comparison page: the workflow page "Status first" (42 words, 4 controls) and the end of a build "Card only" (72 words, 3 controls).

| Page (as Carol) | Words | Things to click |
|---|---|---|
| Home | 94 | 9 |
| Workflows | 161 | 7 |
| A draft's page | 194 | 11 |
| A live workflow's page | 388 | 21 |
| A run's page | 98 | 4 |
| Settings | 201 | 9 |
