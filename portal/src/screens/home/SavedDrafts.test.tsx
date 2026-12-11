import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import draftsFixture from '../../../../contracts/fixtures/builder/drafts.json'
import { ApiProvider } from '../../api/context'
import { draftsKey } from '../../api/plannerQueries'
import { createDevSession } from '../../api/session'
import type { DraftView } from '../../api/types'
import { DRAFT_SAVED } from './ChatProvider'
import { KEPT_DRAFT_STILL_SAVED, SAVED_DRAFTS, SavedDrafts, savedRow } from './SavedDrafts'
import { SETTLED_KEEPS } from './SetupCard'

/**
 * #416 review (I5): a set-up card left unfinished is saved, and Home lists it under the Planner's box, apart from Workflows and its
 * count. Each one reopens in the chat and can be discarded, so no saved card is ever out of reach (principles 5 and 9).
 */
const NOW = new Date('2026-11-04T16:00:00+08:00')
const DRAFTS = draftsFixture.drafts as DraftView[]
const UNNAMED: DraftView = { ...(DRAFTS[0] as DraftView), draft_id: 'drf-unnamed', content: { text: 'every friday tell me about pandas' } }

function draw(drafts: readonly DraftView[] | undefined): string {
  const session = createDevSession(null)
  const queryClient = new QueryClient()
  if (drafts) queryClient.setQueryData(draftsKey(session.cacheScope()), drafts)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <SavedDrafts now={NOW} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()

describe('Saved drafts on Home', () => {
  it('lists each saved card under its own heading, with its name, what it still needs and when it was saved', () => {
    const said = text(draw(DRAFTS))
    expect(said).toContain(SAVED_DRAFTS)
    expect(said).toContain('Nudge stale tickets')
    expect(said).toContain(savedRow(DRAFTS[0] as DraftView, NOW).sub)
    expect(savedRow(DRAFTS[0] as DraftView, NOW).sub).toMatch(/Last saved /)
  })

  it('reopens each card in the chat from its row', () => {
    const html = draw(DRAFTS)
    expect(html).toContain('href="/?draft=drf-7f3a2c"')
  })

  it('offers Discard on each row, named for the card, so a screen reader hears which one', () => {
    const html = draw(DRAFTS)
    expect(html).toMatch(/<button[^>]*aria-label="Discard Nudge stale tickets"[^>]*>/)
  })

  it('names a card with no name as a new workflow, never an empty row', () => {
    expect(savedRow(UNNAMED, NOW).name).toBe('New workflow')
    expect(savedRow(UNNAMED, NOW).sub).toContain('Only your words are saved.')
  })

  it('draws nothing when nothing is saved, or before the list is read', () => {
    expect(draw([])).toBe('')
    expect(draw(undefined)).toBe('')
  })

  it('is where every message about a saved card points, never Workflows', () => {
    for (const words of [DRAFT_SAVED, SETTLED_KEEPS, KEPT_DRAFT_STILL_SAVED]) {
      expect(words).toContain(SAVED_DRAFTS)
      expect(words).not.toContain('Workflows')
    }
  })
})
