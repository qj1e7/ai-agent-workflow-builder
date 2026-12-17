import alice from '@contracts/fixtures/approvals/apr_01JB8.alice.json'
import { readFileSync } from 'node:fs'
import erin from '@contracts/fixtures/approvals/access_review.erin.json'
import bobTwo from '@contracts/fixtures/approvals/access_review.bob.json'
import bob from '@contracts/fixtures/approvals/apr_01JB8.bob.json'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { refusalLabel } from '../../api/labels'
import type { ApprovalStepView, ApprovalView, ReadFieldView, ReadRowView } from '../../api/types'
import { declineReasons, partyOf, stepsAfter } from './decision'
import { WhatItRead } from './ApprovalAsk'
import { RunDecision, type RunDecisionProps } from './RunDecision'
import { NO_QUESTIONS } from './questions'
import { factsOf } from './words'

const BOB = bob as ApprovalView
const ALICE = alice as ApprovalView
const ERIN = erin as ApprovalView
const BOB_TWO = bobTwo as ApprovalView
const AT = '2026-11-03T01:04:00Z'
const NOW = new Date('2026-11-03T10:00:00+08:00')
const FOUND = 'LangGraph 1.2.16 is out (2 Nov).'
const BODY = 'LangGraph has 2 new releases on GitHub (langchain-ai/langgraph) newer than our version 1.2.14:\n- 1.2.16\n- 1.2.15\n\nProposed by the AI workflow builder.'

const nameOf = (id: string) => ({ alice: 'Alice', bob: 'Bob', carol: 'Carol' })[id] ?? id
const idle: RunDecisionProps['decision'] = { pending: null, recorded: null, steps: null, error: null, decide: () => undefined }
const decidedAs = (approval: ApprovalView, status: ApprovalStepView['status'], reason: string | null = null): ApprovalView => ({
  ...approval,
  you_can_decide: false,
  why_not: 'not_open',
  steps: approval.steps.map((step) => ({ ...step, status, decided_by: 'bob', decided_at: AT, reason })),
})

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replaceAll('&amp;', '&').replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((match) => text(match[1] ?? ''))

function draw(approval: ApprovalView, over: Partial<RunDecisionProps> & { me?: string } = {}): string {
  const { me = 'bob', ...rest } = over
  return renderToStaticMarkup(
    <MemoryRouter>
      <RunDecision
        approval={approval}
        found={FOUND}
        tense="wants"
        decision={idle}
        facts={null}
        reasons={declineReasons('software_watchlist')}
        requester="Alice"
        questions={NO_QUESTIONS}
        me={me}
        party={partyOf(approval, me)}
        nameOf={nameOf}
        next={null}
        now={NOW}
        {...rest}
      />
    </MemoryRouter>,
  )
}

describe('the run page’s decision, for an Approver while it waits', () => {
  const html = draw(BOB)

  it('leads with what was found, then what the run wants to do, then the ticket as a small preview', () => {
    const words = text(html)
    expect(words.indexOf(FOUND)).toBe(0)
    expect(words.indexOf('This run wants to create 1 Jira ticket in MOCK:')).toBeGreaterThan(words.indexOf(FOUND))
    expect(words.indexOf('Upgrade LangGraph from 1.2.14 to 1.2.16')).toBeGreaterThan(words.indexOf('This run wants'))
    expect(words).toContain('LangGraph has 2 new releases on GitHub (langchain-ai/langgraph) newer than our version 1.2.14:')
  })

  it('says who decides and when they were asked', () => {
    expect(text(html)).toContain('An Approver decides in the Portal (notice in Teams 10:14).')
  })

  it('says when the request ends, and that nothing is written if nobody answers (ADR 0076)', () => {
    expect(text(html)).toContain('Ends Thursday at 10:14. If nobody answers, nothing is written.')
    expect(text(draw({ ...BOB, expires_at: null })), 'a request from before requests ended').not.toContain('Ends')
  })

  it('offers Ask Alice, Approve and Decline in the same block, with one main button', () => {
    expect(buttons(html)).toEqual(['Ask Alice', 'Approve', 'Decline'])
    expect(html.match(/class="[^"]*primary/g)).toHaveLength(1)
  })

  it('opens the whole ticket, exactly as it will be written, behind Show full text', () => {
    expect(html).toMatch(/<details[^>]*>[\s\S]*Show full text[\s\S]*<\/details>/)
    const full = text(html)
    expect(full).toContain('Where Jira project MOCK on the practice Jira Summary Upgrade LangGraph from 1.2.14 to 1.2.16 Details')
    expect(full).toContain(BODY.replace(/\s+/g, ' '))
  })

  it('shows every other field the write carries when the full text is open, so nothing that will be written is hidden', () => {
    const [ticket] = BOB.actions
    if (!ticket) throw new Error('the fixture has one action')
    const fields = { ...ticket.fields, issue_type: 'Task', labels: ['upgrade', 'fastapi'] }
    expect(text(draw({ ...BOB, actions: [{ ...ticket, fields }] }))).toContain('Issue type Task Labels upgrade, fastapi')
  })

  it('leaves out what the page no longer carries: the AI’s summary, Not checked, the old rows and the status', () => {
    const words = text(html)
    for (const gone of ['Summary by AI', 'Not checked', 'What will be written', 'Why you', 'Why not you', 'Sent', 'Waiting for approval', 'Needs your']) expect(words).not.toContain(gone)
    expect(html).not.toContain('data-run-pill')
    expect(html).not.toContain('data-approval-pill')
  })

  it('never says yes as a noun', () => {
    expect(text(html)).not.toMatch(/\byes\b/i)
  })
})

