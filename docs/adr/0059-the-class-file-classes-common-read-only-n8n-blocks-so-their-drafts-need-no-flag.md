---
status: accepted
---

# The class file classes common read-only n8n blocks, so their drafts need no flag

On 2 Dec 2026 the team lead asked for the drafter's workflows to actually run. The spike (`docs/evidence/2026-12-02-drafter-anything-spike/`) found that 6 of 8 drafts held an n8n block the class file (`orchestration/node_classes.json`) doesn't class, so each got the `operation_off` flag. That flag needs two Approvers to accept it (ADR 0051), and accepting flags waits for ADR 0051's build step 10, so today such a draft can't be set up at all. This ADR classes the blocks whose operations only read, so the safety checker grades them as reads, with no flag. It changes the safety checker, so `AGENTS.md` asks for this ADR. It amends ADR 0045's allow list.

## Decision

1. **The rule for a new row.** An operation is classed `read` only when it can't change data in any system and can't send what a run read to an address the workflow doesn't write out in full. Every other operation of the same block stays `off`. A block that needs a key keeps the `no_platform_key` flag until a key exists.

2. **The blocks this ADR classes,** each for the versions the catalogue holds:

   | Block | Classed `read` | Stays `off` |
   |---|---|---|
   | Hacker News | every operation | none |
   | RSS Read, and its trigger | reading the feed | none |
   | Extract from File | every operation, which only turns a file the run already holds into data | none |
   | Google Drive | download, get, list, search | create, copy, delete, move, share, update, upload, and every folder or drive change |
   | Google Sheets | read rows, get a sheet | append, update, delete, clear, create |

   The builder checks each row against the catalogue's resources and operations, and leaves out any operation the table doesn't name.

3. **What this ADR does not class.**
   - **HTTP Request stays off.** It can send what a run read to any address (P6 Q5). A narrower rule for a GET whose address, query, headers and body hold no expression is a later ADR, with its own review.
   - **The GitHub trigger stays off.** Turning it on creates a webhook in the repository, which is a change in GitHub, and it needs n8n reachable from the internet.
   - **Code stays as ADR 0051 and spike P9 left it.**

4. **Tests.** Each new row gets a checker case: its read operation grades with no `operation_off`, and one of its `off` operations still gets `operation_off`.

## Considered options

- **Build ADR 0051's step 10 first, so two Approvers can accept `operation_off`.** Not chosen as the first step. It is still needed for blocks that change data, but making two Approvers accept a block that only reads Hacker News is the noise principle 2 warns against. Step 10 stays in ADR 0051's order, and the sponsor hears first.
- **Class whole blocks.** Rejected. Google Drive and Google Sheets can delete and share, so only their read operations are classed.
