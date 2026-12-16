import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import askAbove from '../../../../contracts/fixtures/builder/drafted.ask-above.json'
import askChosen from '../../../../contracts/fixtures/builder/drafted.ask-above-chosen.json'
import askEvery from '../../../../contracts/fixtures/builder/drafted.ask-every-time.json'
import askNotCounted from '../../../../contracts/fixtures/builder/drafted.ask-not-counted.json'
import askQuestion from '../../../../contracts/fixtures/builder/drafted.ask-above-question.json'
import { ApiProvider } from '../../api/context'
import { draftedKey } from '../../api/draftedQueries'
import { createDevSession } from '../../api/session'
import type { DraftedWorkflowView } from '../../api/types'
import { ChatProvider } from '../home/ChatProvider'
import { DraftedCard } from './DraftedCard'
import { DraftedSettings, unfixedOf, unsavedOf } from './DraftedSettings'
import { useSend } from './SendDraft'

const scope = createDevSession(null).cacheScope()
const ABOVE = askAbove as DraftedWorkflowView
const CHOSEN = askChosen as DraftedWorkflowView
const EVERY = askEvery as DraftedWorkflowView
const NOT_COUNTED = askNotCounted as DraftedWorkflowView
const QUESTION = askQuestion as DraftedWorkflowView

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })

function within(node: ReactNode, queryClient = new QueryClient()): string {
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={() => Promise.resolve(json({}))} origin="http://portal.test" baseUrl="http://portal.test">
        <MemoryRouter>
          <ChatProvider>{node}</ChatProvider>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const card = (view: DraftedWorkflowView) => {
  const queryClient = new QueryClient()
  queryClient.setQueryData(draftedKey(scope, view.drafted_id), view)
  return within(<DraftedCard draftedId={view.drafted_id} revision={view.card_revision} />, queryClient)
}

describe('a draft whose Ask an Approver step may ask above a number', () => {
  it('has the Approval step row, with Every time, Only above, and 20 in a box marked as a guess', () => {
    const html = card(ABOVE)
    expect(text(html)).toContain('Approval step')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Every time', 'Only above']))
    expect(html).toMatch(/aria-pressed="true"[^>]*>Only above/)
    expect(html).toMatch(/<input[^>]*aria-label="Records, 1 to 100"[^>]*value="20"/)
    expect(text(html)).toContain('records')
    expect(text(html)).toContain('From team defaults. A guess you can change.')
    expect(html).not.toContain('aria-invalid="true"')
  })

  it('says the number in the Approves row, from the server’s fields', () => {
    expect(text(card(ABOVE))).toContain('Approves An Approver, once, before it goes live. Then any Approver except you, only above 20 records.')
    expect(text(card(CHOSEN))).toContain('only above 50 records.')
  })

  it('keeps the send button’s own word while the number is fine', () => {
    expect(buttons(card(ABOVE))).toContain('Send for approval')
  })

  it('shows a number the person typed as theirs, with no guess note', () => {
    const html = card(CHOSEN)
    expect(html).toMatch(/<input[^>]*value="50"/)
    expect(text(html)).not.toContain('A guess you can change.')
  })

  it('shows Every time pressed, with no box, where the person chose it', () => {
    const html = card(EVERY)
    expect(html).toMatch(/aria-pressed="true"[^>]*>Every time/)
    expect(html).not.toContain('aria-label="Records, 1 to 100"')
    expect(text(html)).toContain('Approves An Approver, once, before it goes live. Then any Approver except you, on each run.')
  })
})

const ID = 'ask_above:Ask an Approver'

function Button({ fixFirst, disabled }: { fixFirst?: string; disabled?: boolean }) {
  const send = useSend({ simulation: null, atOnce: false, start: null, read: () => Promise.resolve(null), deploy: () => Promise.resolve(null), fix: null, change: null, ...(fixFirst ? { fixFirst } : {}), ...(disabled ? { disabled } : {}) })
  return <>{send.button}</>
}

describe('a number that isn’t a whole number from 1 to 100', () => {
  it.each(['0', '150', '', '2.5', 'abc'])('says so beside %j, marks the box, and holds the draft', (typed) => {
    const edits = { [ID]: typed }
    const html = within(<DraftedSettings view={ABOVE} ask={{ edits, type: () => undefined }} />)
    expect(text(html)).toContain('Use a whole number from 1 to 100.')
    expect(html).toMatch(/<input[^>]*aria-invalid="true"/)
    expect(html, 'a number to fix never has a tick beside it').toMatch(/aria-label="To fix"/)
    expect(html).toMatch(/aria-describedby="ask-bad-[^"]+"/)
    expect(html).toMatch(/id="ask-bad-[^"]+" class="[^"]*" role="alert">Use a whole number from 1 to 100\./)
    expect(text(html)).toContain('any Approver except you, above a number of records. Fix the number first.')
    expect(unfixedOf(ABOVE, edits)).toBe(true)
  })

  it('reads Fix the number first on the send button, which waits', () => {
    const html = within(<Button fixFirst="Fix the number first" />)
    expect(buttons(html)).toEqual(['Fix the number first'])
    expect(html).toContain('disabled')
  })

  it('is fine at the limits, and holds the button only while a new number is on its way', () => {
    for (const typed of ['1', '100']) expect(unfixedOf(ABOVE, { [ID]: typed })).toBe(false)
    expect(unsavedOf(ABOVE, {})).toBe(false)
    expect(unsavedOf(ABOVE, { [ID]: '30' })).toBe(true)
    expect(unsavedOf(ABOVE, { [ID]: '20' })).toBe(false)
    expect(unsavedOf(ABOVE, { [ID]: '0' })).toBe(false)
  })
})

describe('a count that can’t be trusted', () => {
  it('has no number box, and says only the server’s reason', () => {
    const html = card(NOT_COUNTED)
    const reason = 'Asks every time, because “Send to the HR API” can change many records at once.'
    expect(text(html)).toContain(`Approval step ${reason}`)
    expect(html).not.toContain('aria-label="Records, 1 to 100"')
    expect(buttons(html)).not.toContain('Only above')
    expect(buttons(html)).toContain('Send for approval')
  })
})

describe('a number the person must answer', () => {
  it('asks When should “Ask an Approver” ask? with the server’s choices and a box to type in, and holds the send button', () => {
    const html = card(QUESTION)
    expect(text(html)).toContain('When should “Ask an Approver” ask?')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Every time', 'Only above 50 records', 'Only above 90 records', 'Only above 20 records', 'Another number']))
    expect(buttons(html)).not.toContain('Send for approval')
    expect(text(html)).toContain('Answer 1 question first')
  })
})
