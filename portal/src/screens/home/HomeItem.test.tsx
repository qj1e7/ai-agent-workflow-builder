import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import aliceHome from '../../../../contracts/fixtures/builder/home.alice.json'
import bobHome from '../../../../contracts/fixtures/builder/home.bob.json'
import liveCheckHome from '../../../../contracts/fixtures/builder/home.alice.live-check.json'
import againReady from '../../../../contracts/fixtures/builder/deploy-again.ready.json'
import againChangedInN8n from '../../../../contracts/fixtures/builder/deploy-again.changed-in-n8n.json'
import { ApiProvider } from '../../api/context'
import { deployAgainKey } from '../../api/draftedQueries'
import { createDevSession } from '../../api/session'
import type { DeployAgainView, HomeOut, RenamingView, StoppedItem } from '../../api/types'
import { needsOf, type Need } from './home'
import { DraftRow, NeedItem, WaitingRow, type Motion } from './HomeItem'

const NOW = new Date('2026-11-04T15:00:00+08:00')
const STILL: Motion = { glide: 'item', arrive: false, stagger: 0, leaving: false, onAnimationEnd: undefined }
const [ASK] = needsOf(bobHome as HomeOut).shown as [Need]
const [STOPPED] = needsOf(aliceHome as HomeOut).shown as [Need]
const ALICE = aliceHome as HomeOut

function render(node: ReactNode, again?: DeployAgainView): string {
  const session = createDevSession(null)
  const client = new QueryClient()
  if (again) client.setQueryData(deployAgainKey(session.cacheScope(), again.use_case_id), again)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <ul>{node}</ul>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const controls = (html: string) => [...html.matchAll(/<(a|button)\b([^>]*)>([\s\S]*?)<\/\1>/g)].map((m) => ({ tag: m[1], attrs: m[2] ?? '', name: text(m[3] ?? '') }))

describe('a row after the card', () => {
  it('keeps only its first button, not the main one, and names it by the row’s title', () => {
    const html = render(<NeedItem need={STOPPED} card={false} now={NOW} motion={STILL} />)
    const [only, ...rest] = controls(html)
    expect(rest).toEqual([])
    expect(only?.name).toBe('Retry the run')
    expect(only?.attrs).not.toMatch(/_primary_/)
    const described = /aria-describedby="([^"]+)"/.exec(only?.attrs ?? '')?.[1]
    expect(html).toMatch(new RegExp(`<b id="${described}">Software watchlist stopped</b>`))
  })

  it('carries the AI troubleshooter’s reason on the row itself', () => {
    expect(text(render(<NeedItem need={STOPPED} card={false} now={NOW} motion={STILL} />))).toContain(
      "AI troubleshooter: GitHub didn’t answer. Retry the run.",
    )
  })
})

describe('a run the live check stopped, with no row yet (ADR 0067)', () => {
  const stopped = { ...STOPPED, item: { ...STOPPED.item, reason: 'LiveCheck', retryable: true, live_check_words: 'Jira refused the key. An Admin checks it on Settings, Systems.', live_check_result: 'key_refused' } } as Need

  it('says the check’s lead and offers Start again as its one button', () => {
    const html = render(<NeedItem need={stopped} card={false} now={NOW} motion={STILL} />)
    expect(text(html)).toContain('Jira refused the key. An Admin checks it on Settings, Systems.')
    expect(text(html)).not.toContain('AI troubleshooter')
    expect(controls(html).map((c) => c.name)).toEqual(['Start again'])
  })
})

describe('the card', () => {
  it('opens a run that cannot be retried, as its main button', () => {
    const final = { ...STOPPED, item: { ...(STOPPED.item as StoppedItem), retryable: false } } as Need
    const [only, ...rest] = controls(render(<NeedItem need={final} card now={NOW} motion={STILL} />))
    expect(rest).toEqual([])
    expect(only).toMatchObject({ tag: 'a', name: 'See why it stopped' })
    expect(only?.attrs).toMatch(/_primary_/)
  })
})

