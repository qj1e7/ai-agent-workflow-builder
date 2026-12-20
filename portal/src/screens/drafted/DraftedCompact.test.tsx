import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import approvalOff from '../../../../contracts/fixtures/builder/drafted.approval-off.json'
import discarded from '../../../../contracts/fixtures/builder/drafted.discarded.json'
import drafting from '../../../../contracts/fixtures/builder/drafted.drafting.json'
import notChanged from '../../../../contracts/fixtures/builder/drafted.not-changed.json'
import notDrafted from '../../../../contracts/fixtures/builder/drafted.not-drafted.json'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import waiting from '../../../../contracts/fixtures/builder/drafted.waiting.json'
import { ApiProvider } from '../../api/context'
import { draftedKey } from '../../api/draftedQueries'
import { createDevSession } from '../../api/session'
import type { DraftedWorkflowView } from '../../api/types'
import { OpensInPanel, panelKey, type PanelItem } from '../../ui/sidePanel'
import { ChatProvider } from '../home/ChatProvider'
import { DraftedCard } from './DraftedCard'

const scope = createDevSession(null).cacheScope()
const READY = ready as DraftedWorkflowView

function inChat(view: DraftedWorkflowView, { revision = view.card_revision, shown = null }: { revision?: number; shown?: PanelItem | null } = {}): string {
  const queryClient = new QueryClient()
  queryClient.setQueryData(draftedKey(scope, view.drafted_id), view)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <ChatProvider>
            <OpensInPanel.Provider value={{ shown, open: () => undefined, show: () => undefined }}>
              <DraftedCard draftedId={view.drafted_id} revision={revision} />
            </OpensInPanel.Provider>
          </ChatProvider>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<(?:button|a)\b[^>]*>([\s\S]*?)<\/(?:button|a)>/g)].map((m) => text(m[1] ?? ''))

describe('the newest revision’s card in the chat', () => {
  it('is its title, where it stands and one Open the draft button, with nothing the draft pane holds', () => {
    const html = inChat(READY)
    const words = text(html)
    expect(words).toContain('Release check')
    expect(words).toContain('Revision 2 Draft')
    expect(buttons(html)).toEqual(['Open the draft'])
    expect(html).toContain(`data-opens="${panelKey({ kind: 'draft', id: READY.drafted_id })}"`)
    for (const held of ['data-in-short', 'Send for approval', 'Discard', 'Ask for a change', 'How it was built']) expect(html, held).not.toContain(held)
  })

  it('says where the draft stands in one line', () => {
    expect(text(inChat(waiting as DraftedWorkflowView))).toContain('Waiting for an Approver')
    expect(text(inChat(approvalOff as DraftedWorkflowView))).toContain('Approval is off, so it goes live as soon as you deploy it.')
  })

  it('hides its button while the pane shows this draft, since a flow shows once', () => {
    const html = inChat(READY, { shown: { kind: 'draft', id: READY.drafted_id } })
    expect(buttons(html)).toEqual([])
    expect(text(html)).toContain('Release check')
  })

  it('keeps its button when the pane shows another draft', () => {
    expect(buttons(inChat(READY, { shown: { kind: 'draft', id: 'dw_other' } }))).toEqual(['Open the draft'])
  })

  it('leaves an older revision as the one line it was', () => {
    const html = inChat(READY, { revision: 0 })
    expect(text(html)).toContain(`Revision 0. Revision ${String(READY.card_revision)} is below.`)
    expect(buttons(html)).toEqual([])
  })

  it('leaves a discarded, a drafting and a not drafted card as they were', () => {
    expect(text(inChat(discarded as DraftedWorkflowView))).toContain('Discarded. Nothing went live.')
    expect(text(inChat(drafting as DraftedWorkflowView))).toContain('Drafting it as an n8n workflow')
    expect(buttons(inChat(notDrafted as DraftedWorkflowView))).not.toContain('Open the draft')
  })

  it('says first that a change wasn’t made, so the draft as it was never reads as the change', () => {
    const html = inChat(notChanged as DraftedWorkflowView)
    expect(text(html)).toContain('I couldn’t make that change. The draft is as it was.')
    expect(html).toContain('role="status"')
    expect(buttons(html)).toEqual(['Open the draft'])
  })
})
