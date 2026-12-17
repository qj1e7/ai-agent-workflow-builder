import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import aliceHome from '../../../../contracts/fixtures/builder/home.alice.json'
import liveCheckHome from '../../../../contracts/fixtures/builder/home.alice.live-check.json'
import noAnswerHome from '../../../../contracts/fixtures/builder/home.alice.no-answer.json'
import newsHome from '../../../../contracts/fixtures/builder/home.alice.settings-news.json'
import againReady from '../../../../contracts/fixtures/builder/deploy-again.ready.json'
import { ApiProvider } from '../../api/context'
import { deployAgainKey } from '../../api/draftedQueries'
import { createDevSession } from '../../api/session'
import type { DeployAgainView, HomeOut } from '../../api/types'
import { needsOf } from './home'
import { NeedRows } from './NeedsSection'

const NOW = new Date('2026-11-04T15:00:00+08:00')
const needs = needsOf(aliceHome as unknown as HomeOut).shown
const draw = (tiles: boolean) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <NeedRows needs={needs} now={NOW} more={null} tiles={tiles} />
    </MemoryRouter>,
  )
/** Needs you as the app draws it, with the platform's answers a row asks for, so a row that reads one draws as it would. */
const drawHome = (home: HomeOut, tiles: boolean, again?: DeployAgainView) => {
  const session = createDevSession(null)
  const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  if (again) client.setQueryData(deployAgainKey(session.cacheScope(), again.use_case_id), again)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <NeedRows needs={needsOf(home).shown} now={NOW} more={null} tiles={tiles} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()

describe('a request nobody answered (ADR 0076)', () => {
  const rowIn = (tiles: boolean): string => drawHome(noAnswerHome as unknown as HomeOut, tiles)

  it.each([true, false])('says the next step and offers Put away beside the link, never inside it (tiles: %s)', (tiles) => {
    const html = rowIn(tiles)
    expect(text(html)).toBe('Nobody answered in time for Software watchlist Nothing was written. Run it again to ask again. Put away')
    expect(html).toMatch(/<a\b[^>]*href="\/workflows\/uc_01JB7"[\s\S]*?<\/a>\s*<button\b/)
    expect(html.match(/<button\b/g)).toHaveLength(1)
  })

  it('names the row it puts away to a screen reader', () => {
    const [, labelledBy] = /<button\b[^>]*aria-describedby="([^"]+)"/.exec(rowIn(true)) ?? []
    expect(rowIn(true)).toContain(`id="${labelledBy ?? 'none'}"`)
  })
})

describe('a change another Admin made (ADR 0076)', () => {
  it.each([true, false])('says who changed what, opens the setting and offers Put away (tiles: %s)', (tiles) => {
    const html = drawHome(newsHome, tiles)
    expect(text(html)).toBe('The approval settings changed Bob made Dave a backup Approver. Put away')
    expect(html).toMatch(/<a\b[^>]*href="\/settings\?tab=approval"[\s\S]*?<\/a>\s*<button\b/)
  })
})

describe('Needs you’s two looks', () => {
  it('keeps the compact rows in the chat’s card and the side panel: one list, no group headings, a small dot, no tile mark', () => {
    const html = draw(false)
    expect(html).not.toMatch(/<h[23][^>]*>/)
    expect(html).not.toMatch(/Do now|Set up/)
    expect(html).not.toMatch(/_tiles_|_mark_/)
    expect(html).toMatch(/_dot_/)
  })

  it('draws bright tiles with a mark on Home, in one list with no group headings', () => {
    const html = draw(true)
    expect(html).not.toMatch(/<h[23][^>]*>/)
    expect(html).toMatch(/_tiles_/)
    expect(html).toMatch(/_mark_/)
    expect(html).not.toMatch(/_dot_/)
  })

  it('draws the next step under a turned-off workflow’s tile, as its page’s banner says it, and not in the compact rows', () => {
    const home = { ...(aliceHome as unknown as HomeOut), fixes: [{ use_case_id: 'uc_moved', use_case_name: 'Weekly closed tickets to Teams', why: 'system_moved' as const }] }
    const drawn = (tiles: boolean, again?: DeployAgainView) => drawHome(home, tiles, again)
    const ready = { ...(againReady as DeployAgainView), use_case_id: 'uc_moved' }
    expect(drawn(true, ready)).toContain('A system it uses has another address or account now. Deploy to live again to turn it back on.')
    expect(drawn(false, ready)).not.toContain('Deploy to live again to turn it back on.')
    const REFUSED = 'It can’t go live again as it is. Jira project MOCK not found. Change it through a sandbox copy, then deploy the change to live.'
    const refused = drawn(true, { ...ready, can_deploy: false, why_not_deploy: REFUSED })
    expect(refused, 'a step a check refuses is never offered (walk 7, minor 2)').toContain(`A system it uses has another address or account now. ${REFUSED}`)
    expect(refused).not.toContain('Deploy to live again')
    expect(drawn(true), 'until the platform has answered, no step').not.toContain('Deploy to live again')
  })

  it('says under a live check’s tile what no longer fits and who can fix it, as the workflow’s page, with the tile its one link (ADR 0067)', () => {
    const home = { ...(aliceHome as unknown as HomeOut), stopped: [], stopped_total: 0, live_checks: (liveCheckHome as unknown as HomeOut).live_checks }
    const [tile = ''] = drawHome(home, true).match(/<li data-home-item="live_check:uc_01JB7"[\s\S]*?<\/li>/) ?? []
    expect(text(tile)).toBe(
      'Software watchlist was stopped before anything ran Jira project SUP now needs Component/s on new tickets. A Jira admin can give Component/s a default or take it off the create screen.',
    )
    expect(tile.match(/<a\b[^>]*>/g)).toEqual([expect.stringContaining('href="/workflows/uc_01JB7"')])
    expect(tile).not.toContain('<button')
    expect(drawHome(home, false), 'the compact rows keep one line').not.toContain('A Jira admin can')
  })
})