describe('the same decision for the person who started the run', () => {
  const html = draw(ALICE, { me: 'alice' })

  it('says they cannot approve their own run, and offers no way to', () => {
    expect(text(html)).toContain('An Approver decides in the Portal (notice in Teams 10:14). You can’t approve your own run.')
    expect(buttons(html)).toEqual([])
  })

  it('says when it ends too', () => {
    expect(text(html)).toContain('Ends Thursday at 10:14.')
  })

  it('says nothing about an end once it is decided', () => {
    expect(text(draw(decidedAs(ALICE, 'approved'), { me: 'alice' }))).not.toContain('Ends')
  })

  it('still shows the found line and the whole ticket', () => {
    expect(text(html)).toContain(FOUND)
    expect(text(html)).toContain('Upgrade LangGraph from 1.2.14 to 1.2.16')
    expect(html).toContain('Show full text')
  })
})

describe('someone who is not an Approver', () => {
  it('reads why they cannot decide, and has no buttons', () => {
    const html = draw({ ...BOB, you_can_decide: false, why_not: 'not_an_approver' }, { me: 'carol' })
    expect(text(html)).toContain('Only an Approver can decide.')
    expect(buttons(html)).toEqual([])
  })
})

describe('two Approvers, one after the other', () => {
  const TWO: ApprovalView = {
    ...BOB,
    steps: [
      { index: 0, label: 'First approver', status: 'approved', decided_by: 'carol', decided_at: '2026-11-03T01:01:00Z', reason: null, post: 'sent' },
      { index: 1, label: 'Second approver', status: 'open', decided_by: null, decided_at: null, reason: null, post: 'sent', sent_at: '2026-11-03T01:02:00Z' },
    ],
  }

  it('says whose turn it is, and who approved first, without yes', () => {
    const words = text(draw(TWO))
    expect(words).toContain('Step 2 of 2. Carol approved first.')
    expect(words).not.toMatch(/\byes\b/i)
    expect(buttons(draw(TWO))).toEqual(['Ask Alice', 'Approve', 'Decline'])
  })

  it('offers the first Approver nothing more once their approval is recorded here', () => {
    const open: ApprovalView = { ...TWO, steps: [{ ...TWO.steps[0]!, status: 'open', decided_by: null }, { ...TWO.steps[1]!, status: 'waiting' }] }
    const steps = stepsAfter(open.steps, { step: 0, by: 'bob', verdict: 'approve', at: AT, reason: null })
    const html = draw(open, { decision: { ...idle, recorded: 'approve', steps } })
    expect(buttons(html)).toEqual([])
  })
})

