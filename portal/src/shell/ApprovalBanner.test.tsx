import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import capabilities from '../../../contracts/fixtures/planner/capabilities.json'
import meApprovalOff from '../../../contracts/fixtures/settings/me.approval_off.json'
import { ApiProvider } from '../api/context'
import { createDevSession } from '../api/session'
import type { Me } from '../api/types'
import { setTeamZone } from '../screens/workflows/times'
import { ApprovalBanner, turnedOffWords } from './ApprovalBanner'

const asked: boolean[] = []
const meRefresh: (number | undefined)[] = []
vi.mock('../api/queries', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api/queries')>()
  return {
    ...real,
    useMe: (enabled?: boolean, refreshMs?: number) => {
      meRefresh.push(refreshMs)
      return real.useMe(enabled, refreshMs)
    },
  }
})
vi.mock('../api/plannerQueries', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api/plannerQueries')>()
  return {
    ...real,
    useCapabilities: (options?: { enabled?: boolean }) => {
      asked.push(options?.enabled ?? true)
      return real.useCapabilities(options)
    },
  }
})

const NOW = new Date('2026-12-03T03:00:00Z')
const ALICE = meApprovalOff as Me
const CAROL: Me = { ...ALICE, id: 'carol', display: 'Carol', roles: ['operator'] }
const ALICE_ON: Me = { ...ALICE, approval_off: null }

const registry = (state: 'planned' | 'ready') => ({
  ...capabilities,
  capabilities: capabilities.capabilities.map((capability) => (capability.id === 'approval.switch' ? { ...capability, state } : capability)),
})

function render(me: Me, state: 'planned' | 'ready' | 'failed' = 'ready'): string {
  const session = createDevSession({ getItem: () => me.id, setItem: () => undefined })
  const user = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', user], me)
  if (state === 'failed') queryClient.getQueryCache().build(queryClient, { queryKey: ['capabilities', user] }).setState({ status: 'error', error: new Error('503'), fetchStatus: 'idle' })
  else queryClient.setQueryData(['capabilities', user], registry(state))
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <ApprovalBanner now={NOW} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').replace(/ ([,.])/g, '$1').trim()

describe('the approval-off banner', () => {
  beforeEach(() => {
    asked.length = 0
    meRefresh.length = 0
    setTeamZone('Asia/Singapore')
  })

  it('shows nothing while approval is on, and does not ask the registry', () => {
    expect(render(ALICE_ON)).toBe('')
    expect(asked.every((enabled) => !enabled)).toBe(true)
  })

  it('says approval is off from who is signed in alone, whatever the registry says or when it can’t be read (review F02)', () => {
    for (const state of ['planned', 'failed'] as const) expect(text(render(ALICE, state))).toContain('Approval is off. Workflows go live without an Approver.')
    expect(asked.every((enabled) => !enabled)).toBe(true)
  })

  it('says who turned it off, the second Admin who confirmed it, and when, once the switch is ready', () => {
    const html = render(ALICE)
    expect(html).toContain('role="status"')
    expect(text(html)).toContain('Approval is off. Workflows go live without an Approver. Bob turned it off today, 10:12, and Alice confirmed it.')
    expect(html).toContain('<b>Approval is off.</b>')
    expect(turnedOffWords({ by_name: 'Bob', confirmed_by_name: null }, 'today, 10:12')).toBe('Bob turned it off today, 10:12.')
  })

  it('gives an Admin the link to the Approval tab', () => {
    const html = render(ALICE)
    expect(html).toMatch(/<a [^>]*href="\/settings\?tab=approval"[^>]*>Change it in Settings<\/a>/)
  })

  it('gives anyone else the line and no link', () => {
    const html = render(CAROL)
    expect(text(html)).toContain('Approval is off.')
    expect(html).not.toContain('Change it in Settings')
    expect(html).not.toContain('<button')
  })

  it('reads who is signed in again every so often, so a switch another person turns shows without a reload', () => {
    render(ALICE_ON)
    expect(meRefresh.length).toBeGreaterThan(0)
    expect(meRefresh.every((ms) => typeof ms === 'number' && ms > 0 && ms <= 30_000)).toBe(true)
  })
})
