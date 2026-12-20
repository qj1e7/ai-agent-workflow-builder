import alice from '@contracts/fixtures/approvals/apr_01JB8.alice.json'
import { readFileSync } from 'node:fs'
import erin from '@contracts/fixtures/approvals/access_review.erin.json'
import bobTwo from '@contracts/fixtures/approvals/access_review.bob.json'
import bob from '@contracts/fixtures/approvals/apr_01JB8.bob.json'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { ApprovalView, DecisionCard, ReadFieldView, ReadRowView } from '../../api/types'
import { lineText } from '../decision/card'
import { declineReasons, partyOf, stepsAfter } from './decision'
import { WhatItRead } from './ApprovalAsk'
import { RunDecision, type RunDecisionProps } from './RunDecision'
import { NO_QUESTIONS } from './questions'

const BOB = bob as ApprovalView
const ALICE = alice as ApprovalView
const ERIN = erin as ApprovalView
const BOB_TWO = bobTwo as ApprovalView
const AT = '2026-11-03T01:04:00Z'
const NOW = new Date('2026-11-03T10:00:00+08:00')

const story = (name: string) => JSON.parse(readFileSync(new URL(`../../../../contracts/fixtures/decision-cards/run.${name}.json`, import.meta.url), 'utf8')) as DecisionCard
const FOUND = 'LangGraph 1.2.16 is out (2 Nov).'
const BODY = 'LangGraph has 2 new releases on GitHub (langchain-ai/langgraph) newer than our version 1.2.14:\n- 1.2.16\n- 1.2.15\n\nProposed by the AI workflow builder.'

const nameOf = (id: string) => ({ alice: 'Alice', bob: 'Bob', carol: 'Carol' })[id] ?? id
const idle: RunDecisionProps['decision'] = { pending: null, recorded: null, steps: null, error: null, decide: () => undefined }
const decidedAs = (approval: ApprovalView, status: 'approved' | 'declined' | 'expired', reason: string | null = null): ApprovalView => ({
  ...approval,
  card: story(status),
  you_can_decide: false,
  why_not: 'not_open',
  steps: approval.steps.map((step) => ({ ...step, status, decided_by: 'bob', decided_at: AT, reason })),
})

/** The words as they read. A card's line is drawn in pieces, with nothing between them. */
const text = (html: string) => html.replace(/<(span|bdi)>([^<]*)<\/\1>/g, '$2').replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replaceAll('&amp;', '&').replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((match) => text(match[1] ?? ''))

function draw(approval: ApprovalView, over: Partial<RunDecisionProps> & { me?: string } = {}): string {
  const { me = 'bob', ...rest } = over
  return renderToStaticMarkup(
    <MemoryRouter>
      <RunDecision
        approval={approval}
        found={FOUND}
        decision={idle}
        reasons={declineReasons('software_watchlist')}
        requester="Alice"
        questions={NO_QUESTIONS}
        me={me}
        party={partyOf(approval, me)}
        nameOf={nameOf}
        now={NOW}
        {...rest}
      />
    </MemoryRouter>,
  )
}