describe('the same structure once the request is decided', () => {
  it('right after approval: who approved, and that the ticket is being created, with the wants line in the present', () => {
    const steps = stepsAfter(BOB.steps, { step: 0, by: 'bob', verdict: 'approve', at: AT, reason: null })
    const html = draw(BOB, { tense: 'doing', decision: { ...idle, recorded: 'approve', steps }, facts: factsOf('awaiting_approval', { count: 1 }) })
    expect(text(html)).toContain('This run is creating 1 Jira ticket in MOCK:')
    expect(text(html)).toContain('Approved by Bob at 9:04. Creating the ticket…')
    expect(buttons(html)).toEqual([])
  })

  it('once written: the ticket’s key and a Created stamp, with the wants line in the past', () => {
    const html = draw(decidedAs(BOB, 'approved'), { tense: 'did', facts: factsOf('succeeded', { count: 1, refs: ['MOCK-22'] }) })
    expect(text(html)).toContain('This run created 1 Jira ticket in MOCK:')
    expect(text(html)).toContain('Approved by Bob at 9:04. MOCK-22 created.')
    expect(html).toMatch(/<span[^>]*aria-hidden="true"[^>]*>Created<\/span>/)
  })

  it('declined: who declined and why, that nothing was written, and what happens next, and never created', () => {
    const html = draw(decidedAs(BOB, 'declined', 'Not this week'), {
      me: 'alice',
      tense: 'wanted',
      facts: factsOf('rejected', { declinedBy: 'bob' }),
      next: 'The tickets will be proposed again at the next check, tomorrow at 8:00.',
    })
    expect(text(html)).toContain('This run wanted to create 1 Jira ticket in MOCK:')
    expect(text(html)).toContain('Declined by Bob at 9:04: not this week. Nothing was written. The tickets will be proposed again at the next check, tomorrow at 8:00.')
    expect(text(html)).not.toMatch(/\bcreated\b|Created/)
    expect(buttons(html)).toEqual([])
  })

  it('leaves out the found line when the run has none', () => {
    expect(text(draw(BOB, { found: null })).startsWith('This run wants to create')).toBe(true)
  })
})

describe('a request nobody decided in time, or that the platform lost', () => {
  it('keeps the ticket and says why nothing was written, with no yes', () => {
    const expired: ApprovalView = { ...BOB, you_can_decide: false, why_not: 'not_open', steps: BOB.steps.map((step) => ({ ...step, status: 'expired' as const })) }
    const html = draw(expired, { tense: 'wanted', facts: factsOf('expired') })
    expect(text(html)).toContain('This run wanted to create 1 Jira ticket in MOCK:')
    expect(text(html)).toContain('Upgrade LangGraph from 1.2.14 to 1.2.16')
    expect(text(html)).toContain('No one approved in time. Nothing was written, and it can’t be decided now.')
    expect(text(html)).not.toMatch(/\byes\b/i)
    expect(buttons(html)).toEqual([])
  })

  it('says a request whose answers can’t count can’t be decided, never that an Approver decides it or approved it', () => {
    for (const status of ['open', 'approved'] as const) {
      const stuck: ApprovalView = { ...BOB, you_can_decide: false, why_not: 'invalid_decisions', steps: BOB.steps.map((step) => ({ ...step, status, decided_by: status === 'approved' ? 'bob' : null })) }
      const html = draw(stuck)
      expect(text(html)).toContain(refusalLabel.invalid_decisions)
      expect(text(html)).not.toMatch(/An Approver decides|Approved by|already decided/)
      expect(buttons(html)).toEqual([])
    }
  })

  it('keeps the questions on a lost run’s request', () => {
    const lost = { ...decidedAs(BOB, 'approved'), questions: [{ question_id: 'q1', text: 'Is this urgent?', asked_by: 'bob', asked_at: AT, answer: null }] } as unknown as ApprovalView
    const html = draw(lost, { tense: 'wanted', facts: factsOf('lost') })
    expect(text(html)).toContain('Is this urgent?')
    expect(text(html)).toContain('but the run stopped before it could make the change. Nothing was written.')
  })
})

