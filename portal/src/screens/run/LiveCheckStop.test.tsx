import { readFileSync } from 'node:fs'
import refusal from '@contracts/fixtures/approvals/refusal.live_check.json'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import type { LiveCheckView } from '../../api/types'
import { liveCheckRefusalOf } from '../../api/queries'
import { REQUEST_STAYS_OPEN } from './decision'
import { LiveCheckStop, startAgainLeads, opensN8nFor, NOTHING_CHANGED } from './LiveCheckStop'
import { stopLead } from '../liveCheckWords'

/** Drawn where the Portal draws it, with its API and router around it. */
function inPortal(node: ReactNode): string {
  const session = createDevSession(null)
  session.choose('alice')
  const answer = () => Promise.resolve(new Response('{}', { status: 404, headers: { 'Content-Type': 'application/json' } }))
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={session} platformFetch={answer} origin="http://portal.test" baseUrl="http://portal.test">
        <MemoryRouter>{node}</MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()

describe('the stop panel', () => {
  const doesntFit = { result: 'doesnt_fit', words: 'Jira project MOCK now needs Component/s on new tickets.' } as const
  const refused = { result: 'key_refused', words: 'Jira refused the key. An Admin checks it on Settings, Systems.' } as const
  const silent = { result: 'no_answer', words: 'Jira didn’t answer, so nothing ran.' } as const

  it('leads with "Stopped before anything ran." only where a field is missing, and says the other two as they are', () => {
    expect(stopLead(doesntFit)).toBe('Stopped before anything ran. Jira project MOCK now needs Component/s on new tickets.')
    expect(stopLead(refused)).toBe(refused.words)
    expect(stopLead(silent)).toBe(silent.words)
  })

  it('makes Start again the main button for a refused key and no answer, and a quiet one where a field is missing', () => {
    expect([doesntFit, refused, silent].map(startAgainLeads)).toEqual([false, true, true])
  })

  it('says nothing was read or changed, and offers no Fix it for me', () => {
    for (const stop of [doesntFit, refused, silent]) {
      const html = text(renderToStaticMarkup(<LiveCheckStop runId="run_1" useCaseId="uc_1" check={null} mayOpenN8n={false} stop={stop} retryable={true} operator={false} />))
      expect(html).toContain(NOTHING_CHANGED)
      expect(html).not.toMatch(/Start again|Operator/)
      expect(html).not.toMatch(/Fix it/)
    }
  })

  it('shows no button for a stop that cannot start again', () => {
    expect(text(renderToStaticMarkup(<LiveCheckStop runId="run_1" useCaseId="uc_1" check={null} mayOpenN8n={false} stop={refused} retryable={false} operator={true} />))).not.toContain('Start again')
  })
})

describe('who can fix a missing field, and Open in n8n', () => {
  const doesntFit = { result: 'doesnt_fit', words: 'Jira project MOCK now needs Component/s on new tickets.' } as const
  const refused = { result: 'key_refused', words: 'Jira refused the key. An Admin checks it on Settings, Systems.' } as const
  const check = { words: doesntFit.words, fields: ['Component/s'], fix_by: 'jira_admin', first_seen_at: '2026-12-14T01:00:00Z', confirmed_at: null, checked_at: '2026-12-14T01:05:00Z', stopped_run_id: 'run_1' } as unknown as LiveCheckView
  const draw = (stop: typeof doesntFit | typeof refused, over: Partial<LiveCheckView>, may = false) =>
    text(inPortal(<LiveCheckStop runId="run_1" useCaseId="uc_1" stop={stop} check={{ ...check, ...over }} mayOpenN8n={may} retryable={true} operator={true} />))

  it('says who can fix it after the lead, only for a missing field', () => {
    // The status box above says it stopped before anything ran, so the card starts with why.
    expect(draw(doesntFit, {})).toContain('Jira project MOCK now needs Component/s on new tickets. A Jira admin can give Component/s a default or take it off the create screen. Nothing was read or changed.')
    expect(draw(doesntFit, {})).not.toContain('Stopped before anything ran')
    expect(draw(doesntFit, { fix_by: 'platform_team' })).toContain('The platform team can fix it.')
    expect(draw(doesntFit, { fix_by: 'n8n_copy' })).toContain('Someone with n8n access can change the step.')
    expect(draw(refused, {})).not.toContain('Jira admin')
  })

  it('makes Open in n8n the main button for n8n’s own block, where this person may open the copy, and gives no line then', () => {
    const html = draw(doesntFit, { fix_by: 'n8n_copy' }, true)
    expect(html).toContain('Open in n8n')
    expect(html).toContain('Start again')
    expect(html).not.toContain('Someone with n8n access')
    expect(opensN8nFor(doesntFit, { ...check, fix_by: 'n8n_copy' }, true)).toBe(true)
    expect(opensN8nFor(doesntFit, { ...check, fix_by: 'n8n_copy' }, false)).toBe(false)
    expect(opensN8nFor(refused, { ...check, fix_by: 'n8n_copy' }, true), 'a refused key is not fixed in n8n').toBe(false)
    expect(draw(doesntFit, {})).not.toContain('Open in n8n')
  })
})

describe('the stop panel on the run page', () => {
  it('sits inside the run place, so Start again hands focus to the heading and says "already retried" there, as the other stops do', () => {
    const page = readFileSync(new URL('./RunPage.tsx', import.meta.url), 'utf8')
    const at = page.indexOf('<LiveCheckStop ')
    expect(at).toBeGreaterThan(0)
    const before = page.slice(0, at)
    expect(before.lastIndexOf('<RunPlaceContext.Provider')).toBeGreaterThan(before.lastIndexOf('</RunPlaceContext.Provider>'))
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
