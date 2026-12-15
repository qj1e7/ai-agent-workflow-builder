import { describe, expect, it } from 'vitest'
import type { LiveCheckView } from '../api/types'
import { liveCheckLine, liveCheckWho, livePageLine, mayOpenInN8n, opensInN8n, stopLead } from './liveCheckWords'

const check: LiveCheckView = { words: 'Jira project SUP now needs Component on new tickets.', fields: ['Component'], fix_by: 'n8n_copy', first_seen_at: '2026-12-14T01:00:00Z', confirmed_at: '2026-12-14T01:05:00Z', checked_at: '2026-12-14T01:05:00Z', stopped_run_id: null }

describe('who may open the copy in n8n (ADR 0066, 13 Dec amendment)', () => {
  const all = { n8nAccess: true, operator: true, canChange: true }

  it('needs n8n access, an Operator and a copy the platform offers to change', () => {
    expect(mayOpenInN8n(all)).toBe(true)
    expect(mayOpenInN8n({ ...all, n8nAccess: false })).toBe(false)
    expect(mayOpenInN8n({ ...all, operator: false })).toBe(false)
    expect(mayOpenInN8n({ ...all, canChange: false })).toBe(false)
  })

  it('gives the button and drops the line together, so the two never disagree', () => {
    for (const may of [true, false]) {
      expect(opensInN8n(check, may)).toBe(may)
      expect(liveCheckWho(check, may) === null).toBe(may)
    }
    expect(opensInN8n({ fix_by: 'jira_admin' }, true)).toBe(false)
  })
})

describe('the live check’s lines', () => {
  it('says who can fix each block', () => {
    expect(liveCheckLine({ ...check, fix_by: 'platform_team' }, false)).toBe('Jira project SUP now needs Component on new tickets. The platform team can fix it.')
    expect(liveCheckLine(check, false)).toBe('Jira project SUP now needs Component on new tickets. Someone with n8n access can change the step.')
  })

  it('leads the page line with the stop only when a run was stopped', () => {
    expect(livePageLine(check, true)).toBe('Jira project SUP now needs Component on new tickets.')
    expect(livePageLine({ ...check, stopped_run_id: 'run_1' }, true)).toBe('Last run stopped before anything ran. Jira project SUP now needs Component on new tickets.')
  })

  it('leads a stopped run with Stopped before anything ran only where a write no longer fits', () => {
    expect(stopLead({ result: 'doesnt_fit', words: 'Jira project SUP now needs Component on new tickets.' })).toBe('Stopped before anything ran. Jira project SUP now needs Component on new tickets.')
    expect(stopLead({ result: 'key_refused', words: 'Jira refused the key. An Admin checks it on Settings, Systems.' })).toBe('Jira refused the key. An Admin checks it on Settings, Systems.')
    expect(stopLead({ result: 'no_answer', words: 'Jira didn’t answer, so nothing ran.' })).toBe('Jira didn’t answer, so nothing ran.')
    expect(stopLead({ result: 'doesnt_fit', words: 'Jira refused the key. Odd words, still a field.' }), 'the result decides, never the words').toMatch(/^Stopped before anything ran\. /)
  })
})
