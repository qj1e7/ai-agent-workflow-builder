import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import built from '../../../../contracts/fixtures/builder/drafted.sandbox-built.json'
import open from '../../../../contracts/fixtures/builder/drafted.sandbox-open.json'
import readBack from '../../../../contracts/fixtures/builder/drafted.sandbox-read-back.json'
import refused from '../../../../contracts/fixtures/builder/drafted.sandbox-refused.json'
import unavailable from '../../../../contracts/fixtures/builder/drafted.sandbox-unavailable.json'
import { ApiProvider } from '../../api/context'
import { draftedKey } from '../../api/draftedQueries'
import { createDevSession } from '../../api/session'
import type { DraftedWorkflowView } from '../../api/types'
import { ChatProvider } from '../home/ChatProvider'
import { SANDBOX_DIDNT_ANSWER } from './drafted'
import { DraftedCard } from './DraftedCard'

const scope = createDevSession(null).cacheScope()
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replaceAll('&quot;', '"').replace(/\s+/g, ' ').trim()
/** The card's foot and links. The Approval step buttons sit in its body and have their own tests. */
const buttons = (html: string) =>
  [...html.matchAll(/<(?:button|a)\b[^>]*>([\s\S]*?)<\/(?:button|a)>/g)].map((m) => text(m[1] ?? '')).filter((label) => !/^(?:Remove the step|Put it back)/.test(label))

function card(view: DraftedWorkflowView): string {
  const queryClient = new QueryClient()
  queryClient.setQueryData(draftedKey(scope, view.drafted_id), view)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <ChatProvider>
            <DraftedCard draftedId={view.drafted_id} revision={view.card_revision} />
          </ChatProvider>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const BUILT = built as DraftedWorkflowView
const withSandbox = (sandbox: NonNullable<DraftedWorkflowView['sandbox']>, rest: Partial<DraftedWorkflowView> = {}): DraftedWorkflowView => ({ ...BUILT, sandbox, ...rest })

describe('the sandbox on the draft card', () => {
  it('built: says it has only practice keys, and offers Edit in the sandbox beside Deploy to live', () => {
    const html = card(BUILT)
    expect(text(html)).toContain('Built in the sandbox. It has only practice keys, which are fake logins, so nothing there reaches a real system.')
    expect(buttons(html)).toEqual(['Ask for a change', 'Edit in the sandbox', 'Send for approval', 'Discard'])
  })

  it('read back from the sandbox reads like a built draft', () => {
    const html = card(readBack as DraftedWorkflowView)
    expect(text(html)).toContain('Built in the sandbox.')
    expect(buttons(html)).toContain('Edit in the sandbox')
  })

  it('building: says so and waits for the sandbox, with no Deploy to live and no Edit in the sandbox', () => {
    const html = card(withSandbox({ state: 'building', workflow_id: null, findings: [], sent_back: false }, { can_edit_in_n8n: false, can_deploy: false, why_not_deploy: 'Waiting for the sandbox' }))
    expect(text(html)).toContain('Building it in the sandbox.')
    expect(text(html)).toContain('Waiting for the sandbox')
    expect(buttons(html)).toEqual(['Ask for a change', 'Discard'])
    expect(html).not.toContain('disabled')
  })

  it('refused after a fix was tried: gives n8n’s words as advice and asks for a change first', () => {
    const view = { ...(refused as DraftedWorkflowView), can_deploy: false, why_not_deploy: 'Ask for a change first' }
    const html = card(view)
    expect(text(html)).toContain('The sandbox refused it, even after I tried a fix. n8n said: “Could not find property option "every" for the block "Every Monday"”. Ask for a change and say what to do differently.')
    expect(text(html)).toContain('Ask for a change first')
    expect(buttons(html)).toContain('Ask for a change')
    expect(buttons(html)).not.toContain('Send for approval')
  })

  it('refused before a fix was tried does not claim one', () => {
    const view = withSandbox({ state: 'refused', workflow_id: null, findings: ['Bad block.'], sent_back: false }, { can_edit_in_n8n: false })
    expect(text(card(view))).toContain('The sandbox refused it. n8n said: “Bad block”. Ask for a change')
    expect(text(card(view))).not.toContain('even after I tried a fix')
  })

  it('a question still waiting comes before the sandbox’s hold', () => {
    const html = card(refused as DraftedWorkflowView)
    expect(text(html)).toContain('Answer 1 question first')
    expect(text(html)).not.toContain('Ask for a change first')
  })

  it('no answer: says so and offers Try again in place of Deploy to live', () => {
    const html = card(withSandbox({ state: 'not_answered', workflow_id: null, findings: [], sent_back: false }, { can_edit_in_n8n: false, can_deploy: false, why_not_deploy: SANDBOX_DIDNT_ANSWER }))
    expect(text(html)).toContain('The sandbox didn’t answer.')
    expect(text(html)).not.toContain(SANDBOX_DIDNT_ANSWER)
    expect(buttons(html)).toEqual(['Ask for a change', 'Try again', 'Discard'])
    expect(buttons(html)).not.toContain('Send for approval')
  })

  it('no answer behind a question: the question comes first, as the platform says', () => {
    const html = card(withSandbox({ state: 'not_answered', workflow_id: null, findings: [], sent_back: false }, { can_edit_in_n8n: false, can_deploy: false, why_not_deploy: 'Answer 1 question first' }))
    expect(text(html)).toContain('Answer 1 question first')
    expect(buttons(html)).toEqual(['Ask for a change', 'Discard'])
  })

  it('unavailable: says nothing about a sandbox and offers no sandbox button', () => {
    const html = card(unavailable as DraftedWorkflowView)
    expect(text(html)).not.toMatch(/sandbox/i)
    expect(buttons(html)).toEqual(['Ask for a change', 'Send for approval', 'Discard'])
  })

  it('open: the person who opened it has the sandbox editor link, Done in the sandbox and Stop editing, and nothing else', () => {
    const html = card(open as DraftedWorkflowView)
    expect(text(html)).toContain('Open in the sandbox editor, with practice keys only.')
    expect(html).toContain('href="http://sandbox.localhost:5690/workflow/wfSandboxCopy01"')
    expect(buttons(html)).toEqual(['Edit in the sandbox (opens in a new tab)', 'Done in the sandbox', 'Stop editing'])
  })

  it('open for someone else: only the words, no buttons', () => {
    const view = open as DraftedWorkflowView
    const html = card({ ...view, in_n8n: { ...view.in_n8n!, editor_url: null } })
    expect(text(html)).toContain('Carol has it open in the sandbox.')
    expect(buttons(html)).toEqual([])
  })
})
