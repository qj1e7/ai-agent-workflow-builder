---
status: accepted
---

# The class file classes common read-only n8n blocks, so their drafts need no flag

On 2 Dec 2026 the team lead asked for the drafter's workflows to actually run. The spike (`docs/evidence/2026-12-02-drafter-anything-spike/`) found that 6 of 8 drafts held an n8n block the class file (`orchestration/node_classes.json`) doesn't class, so each got the `operation_off` flag. That flag needs two Approvers to accept it (ADR 0051), and accepting flags waits for ADR 0051's build step 10, so today such a draft can't be set up at all. This ADR classes the blocks whose operations only read, so the safety checker grades them as reads, with no flag, and adds two rules for a read that calls an address written in it. It changes the safety checker, so `AGENTS.md` asks for this ADR. It amends ADR 0045's allow list.

## Decision

1. **The rule for a new row.** An operation is classed `read` only when it can't change data in any system and can't send what a run read to an address the workflow doesn't write out in full. Every other operation of the same block stays `off`. A block that needs a key keeps the `no_platform_key` flag until a key exists.

2. **The blocks this ADR classes,** each for the versions the catalogue holds. The table names operations by n8n's own ids, as `orchestration/node_classes.json` does:

   | Block | Versions | Classed `read` | Stays `off` |
   |---|---|---|---|
   | Hacker News | 1 | every operation: `all getAll`, `article get`, `user get` | none |
   | RSS Read | 1, 1.1, 1.2 | reading the feed at the address written in the block | reading it with certificate checks off (decision 5) |
   | Extract from File | 1, 1.1 | every operation, which only turns a file the run already holds into data | none |
   | Google Drive | 3 | `drive get`, `drive list`, `file download`, `fileFolder search` | `drive create`, `deleteDrive` and `update`; `file copy`, `createFromText`, `deleteFile`, `move`, `share`, `update` and `upload`; every `folder` operation; every custom API call |
   | Google Drive | 1, 2 | `drive get`, `drive list`, `file download`, `file list` | `drive create`, `delete` and `update`; `file copy`, `delete`, `share`, `update` and `upload`; every `folder` operation |
   | Google Sheets | 3 to 4.7 | `sheet read` (Get Row(s)) | `sheet append`, `appendOrUpdate`, `clear`, `create`, `delete`, `remove` and `update`; every `spreadsheet` operation |
   | Google Sheets | 1, 2 | `sheet read` (Get Row(s)) | `sheet append`, `clear`, `create`, `delete`, `lookup`, `remove`, `update` and `upsert`; every `spreadsheet` operation |

   Google Sheets has no separate operation that gets a sheet: Get Row(s) is its only read. Its `lookup` in versions 1 and 2 stays off.

   **RSS Read's trigger is not classed.** The checker walks paths only from Schedule, Start from the Portal, Manual and Error. A classed trigger would start a path the checker never walks, so the blocks after it would escape the yes-before-writes and ours-first checks. Unclassed, a draft that uses it keeps the `operation_off` flag.

   The builder checks each row against the catalogue's resources and operations, and leaves out any operation the table doesn't name.

3. **What a classed read may send.** A classed read may send data from the run to the block's own service, such as a Hacker News article id or a Google Drive search taken from the run, as a Jira search by JQL does today. That is allowed because the service's address is fixed and written out, so what the run sends can reach only that service.

4. **The address a read calls.** A block that calls the address written in it (today only RSS Read, its `url`) is held to two new rules:
   - **`address_by_expression`.** The run's data picks the address. An expression there could send what a run read to any address, so the block can't run, and no Approver may accept it.
   - **`address_not_public`.** The written address must be http or https to a public host. The checker refuses an IP address in any range that isn't public (private, loopback, link-local, shared, multicast and the like), the cloud's own addresses (Azure's platform address 168.63.129.16, and 169.254.169.254), short forms that a web address parser reads as an IPv4 address (such as 127.1 or 0x7f000001), and names that mark a private network (one word such as `postgres`, a name with a part `internal`, `local` or `localhost`, or one under `arpa`). An IPv6 address that carries an IPv4 one (mapped, NAT64 or 6to4) is judged by that IPv4 address, and any other IPv6 address is public only inside 2000::/3. The checker judges the host as written and never looks a name up. The block can't run, and no Approver may accept it.

   Both rules also hold in `unchecked()`, so test runs, going live and the key sweep refuse such a version whatever the platform says.

5. **RSS Read with certificate checks off.** When `options.ignoreSSL` is on, the block is off with `operation_off`. When an expression sets it, the block is off with `picked_by_expression`. That is how the class file already treats a parameter that picks what a block does (`by`): a choice its row classes off gets `operation_off`, and an expression gets `picked_by_expression`. The row names the switch in a new field, `insecure`. A feed read with certificate checks off takes its items from any server on the way, so it isn't a plain read. As with any operation that is off, two Approvers may accept it.

6. **What this ADR does not class.**
   - **HTTP Request stays off.** It can send what a run read to any address (P6 Q5). A narrower rule for a GET whose address, query, headers and body hold no expression is a later ADR, with its own review.
   - **The GitHub trigger stays off.** Turning it on creates a webhook in the repository, which is a change in GitHub, and it needs n8n reachable from the internet.
   - **Code stays as ADR 0051 and spike P9 left it.**

7. **Tests.** Each new row gets a checker case: its read operation grades with no `operation_off`, and one of its `off` operations still gets `operation_off`. Each address form that decision 4 refuses gets a case, and so does RSS Read with `options.ignoreSSL` on or set by an expression.

## Known limit

The address check reads only the written host. A public name that leads inside the network, such as `10.0.0.4.nip.io`, or a public feed that redirects to an address inside, would still be fetched. The fix is n8n's own SSRF protection (`N8N_SSRF_PROTECTION_ENABLED`, see ADR 0051 spike P9 item 4 and ADR 0056), with platform-api's and the mocks' addresses allowed. That is a follow-up unit, with its own check on a running n8n. Until it lands, an RSS Read version still needs an Approver's set-up approval, and RSS Read must not go live in DevNet.

## Considered options

- **Build ADR 0051's step 10 first, so two Approvers can accept `operation_off`.** Not chosen as the first step. It is still needed for blocks that change data, but making two Approvers accept a block that only reads Hacker News is the noise principle 2 warns against. Step 10 stays in ADR 0051's order, and the sponsor hears first.
- **Class whole blocks.** Rejected. Google Drive and Google Sheets can delete and share, so only their read operations are classed.