describe('a workflow turned off because a system it uses moved', () => {
  const MOVED = needsOf({ ...ALICE, fixes: [{ use_case_id: 'uc_moved', use_case_name: 'Weekly closed tickets to Teams', why: 'system_moved' }] }).shown.find((need) => need.kind === 'fix') as Need
  const button = (again?: DeployAgainView) => controls(render(<NeedItem need={MOVED} card now={NOW} motion={STILL} />, again)).map((c) => c.name)

  it('names a change through a sandbox copy on its button once the platform says that is the one way back (W9a’s M2 follow-up)', () => {
    const sandbox = { ...(againChangedInN8n as DeployAgainView), use_case_id: 'uc_moved' }
    expect(button(sandbox)).toEqual(['Change it through a sandbox copy'])
  })

  it('says Turn it back on while Deploy to live again may be pressed, and until the platform has answered', () => {
    expect(button({ ...(againReady as DeployAgainView), use_case_id: 'uc_moved' })).toEqual(['Turn it back on'])
    expect(button()).toEqual(['Turn it back on'])
  })
})

describe('an item that is leaving', () => {
  it('is hidden from assistive technology and cannot be used while it fades', () => {
    const html = render(<NeedItem need={ASK} card now={NOW} motion={{ ...STILL, leaving: true }} />)
    expect(html).toMatch(/<li[^>]*aria-hidden="true"[^>]*inert=""/)
    expect(html).toMatch(/class="[^"]*_leaving_/)
  })

  it('is marked with its key, so the rows below can glide into its place', () => {
    expect(render(<NeedItem need={ASK} card={false} now={NOW} motion={{ ...STILL, glide: 'approval:apr_01JB8' }} />)).toMatch(/<li[^>]*data-glide="approval:apr_01JB8"/)
  })

  it('arrives in its place in the first paint, and not at all when the person came back', () => {
    const arriving = render(<WaitingRow item={ALICE.waiting_on_others[0]!} now={NOW} motion={{ ...STILL, arrive: true, stagger: 2 }} />)
    expect(arriving).toMatch(/<li class="[^"]*_arrive_[^"]*"[^>]*style="--i:2"/)
    expect(render(<DraftRow draft={ALICE.drafts[0]!} now={NOW} arrive={false} stagger={0} />)).not.toMatch(/_arrive_/)
  })
})

describe('a live workflow whose write no longer fits (ADR 0067)', () => {
  const stoppedRow = needsOf({ ...ALICE, stopped: [], stopped_total: 0, live_checks: [(liveCheckHome as HomeOut).live_checks[0]!] }).shown.find((need) => need.kind === 'live_check') as Need

  it('is one row that says the run was stopped, what no longer fits and who can fix it, with no button for our block', () => {
    const html = render(<NeedItem need={stoppedRow} card now={NOW} motion={STILL} />)
    expect(text(html)).toContain('Software watchlist was stopped before anything ran')
    expect(text(html)).toContain('Jira project SUP now needs Component/s on new tickets. A Jira admin can give Component/s a default or take it off the create screen.')
    expect(controls(html)).toEqual([])
  })
})

describe('a workflow whose GitHub repository moved (ADR 0065, amended 18 Dec 2026)', () => {
  const item = {
    use_case_id: 'uc_react',
    use_case_name: 'React release check',
    lines: ['facebook/react moved to react/react.'],
    moves: [{ repository: 'facebook/react', moved_to: 'react/react' }],
    renaming: null,
  }
  const rowOf = (renaming: RenamingView | null) => needsOf({ ...ALICE, stopped: [], stopped_total: 0, repositories_moved: [{ ...item, renaming }] }).shown.find((n) => n.kind === 'moved') as Need

  it('offers Use react/react as its one button, and says what it makes', () => {
    const html = render(<NeedItem need={rowOf(null)} card now={NOW} motion={STILL} />)
    expect(controls(html).map((c) => [c.tag, c.name])).toEqual([['button', 'Use react/react']])
    expect(text(html)).toContain('Use react/react makes a new version for Deploy to live.')
  })

  it('while that version waits, opens the workflow instead, and never offers the button again', () => {
    const html = render(<NeedItem need={rowOf({ change_id: 'chg_01', renames: item.moves, stage: 'to_deploy', moved_again: false })} card now={NOW} motion={STILL} />)
    expect(controls(html).map((c) => [c.tag, c.name])).toEqual([['a', 'Open the workflow']])
    expect(text(html)).toContain('A new version that reads react/react waits for Deploy to live.')
  })
})
