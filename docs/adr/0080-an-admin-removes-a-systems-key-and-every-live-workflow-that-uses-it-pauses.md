---
status: accepted
---

# An Admin removes a system's key, and every live workflow that uses it pauses

**Accepted on 18 Dec 2026.** The team lead let the AI agents that finish the lanes accept an ADR after an independent review, when no rule gets weaker (16 Dec 2026). The review found no key or approval rule weaker, and its points are in the text.

An Admin can replace a key on Settings, Systems, but can't remove one. A team that stops using a system, or whose key leaked, can only save another key over it. Until someone does, the platform and its n8n both keep the old one.

This ADR lets an Admin remove it. It changes nothing about who approves, and it makes no key rule weaker. The work is lane issue #514.

## Decision

### 1. What removing does

1. **The key leaves n8n first, then our own database.** Both happen under the key lock, so no sweep or save runs in between. This is how a sign-in goes down to Read (ADR 0071, build step 11), and it uses the same code.

   | What fails | What is true then | What the Admin reads |
   |---|---|---|
   | n8n doesn't answer | The platform still holds the key. Nothing else changed. If n8n did delete it, the next sweep puts it back. | Nothing changed. Try again in a minute. |
   | n8n deleted it, and our database didn't | The platform still holds the key, and the next sweep puts it back in n8n. | The same |
   | Nothing | Neither has it. | The key is removed. |

   So the page never says a key is removed while n8n can still use it.
2. **A sign-in goes with everything it holds.** Its refresh token or client secret, and its newest access token, are deleted with it.
3. **The platform keeps two facts about it:** the id the key had in n8n, and how many times this system's key was removed. Neither is secret. Section 3 says what they are for.

### 2. It asks first, every time

1. **The button is last on the card,** and only an Admin sees it. The role is checked again on the server.
2. **The question names every live workflow that uses the system,** from the same list the key form shows. It also asks when there are none.
3. **The yes answers that question only.** It is bound to the list, the address, the account, the access, and the save the key comes from. If any of them changed meanwhile, nothing is removed and the page asks again.
4. **It says the key still works at the system.** The platform can't end it there. The question says where to do that:

   | What is removed | What the question says |
   |---|---|
   | A key | It still works at the system until someone revokes it there. |
   | A person's sign-in at Atlassian | That person removes our app under Connected apps in their Atlassian account. Atlassian names no call for this (ADR 0071). |
   | A service account at Atlassian | An Atlassian admin revokes its credential under Service accounts. |

### 3. What happens to what uses it

| What | What happens |
|---|---|
| **A live workflow** | It pauses, by the same rule as one whose system moved: the sweep turns it off within about a minute, and a run that starts before then stops at its first call. |
| **A run already going** | It stops at its next call to the platform, or at its next step in n8n that needs the key. What it already did stays done. |
| **A Deploy to live that waits or is on its way** | It ends at its next step, even with an Approver's yes, and says the key was removed. Someone presses Deploy to live again once a key is back. |
| **A draft** | It stays. Its checks before deploy say what they say for a system nobody added: that it isn't added. Our own reads of Jira and GitHub go on (section 5), and the line for a place they find says with what. n8n's own block of either has nothing left, so its line says the system isn't added. |
| **An earlier deploy record** | It isn't changed. |

**Every workflow that used the key pauses, wherever the system points after.** Comparing addresses and accounts isn't enough. GitHub with no key is read at the same address with no account, and a key can be added again at the same place before the sweep looks. So each deploy record says how many times the key had been removed when it was made. A record with another number is no longer in place. An older record has no number, which counts as none.

### 4. Adding a key again

- **A paused workflow stays paused until it is deployed again,** even with the same address and account. AGENTS.md says the same for a changed address or account.
- **The new key gets the old id in n8n.** Deploy to live again puts the same version back, and that version names the key by its id.
- **Whoever adds it is who connected the system** (ADR 0070, section 2).

### 5. A system the platform's settings connect

- **A key from the settings file can't be removed here.** The next restart would bring it back. The card has no Remove button and says that the key is set in the platform's settings.
- **When an Admin's key stands in front of one from the settings, the settings' key is used again at once.** Waiting for the next restart would bring it back when nobody expects it. The question says so before the yes. The live workflows pause all the same.
- **Jira with no key is read with the account that makes approved changes,** as on a platform where nobody added Jira (ADR 0061, DG13). No live workflow does that until it is deployed again. GitHub with no key is read as anyone can read it, so a private repository isn't found.

### 6. What the record keeps

The settings history gains one line: "Jira’s key was removed. It was at https://jira.example.com, as ops." It names who did it and when, and with Act as on, who was really acting. It never holds the key. A stopped run's page shows it under what changed. The server log keeps each try that changed nothing.

## Every rule it touches

| Rule | Old | New | Strength |
|---|---|---|---|
| ADR 0061, section 4, a changed system pauses its live workflows | A changed address or account. | Those, and a removed key. | Stronger |
| ADR 0071, section 7, what a sign-in that may do less pauses | The ones that need more. | The same. | Same |
| Same ADR, the yes to a question | It answers that question only. | The same for removing. | Same |
| ADR 0045, only the platform makes and deletes keys in its n8n | The platform does, under the key lock. | The same. | Same |
| ADR 0069, only an Admin changes Settings | Add, update and fix. | Those, and remove. | Same |
| ADR 0070, who approves a deploy | The approval control decides. | The same for a workflow deployed again. | Same |

## Considered options

| Option | Why not |
|---|---|
| **Our database first, n8n after** | It works while n8n is down. But the page would say "removed" while n8n could still use the key. |
| **Refuse while a live workflow uses it** | An Admin with a leaked key would have to pause each workflow first. |
| **Compare only the address and account** | It misses GitHub with no key, and a key added again within a minute. |
| **Give the new key a new id** | Deploy to live again would put a version live that names a key n8n doesn't have. |
| **Ask Atlassian to end the sign-in** | Its docs name no call for it (ADR 0071). |
| **A second Admin must agree** | Removing only takes access away, and adding the key again needs no approval either. |

## What could go wrong

- **n8n is down when a key leaks.** The Admin can't remove it here until n8n answers. Revoking it at the system works at once, and the question says where.
- **An Admin removes the wrong key.** The platform can't bring it back, as nobody can read a key again. They add it again, and each workflow is deployed again.

## How we'll know it works

- An Admin removes Jira's key, reads the live workflows by name, and says yes. n8n holds no key for it, before and after a sweep. Each of those workflows is off and says why.
- With n8n not answering, nothing is removed and the page says so.
- The same key is added again before the sweep looks. The workflows still pause, and Deploy to live again brings each back.
- A yes to yesterday's list removes nothing.
