import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import agentUseCase from '../../../../contracts/fixtures/cards/use-case.json'
import againReady from '../../../../contracts/fixtures/builder/deploy-again.ready.json'
import { ApiProvider } from '../../api/context'
import { deployAgainKey } from '../../api/draftedQueries'
import { keys } from '../../api/queries'
import { createDevSession } from '../../api/session'
import type { DeployAgainView, Me, UseCaseView } from '../../api/types'
import { WorkflowPanel } from './WorkflowPanel'

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver'] }
const NOW = new Date('2026-12-04T15:00:00+08:00')
const MOVED: UseCaseView = {
  ...(agentUseCase as UseCaseView),
  state: 'changed_outside',
  turned_off: 'system_moved',
  needs_you: 'fix',
  next_run_at: null,
  changed_outside: ['Jira’s address or account changed.'],
}
const READY = { ...(againReady as DeployAgainView), use_case_id: MOVED.use_case_id }
const REFUSED = 'It can’t go live again as it is. Change it through a sandbox copy, then deploy the change to live. Jira project MOCK not found.'

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()

function draw(again: DeployAgainView, useCase: UseCaseView = MOVED): string {
  const session = createDevSession(null)
  const scope = session.cacheScope()
  const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  client.setQueryData(['me', scope], ALICE)
  client.setQueryData(keys.useCase(scope, useCase.use_case_id), useCase)
  client.setQueryData(deployAgainKey(scope, useCase.use_case_id), again)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <WorkflowPanel id={useCase.use_case_id} now={NOW} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

describe('a workflow turned off because a system it uses moved, in the side panel', () => {
  it('names the step its page’s banner offers, never Put back, and leaves the press to the page', () => {
    const html = draw(READY)
    expect(text(html)).toContain('Jira’s address or account changed. Deploy to live again to turn it back on.')
    expect(text(html)).not.toMatch(/Put back|changed outside the platform/)
    expect(html).not.toMatch(/<button[^>]*>[^<]*Deploy to live again/)
  })

  it('names the way that works once a check refuses Deploy to live again (walk 7, minor 2)', () => {
    const words = text(draw({ ...READY, can_deploy: false, why_not_deploy: REFUSED }))
    expect(words).toContain(`Jira’s address or account changed. ${REFUSED}`)
    expect(words).not.toContain('Deploy to live again')
  })
})

describe('a live workflow in the side panel', () => {
  it('says each time its schedule started no run, as its page does', () => {
    const live = { ...(agentUseCase as UseCaseView), state: 'on', next_run_at: '2026-12-07T01:00:00Z', schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Carol', held: null }, missed_runs: { count: 1, first_at: '2026-11-30T01:00:41Z', last_at: '2026-11-30T01:00:41Z' } } as UseCaseView
    expect(text(draw(READY, live))).toContain('Didn’t run Mon 30 Nov, 9:00. n8n may have been down.')
  })
})
