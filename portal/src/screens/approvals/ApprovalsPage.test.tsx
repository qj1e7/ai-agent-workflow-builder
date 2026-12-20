import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import aliceHome from '../../../../contracts/fixtures/builder/home.alice.json'
import { ApiProvider } from '../../api/context'
import { homeKey } from '../../api/homeQueries'
import { createDevSession } from '../../api/session'
import type { DraftedItemView, HomeOut, Me } from '../../api/types'
import { askedSection, DRAFTS_NOT_READ } from './approvals'
import { APPROVALS_NOT_READ, ApprovalsPage, NOTHING_ASKED, NOTHING_WAITING } from './ApprovalsPage'

const scope = createDevSession(null).cacheScope()
const NOW = new Date('2026-12-20T03:00:00Z')
const ALICE: Me = { id: 'u_alice', display: 'Alice', roles: ['operator', 'approver'] }
const SENT: DraftedItemView = {
  drafted_id: 'dw_01JDRAFTRELEASE',
  name: 'Release check',
  state: 'waiting',
  saved_at: '2026-12-20T02:00:00Z',
  sent_at: '2026-12-20T02:30:00Z',
  in_n8n: false,
  approval_to_decide: null,
} as DraftedItemView
/** Home with no run of Alice's waiting, so You asked holds only what the drafts read gives. */
const HOME = { ...(aliceHome as unknown as HomeOut), waiting_on_others: [], waiting_on_others_total: 0, waiting_on_others_next: null }
const DRAFTS_KEY = ['drafted', scope, 'list', null]

type Drafts = { readonly read: readonly DraftedItemView[] } | 'reading' | 'failed'

function youAsked(drafts: Drafts): { readonly words: string; readonly html: string } {
  // A failed read has given up its retries, so drawing the page doesn't start it again.
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', scope], ALICE)
  queryClient.setQueryData(homeKey(scope), HOME)
  if (drafts === 'failed') {
    queryClient.getQueryCache().build(queryClient, { queryKey: DRAFTS_KEY }).setState({ status: 'error', error: new Error('503'), fetchStatus: 'idle' })
  } else if (drafts !== 'reading') {
    queryClient.setQueryData(DRAFTS_KEY, drafts.read)
  }
  const html = renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <ApprovalsPage heading="Approvals" lead="What waits for you, and what you asked." now={NOW} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
  const section = html.slice(html.indexOf('>You asked<'))
  return { words: section.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim(), html: section }
}

describe('You asked on Approvals', () => {
  it('lists a draft sent for approval once the drafts are read', () => {
    const { words } = youAsked({ read: [SENT] })
    expect(words).toContain('Release check')
    expect(words).not.toContain(NOTHING_ASKED)
  })

  it('says it is loading while the drafts are read, never that nothing is waiting', () => {
    const { words, html } = youAsked('reading')
    expect(words).toContain('Loading')
    expect(html).toContain('role="status"')
    expect(words).not.toContain(NOTHING_ASKED)
  })

  it('says the drafts could not be read, with Try again, when their read failed', () => {
    const { words, html } = youAsked('failed')
    expect(words).toContain(DRAFTS_NOT_READ)
    expect(words).toContain('Try again')
    expect(html).toContain('role="alert"')
    expect(words).not.toContain(NOTHING_ASKED)
  })

  it('says nothing is waiting only once the drafts are read and none waits', () => {
    expect(youAsked({ read: [] }).words).toContain(NOTHING_ASKED)
  })
})

describe('Approvals when Home’s read failed (review F15)', () => {
  it('says the approvals could not be loaded, with Try again, and never that nothing is waiting', () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
    queryClient.setQueryData(['me', scope], ALICE)
    queryClient.setQueryData(DRAFTS_KEY, [])
    queryClient.getQueryCache().build(queryClient, { queryKey: homeKey(scope) }).setState({ status: 'error', error: new Error('503'), fetchStatus: 'idle' })
    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <ApprovalsPage heading="Approvals" lead="What waits for you, and what you asked." now={NOW} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
    const words = html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ')
    expect(words).toContain(APPROVALS_NOT_READ)
    expect(words).toContain('Try again')
    expect(html).toContain('role="alert"')
    expect(words).not.toContain(NOTHING_WAITING)
    expect(words).not.toContain(NOTHING_ASKED)
  })
})

describe('askedSection', () => {
  const drafts = (data: readonly DraftedItemView[] | undefined, failed = false, asked = true) => ({ asked, data, failed })

  it('keeps drafts read once when a later read fails', () => {
    const section = askedSection([], drafts([SENT], true), NOW)
    expect(section.rows.map((row) => row.key)).toEqual([`draft:${SENT.drafted_id}`])
    expect([section.reading, section.failed]).toEqual([false, false])
  })

  it('waits for nothing when this person has no drafts to read', () => {
    const section = askedSection([], drafts(undefined, false, false), NOW)
    expect([section.rows.length, section.reading, section.failed]).toEqual([0, false, false])
  })
})
