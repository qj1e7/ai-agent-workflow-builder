import refusal from '@contracts/fixtures/approvals/refusal.live_check.json'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import { liveCheckRefusalOf } from '../../api/queries'
import { REQUEST_STAYS_OPEN } from './decision'
import { LiveCheckStop, liveCheckLead, startAgainLeads, NOTHING_CHANGED, OPERATORS_START_AGAIN } from './LiveCheckStop'

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()

describe('the stop panel', () => {
  const doesntFit = { result: 'doesnt_fit', words: 'Jira project MOCK now needs Component/s on new tickets.' } as const
  const refused = { result: 'key_refused', words: 'Jira refused the key. Check it on Settings, Systems.' } as const
  const silent = { result: 'no_answer', words: 'Jira didn’t answer, so nothing ran.' } as const

  it('leads with "Stopped before anything ran." only where a field is missing, and says the other two as they are', () => {
    expect(liveCheckLead(doesntFit)).toBe('Stopped before anything ran. Jira project MOCK now needs Component/s on new tickets.')
    expect(liveCheckLead(refused)).toBe(refused.words)
    expect(liveCheckLead(silent)).toBe(silent.words)
  })

  it('makes Start again the main button for a refused key and no answer, and a quiet one where a field is missing', () => {
    expect([doesntFit, refused, silent].map(startAgainLeads)).toEqual([false, true, true])
  })

  it('says nothing was read or changed, and offers no Fix it for me', () => {
    for (const stop of [doesntFit, refused, silent]) {
      const html = text(renderToStaticMarkup(<LiveCheckStop runId="run_1" stop={stop} retryable={true} operator={false} />))
      expect(html).toContain(NOTHING_CHANGED)
      expect(html).toContain(OPERATORS_START_AGAIN)
      expect(html).not.toMatch(/Fix it/)
    }
  })

  it('shows no button for a stop that cannot start again', () => {
    expect(text(renderToStaticMarkup(<LiveCheckStop runId="run_1" stop={refused} retryable={false} operator={true} />))).not.toContain('Start again')
  })
})

describe('a yes the live check refused', () => {
  it('reads the 409 and keeps its words', () => {
    expect(liveCheckRefusalOf(new ApiError(409, refusal))).toEqual(refusal)
    expect(`${refusal.message} ${REQUEST_STAYS_OPEN}`).toMatch(/your yes wasn’t taken\. The request stays open\.$/)
  })

  it('ignores a 409 of another kind and a 403', () => {
    expect(liveCheckRefusalOf(new ApiError(409, { detail: 'conflict' }))).toBeNull()
    expect(liveCheckRefusalOf(new ApiError(403, refusal))).toBeNull()
  })
})