describe('the run page’s decision, for an Approver while it waits', () => {
  const html = draw(BOB)

  it('leads with the writes under What will be written, then the decision card with its rows and buttons, then what was found', () => {
    const words = text(html)
    expect(words.indexOf('What will be written')).toBe(0)
    expect(words.indexOf('LangGraph has 2 new releases on GitHub')).toBeGreaterThan(0)
    expect(words.indexOf(lineText(BOB.card.title))).toBeGreaterThan(words.indexOf('LangGraph has 2 new releases on GitHub'))
    expect(words.indexOf('Until Thursday 5 Nov at 10:14. If nobody answers by then, nothing is written.')).toBeGreaterThan(words.indexOf(lineText(BOB.card.title)))
    expect(words.indexOf('Approve Decline')).toBeLessThan(words.indexOf(FOUND))
  })

  it('says only what the card lacks beside the buttons: when Teams got its notice', () => {
    expect(text(html)).toContain('Notice in Teams 10:14.')
    expect(text(draw({ ...BOB, steps: BOB.steps.map((step) => ({ ...step, post: 'failed' as const, sent_at: null })) }))).toContain('Teams could not be reached, so no notice went there.')
  })

  it('offers Ask Alice, Approve and Decline in the same block, with one main button', () => {
    expect(buttons(html)).toEqual(['Ask Alice', 'Approve', 'Decline'])
    expect(html.match(/class="[^"]*primary/g)).toHaveLength(1)
  })

  const read = (count: number) => Array.from({ length: count }, (_, at) => ({ fields: [{ label: 'Repo', name: 'repo', value: `acme/${at}`, kind: 'text' as const, as_written: false, parts: [] }] }))
  const withRows = (over: Partial<ApprovalView>, ...rows: DecisionCard['rows']): ApprovalView => ({ ...BOB, ...over, card: { ...BOB.card, rows } })
  const itemRow = (...lines: string[]): DecisionCard['rows'][number] => ({ about: 'read', label: 'What the run read', lines: [[{ text: 'Items. ', ours: true }], ...lines.map((said) => [{ text: said, ours: false }])] })

  it('says nothing about more to read while the card shows all of it', () => {
    expect(text(html)).not.toMatch(/cut short|The card shows/)
    expect(text(draw(withRows({ read: read(2) }, itemRow('Repo: acme/0', 'Repo: acme/1'))))).not.toMatch(/cut short|The card shows/)
  })

  it.each<[string, ApprovalView, string, string]>([
    ['items past the ones on the card', withRows({ read: read(5) }, itemRow('Repo: acme/0', 'Repo: acme/1', 'Repo: acme/2')), 'The card shows only part of what the run read. Read each item in full below', 'ask-what-read'],
    ['an item’s value cut short', withRows({ read: read(1) }, itemRow('Repo: acme…')), 'The card shows only part of what the run read. Read each item in full below', 'ask-what-read'],
    ['an item’s fields past the eighth', withRows({ read: read(1) }, itemRow('Repo: acme/0 · and 2 more')), 'The card shows only part of what the run read. Read each item in full below', 'ask-what-read'],
    ['a ticket’s title cut short', withRows({}, { about: 'happens', label: 'Changes', lines: [[{ text: 'Create Jira ticket in MOCK: Upgrade…', ours: false }]] }), 'A change is cut short. Read each change in full below', 'each-change'],
    ['a long name', withRows({}, { about: 'asked_by', label: 'Asked by', lines: [[{ text: 'Ann…', ours: false, full: 'Ann Lee' }]] }), 'Part of this is cut short. Read it whole below', 'in-full'],
  ])('says above the buttons, with a link, that there is more below: %s', (_what, approval, said, target) => {
    const drawn = draw(approval)
    expect(text(drawn)).toContain(said)
    expect(text(drawn).indexOf(said)).toBeLessThan(text(drawn).indexOf('Approve Decline'))
    expect(drawn).toContain(`href="#${target}"`)
    expect(drawn).toContain(`id="${target}"`)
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

  it('says nothing the card says a second time', () => {
    const words = text(html)
    for (const gone of ['This run wants to', 'An Approver decides in the Portal', 'Ends Thursday', 'Why you', 'Why not you']) expect(words).not.toContain(gone)
    expect(words.split('Waiting for approval')).toHaveLength(2)
    expect(words.split('AI summary')).toHaveLength(2)
  })

  it('shows the whole of a text the card cut, though nothing else on the page holds it', () => {
    const whole = `${'A name that goes on. '.repeat(20)}It ends here.`
    const cut: ApprovalView = { ...BOB, card: { ...BOB.card, title: [{ text: `${whole.slice(0, 299)}…`, ours: false, full: whole }] } }
    expect(text(draw(cut))).toContain(`In full Title ${whole}`)
  })

  it('never says yes as a noun', () => {
    expect(text(html)).not.toMatch(/\byes\b/i)
  })
})

describe('the same decision for the person who started the run', () => {
  const html = draw(ALICE, { me: 'alice' })

  it('says they cannot approve their own run, and offers no way to', () => {
    expect(text(html)).toContain('You can’t approve your own run. Notice in Teams 10:14.')
    expect(buttons(html)).toEqual([])
  })

  it('reads the same card as the Approver', () => {
    for (const row of ALICE.card.rows) for (const line of row.lines) expect(text(html)).toContain(lineText(line))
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
    card: story('one-of-two'),
    steps: [
      { index: 0, label: 'First approver', status: 'approved', decided_by: 'bob', decided_at: '2026-11-03T01:01:00Z', reason: null, post: 'sent' },
      { index: 1, label: 'Second approver', status: 'open', decided_by: null, decided_at: null, reason: null, post: 'sent', sent_at: '2026-11-03T01:02:00Z' },
    ],
  }

  it('tells the second Approver who approved first, and still offers them the decision', () => {
    const html = draw(TWO, { me: 'erin' })
    expect(text(html)).toContain('Bob approved it first, at 10:12. It needs a second Approver.')
    expect(text(html)).not.toMatch(/Step 2 of 2/)
    expect(buttons(html)).toEqual(['Ask Alice', 'Approve', 'Decline'])
  })

  it('offers the first Approver nothing more once their approval is recorded here', () => {
    const open: ApprovalView = { ...TWO, steps: [{ ...TWO.steps[0]!, status: 'open', decided_by: null }, { ...TWO.steps[1]!, status: 'waiting' }] }
    const steps = stepsAfter(open.steps, { step: 0, by: 'bob', verdict: 'approve', at: AT, reason: null })
    const html = draw(open, { decision: { ...idle, recorded: 'approve', steps } })
    expect(buttons(html)).toEqual([])
  })
})

describe('once the request is over', () => {
  it.each(['approved', 'declined', 'expired'] as const)('%s: the card says where it stands, the ticket stays, and nothing can be pressed', (status) => {
    const html = draw(decidedAs(BOB, status))
    expect(text(html)).toContain(lineText(story(status).stands))
    expect(text(html)).toContain('Upgrade LangGraph from 1.2.14 to 1.2.16')
    expect(text(html)).not.toMatch(/Notice in Teams|Only an Approver|can’t approve your own/)
    expect(buttons(html)).toEqual([])
  })

  it('offers nothing on a request the gate refuses, even when an old read still says Bob may decide', () => {
    expect(buttons(draw({ ...BOB, card: { ...BOB.card, state: 'invalid', tag: 'Can’t be approved' } }))).toEqual([])
  })

  it('keeps the questions', () => {
    const asked = { ...decidedAs(BOB, 'approved'), questions: [{ question_id: 'q1', text: 'Is this urgent?', asked_by: 'bob', asked_at: AT, answer: null }] } as unknown as ApprovalView
    expect(text(draw(asked))).toContain('Is this urgent?')
  })

  it('leaves out the found line when the run has none', () => {
    expect(text(draw(BOB, { found: null }))).not.toContain(FOUND)
  })

  it('says a request whose answers can’t count can’t be decided, never that an Approver decides it or approved it', () => {
    const said = 'It can’t be approved. The same person answered twice. Ask an Admin to contact whoever runs the platform.'
    const card: DecisionCard = { ...BOB.card, state: 'invalid', tag: 'Can’t be approved', stands: [{ text: said, ours: true }] }
    for (const status of ['open', 'approved'] as const) {
      const html = draw({ ...BOB, card, you_can_decide: false, why_not: 'invalid_decisions', steps: BOB.steps.map((step) => ({ ...step, status, decided_by: status === 'approved' ? 'bob' : null })) })
      expect(text(html)).toContain(said)
      expect(text(html)).not.toMatch(/An Approver decides|Approved by|already decided/)
      expect(buttons(html)).toEqual([])
    }
  })
})

describe('the run page’s decision, for a request that proposes nothing', () => {
  const html = draw(ERIN, { found: null, me: 'erin' })
  const words = text(html)

  it('leads with the card and never says 0 changes', () => {
    expect(words.indexOf('Quarterly access review: approve its next steps')).toBe(0)
    expect(words).not.toMatch(/0 changes|wants to write/)
  })

  it('lists each next step with the block in quotes, its words and its system, and tags only those that change something', () => {
    expect(words).toContain('Next steps')
    expect(words).toContain('“Remove from group” Could change data in Microsoft Entra')
    expect(words).toContain('“Tell the team” Tells the team (Teams)')
    expect(html.match(/Changes something/g)).toHaveLength(1)
  })

  it('shows every item with every field in full, none hidden, and leaves the count to the card', () => {
    expect(words.match(/2 items/g)).toHaveLength(1)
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
    expect([...drawn.matchAll(/<a\b[^>]*>/g)].map(([tag]) => tag), 'only our own link to what the run read').toEqual(['<a href="#ask-what-read">'])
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

  it('offers Approve and Decline to Erin, and nothing to Bob, who decided the first step', () => {
    // Show field names only changes what the page shows, so it is the one other button, beside the decision's own.
    expect(buttons(html)).toEqual(['Ask Alice', 'Approve', 'Decline', 'Show field names'])
    const bobs = draw(BOB_TWO, { found: null, me: 'bob' })
    expect(buttons(bobs).filter((label) => label !== 'Show field names')).toEqual([])
    expect(text(bobs)).toContain('You approved the step before, so another Approver decides this one.')
  })

  it('shows the next steps and every item with a proposal too, since approving passes the items on either way', () => {
    const both: ApprovalView = { ...BOB, guards: ERIN.guards, read: ERIN.read }
    const words = text(draw(both))
    expect(words).toContain('“Remove from group” Could change data in Microsoft Entra')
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