describe('the run page’s decision, for a request that proposes nothing', () => {
  const html = draw(ERIN, { found: null, me: 'erin' })
  const words = text(html)

  it('leads with what the Approver decides and never says 0 changes', () => {
    expect(words).toContain('Waiting for your approval.')
    expect(words).not.toMatch(/0 changes|wants to write/)
  })

  it('lists each next step with the block in quotes, its words and its system, and tags only those that change something', () => {
    expect(words).toContain('Next steps')
    expect(words).toContain('“Remove from group” Could change data in Microsoft Entra')
    expect(words).toContain('“Tell the team” Tells the team (Teams)')
    expect(html.match(/Changes something/g)).toHaveLength(1)
  })

  it('shows the count, the pass-on line and every item with every field in full, none hidden', () => {
    expect(words).toContain('2 items. Approving passes these on to the next steps.')
    for (const value of ['u-7f3a', 'alee@codesparks.example', 'Ann Lee', 'u-91c2', 'bko@codesparks.example', 'Ben Ko']) expect(words).toContain(value)
    expect(words).not.toMatch(/hidden/i)
  })

  it('reads every field name in plain words, never as n8n writes it', () => {
    for (const label of ['User principal name', 'Display name', 'Days since sign in', 'Member of']) expect(words).toContain(label)
    expect(words).not.toMatch(/userPrincipalName|daysSinceSignIn|memberOf/)
  })

  it('draws a list of fields as rows with plain labels, one group per entry, every value exact and no JSON', () => {
    expect(words.replaceAll('&quot;', '"')).toContain('Member of List Group id grp-entra-admins Display name Entra admins Roles ["Owner"] List Group id grp-gitlab-owners Display name GitLab owners Roles [] List')
    expect(html, 'the whole list is never drawn as JSON once it has rows').not.toContain('[{&quot;groupId')
    expect(html.match(/data-read-part/g), 'one group per entry of the list').toHaveLength(2)
  })

  it('offers Show field names as a button, so each field’s own name is one press away for the keyboard and touch too (the Fable review, minor 5)', () => {
    expect(buttons(html)).toContain('Show field names')
    expect(html, 'no name hides in a hover title').not.toMatch(/<dt title=/)
    expect(words, 'and the rows stay quiet until it is pressed').not.toMatch(/userPrincipalName|groupId/)
  })

  it('puts each field’s own name under its plain label once Show field names is pressed, and none where the label is the name as written', () => {
    const shown = text(renderToStaticMarkup(<WhatItRead items={ERIN.read} namesShown />))
    expect(shown).toContain('User principal name userPrincipalName')
    expect(shown, 'and on a row of a list').toContain('Group id groupId')
    expect(shown).toContain('Hide field names')
    const clash: ReadFieldView[] = [
      { name: 'software_id', label: '“software_id”', value: 'sw_1', kind: 'text', parts: [], as_written: true },
      { name: 'software_\u200bid', label: '“software_\\u200bid”', value: 'sw_2', kind: 'text', parts: [], as_written: true },
    ]
    const drawn = renderToStaticMarkup(<WhatItRead items={[{ fields: clash }]} namesShown />)
    expect(drawn, 'names that would look alike show as written, from the platform, with nothing under them').toContain('<dt>“software_id”</dt>')
    expect(drawn).toContain('<dt>“software_\\u200bid”</dt>')
    expect(drawn, 'and with no other name, the button has nothing to show').not.toContain('field names')
  })

  it('draws every value exactly, marks and all, at the top and in a row (the Fable review, major 1)', () => {
    const row = (label: string | null, name: string | null, value: string): ReadRowView => ({ label, name, value, kind: 'text', as_written: false })
    const fields: ReadFieldView[] = [
      { name: 'path', label: 'Path', value: 'src/**/a/** and __x__', kind: 'text', parts: [], as_written: false },
      {
        name: 'groups',
        label: 'Groups',
        value: '[{"name": "__admins__", "path": "src/**/a/**"}, "__x__"]',
        kind: 'list',
        parts: [[row('Name', 'name', '__admins__'), row('Path', 'path', 'src/**/a/**')], [row(null, null, '__x__')]],
        as_written: false,
      },
    ]
    const drawn = text(draw({ ...ERIN, read: [{ fields }] }, { found: null, me: 'erin' }))
    expect(drawn).toContain('Path src/**/a/** and __x__ Groups List Name __admins__ Path src/**/a/** __x__')
  })

  it('keeps List or Fields beside the label of a value drawn as rows, so fields and a list of them never draw the same (the Fable review, major 2)', () => {
    const id: ReadRowView = { label: 'Id', name: 'id', value: '1', kind: 'number', as_written: false }
    const fields: ReadFieldView = { name: 'owner', label: 'Owner', value: '{"id": 1}', kind: 'fields', parts: [[id]], as_written: false }
    const list: ReadFieldView = { ...fields, value: '[{"id": 1}]', kind: 'list' }
    const once = text(draw({ ...ERIN, read: [{ fields: [fields] }] }, { found: null, me: 'erin' }))
    const many = text(draw({ ...ERIN, read: [{ fields: [list] }] }, { found: null, me: 'erin' }))
    expect(once).toContain('Owner Fields Id 1 Number')
    expect(many).toContain('Owner List Id 1 Number')
  })

  it('draws a list of lone values one per line, and a list with nothing in it as its value', () => {
    const lone = (value: string) => [{ label: null, name: null, value, kind: 'text' as const, as_written: false }]
    const fields: ReadFieldView[] = [
      { name: 'tags', label: 'Tags', value: '["a", "b"]', kind: 'list', parts: [lone('a'), lone('b')], as_written: false },
      { name: 'none', label: 'None', value: '[]', kind: 'list', parts: [], as_written: false },
    ]
    const drawn = draw({ ...ERIN, read: [{ fields }] }, { found: null, me: 'erin' })
    expect(text(drawn)).toContain('Tags List a b None [] List')
    expect(drawn).not.toContain('[&quot;a&quot;')
  })

  it('draws values as plain text, never as links or markup', () => {
    const odd: ApprovalView = { ...ERIN, read: [{ fields: [{ name: 'note', label: 'Note', value: '<a href="https://x.example">go</a> https://y.example', kind: 'text', parts: [], as_written: false }] }] }
    const drawn = draw(odd, { found: null, me: 'erin' })
    expect(drawn).not.toContain('<a href')
    expect(drawn).toContain('&lt;a href=')
  })

  it('draws a long text value whole behind Show all, every mark as it is', () => {
    // Walk 5, minor 10 (M10-*): an agent's summary showed cut with "...". The Fable review of the rows, major 1: marks such as
    // ** stay, since taking them out changes what the run read (__admins__ would read admins).
    const report = `**Release:** 1.2.25\n${'Checked in full. '.repeat(40)}`
    const long: ApprovalView = { ...ERIN, read: [{ fields: [{ name: 'summary', label: 'Summary', value: report, kind: 'text', parts: [], as_written: false }] }] }
    const drawn = draw(long, { found: null, me: 'erin' })
    expect(drawn).toContain('<details')
    expect(text(drawn)).toContain('Show all')
    expect(drawn).toContain('**Release:** 1.2.25\nChecked in full.')
    expect(drawn.split('Checked in full.').length - 1, 'every word is there, behind Show all').toBeGreaterThanOrEqual(40)
  })

  it('tells a number, true or false, a list, fields and nothing from text that reads the same', () => {
    const field = (name: string, value: string, kind: ReadFieldView['kind']): ReadFieldView => ({ name, label: name, value, kind, parts: [], as_written: false })
    const fields = [
      field('code', '5', 'text'),
      field('count', '5', 'number'),
      field('said', 'null', 'text'),
      field('gone', 'null', 'empty'),
      field('on', 'true', 'true_or_false'),
      field('ids', '[]', 'list'),
      field('more', '{}', 'fields'),
    ]
    const drawn = text(draw({ ...ERIN, read: [{ fields }] }, { found: null, me: 'erin' }))
    expect(drawn).toContain('code 5 count 5 Number said null gone Empty on true True or false ids [] List more {} Fields')
    const nested: ReadFieldView = { ...field('owner', '{"n": 5, "on": true}', 'fields'), parts: [[{ label: 'N', name: 'n', value: '5', kind: 'number', as_written: false }, { label: 'On', name: 'on', value: 'true', kind: 'true_or_false', as_written: false }]] }
    expect(text(draw({ ...ERIN, read: [{ fields: [nested] }] }, { found: null, me: 'erin' })), 'and a row inside a list or fields too').toContain('owner Fields N 5 Number On true True or false')
  })

  it('says it needs two Approvers one after the other, and whose turn it is', () => {
    expect(words).toContain('Step 2 of 2. Bob approved first.')
    const first = draw({ ...ERIN, steps: ERIN.steps.map((step) => ({ ...step, status: step.index === 0 ? 'open' : 'waiting', decided_by: null })) }, { found: null, me: 'erin' })
    expect(text(first)).toContain('Step 1 of 2. It needs two Approvers, one after the other.')
  })

  it('offers Approve and Decline to Erin, and nothing to Bob, who decided the first step', () => {
    // Show field names only changes what the page shows, so it is the one other button, beside the decision's own.
    expect(buttons(html)).toEqual(['Show field names', 'Ask Alice', 'Approve', 'Decline'])
    const bobs = draw(BOB_TWO, { found: null, me: 'bob' })
    expect(buttons(bobs).filter((label) => label !== 'Show field names')).toEqual([])
    expect(text(bobs)).toContain('You approved the step before, so another Approver decides this one.')
  })

  it('keeps the existing words for a request with actions', () => {
    expect(text(draw(BOB))).toContain('This run wants to create 1 Jira ticket in MOCK:')
    expect(text(draw(BOB))).not.toContain('Next steps')
  })

  it('shows the next steps and every item with a proposal too, since approving passes the items on either way', () => {
    const both: ApprovalView = { ...BOB, guards: ERIN.guards, read: ERIN.read }
    const words = text(draw(both))
    expect(words).toContain('This run wants to create 1 Jira ticket in MOCK:')
    expect(words).toContain('“Remove from group” Could change data in Microsoft Entra')
    expect(words).toContain('2 items. Approving passes these on to the next steps.')
    expect(words).toContain('bko@codesparks.example')
  })

  it('wraps a value inside its box, with no space left hanging past its edge at the end of a line (I17, the fit lane)', () => {
    // Vitest blanks a CSS import, so the rule is read from the file. With pre-wrap a space where a line breaks hangs past the
    // box, so a list such as [{"software_id": ...}] spilled its card by 3 px. break-spaces keeps every space, inside the box.
    const css = readFileSync(new URL('./RunDecision.module.css', import.meta.url), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
    for (const selector of ['.read dd', '.part']) {
      const value = new RegExp(`(?:^|[},])\\s*${selector.replace('.', '\\.')}\\s*\\{([^}]*)\\}`).exec(css)?.[1] ?? ''
      expect(/white-space:\s*([^;]+);/.exec(value)?.[1], selector).toBe('break-spaces')
      expect(value, selector).toMatch(/overflow-wrap:\s*anywhere;/)
    }
  })
})

describe('the line over a request that proposes nothing, for each reader (walk 10, minor 1)', () => {
  const sent = (people: readonly [string, string][]) => people.map(([id, display]) => ({ id, display }))
  const step = (index: number, over: Partial<ApprovalStepView>): ApprovalStepView => ({ index, label: 'Team approver', status: 'waiting', post: 'sent', sent_at: AT, sent_to: [], decided_by: null, decided_at: null, reason: null, ...over })
  const bobAndErin = sent([['bob', 'Bob'], ['erin', 'Erin']])
  const firstStep = [step(0, { status: 'open', sent_to: bobAndErin }), step(1, { sent_to: bobAndErin })]
  const secondStep = [step(0, { status: 'approved', decided_by: 'bob', decided_at: AT }), step(1, { status: 'open', sent_to: sent([['erin', 'Erin']]) })]
  const asked = (steps: readonly ApprovalStepView[], you: boolean, whyNot: ApprovalView['why_not']): ApprovalView => ({ ...ERIN, owner: 'carol', started_by: 'alice', requester: 'alice', steps: [...steps], you_can_decide: you, why_not: whyNot })
  const lead = (approval: ApprovalView, me: string) => text(draw(approval, { found: null, me })).split(' Next steps ')[0]

  it('tells Alice, who pressed Run now, and Carol, the owner, whose approval it waits for, never that it waits for theirs', () => {
    expect(lead(asked(firstStep, false, 'own_work'), 'alice')).toBe('Waiting for Bob or Erin to approve.')
    expect(lead(asked(firstStep, false, 'own_work'), 'carol')).toBe('Waiting for Bob or Erin to approve.')
  })

  it('tells Bob, after he approved the first step, that it now waits for Erin', () => {
    expect(lead(asked(secondStep, false, 'decided_earlier_step'), 'bob')).toBe('You approved. Now waiting for Erin.')
  })

  it('tells someone who can decide that it waits for theirs, and anyone else, before it is in Teams, that it waits for an Approver', () => {
    expect(lead(asked(secondStep, true, null), 'erin')).toBe('Waiting for your approval.')
    const unsent = asked([step(0, { status: 'open', post: 'waiting' }), step(1, { post: 'waiting' })], false, 'own_work')
    expect(lead(unsent, 'alice')).toBe('Waiting for an Approver.')
  })
})

describe('ADR 0070: an approval for a run above its step’s number', () => {
  // No fixture carries `counted` yet, so the one the platform's schema describes is built here.
  const counted = { above: 20, records: 37, steps_before: 0, tries_before: 0, line: '37 records. This step asks above 20.' }

  it('says the platform’s own line, after what was found and before what it wants', () => {
    const said = text(draw({ ...BOB, counted }))
    expect(said).toContain(`${FOUND} 37 records. This step asks above 20.`)
    expect(said.indexOf('37 records.')).toBeLessThan(said.indexOf('wants to'))
  })

  it('says nothing more for a step that asks every time', () => {
    expect(text(draw({ ...BOB, counted: null }))).not.toContain('This step asks above')
    expect(text(draw(BOB))).not.toContain('This step asks above')
  })
})
