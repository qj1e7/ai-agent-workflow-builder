import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import discarded from '../../../../contracts/fixtures/builder/drafted.discarded.json'
import open from '../../../../contracts/fixtures/builder/drafted.sandbox-open.json'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import waiting from '../../../../contracts/fixtures/builder/drafted.waiting.json'
import withdrawn from '../../../../contracts/fixtures/builder/deploy-approval.withdrawn.json'
import { ApiProvider } from '../../api/context'
import { draftedKey } from '../../api/draftedQueries'
import { createDevSession } from '../../api/session'
import type { DraftedWorkflowView, DeployApprovalView } from '../../api/types'
import { ChatProvider } from '../home/ChatProvider'
import { DraftedCard } from './DraftedCard'
import { sureDiscard } from './drafted'
import { DeployApproval, deployApprovalPill } from './DeployApprovalPage'

const scope = createDevSession(null).cacheScope()
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replaceAll('&quot;', '"').replace(/\s+/g, ' ').trim()
/** The card's foot and links. The Approval step buttons sit in its body and have their own tests. */
const buttons = (html: string) =>
  [...html.matchAll(/<(?:button|a)\b[^>]*>([\s\S]*?)<\/(?:button|a)>/g)].map((m) => text(m[1] ?? '')).filter((label) => !/^(?:Remove the step|Put it back)/.test(label))

function render(node: React.ReactNode, view?: DraftedWorkflowView): string {
  const queryClient = new QueryClient()
  if (view) queryClient.setQueryData(draftedKey(scope, view.drafted_id), view)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <ChatProvider>{node}</ChatProvider>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const card = (view: DraftedWorkflowView) => render(<DraftedCard draftedId={view.drafted_id} revision={view.card_revision} />, view)
const READY = ready as DraftedWorkflowView
const WAITING = waiting as DraftedWorkflowView

describe('Discard on a drafted workflow’s card', () => {
  it('sits last among a draft’s buttons for the person who drafted it', () => {
    expect(buttons(card(READY))).toEqual(['Ask for a change', 'Edit in the sandbox', 'Send for approval', 'Discard'])
  })

  it('stays while it waits for approval, as the only button, since discarding withdraws the approval', () => {
    expect(buttons(card(WAITING))).toEqual(['Discard'])
  })

  it('is not there for anyone the platform doesn’t let discard it, or while it is open in the sandbox', () => {
    expect(buttons(card({ ...READY, can_discard: false }))).not.toContain('Discard')
    expect(buttons(card(open as DraftedWorkflowView))).not.toContain('Discard')
  })

  it('asks first, in Stop editing’s way, and says a waiting approval is withdrawn', () => {
    expect(sureDiscard(READY)).toBe('Discard this draft? You can’t get it back.')
    expect(sureDiscard(WAITING)).toBe('Discard this draft? Its waiting approval is withdrawn, and you can’t get it back.')
  })

  it('settles into one line once discarded, with no buttons', () => {
    const html = card(discarded as DraftedWorkflowView)
    expect(text(html)).toContain('Release check')
    expect(text(html)).toContain('Discarded')
    expect(text(html)).toContain('Discarded. Nothing went live.')
    expect(buttons(html)).toEqual([])
  })

  it('names the revision it was discarded at, not the one its card started from (walkthrough 3, D2-06)', () => {
    const view = discarded as DraftedWorkflowView
    expect([view.card_revision, view.revision], 'an answer made revision 2 on revision 1’s card').toEqual([1, 2])
    const words = text(card(view))
    expect(words).toContain('Revision 2')
    expect(words).not.toContain('Revision 1')
  })
})

describe('the approval page of a discarded draft', () => {
  it('reads Withdrawn, says why, and offers no Approve', () => {
    const view = withdrawn as DeployApprovalView
    const html = render(<DeployApproval view={view} />)
    expect(deployApprovalPill(view).label).toBe('Withdrawn')
    expect(text(html)).toContain('Withdrawn, because the draft was discarded. Nothing went live.')
    expect(buttons(html)).not.toContain('Approve and deploy')
  })
})
