import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import offBob from '../../../../contracts/fixtures/settings/approval.off.bob.json'
import alwaysCarol from '../../../../contracts/fixtures/settings/approval.always.carol.json'
import alwaysIn from '../../../../contracts/fixtures/settings/approval.always.in.json'
import byRiskAlice from '../../../../contracts/fixtures/settings/approval.by-risk.alice.json'
import byRiskIn from '../../../../contracts/fixtures/settings/approval.by-risk.in.json'
import offCarol from '../../../../contracts/fixtures/settings/approval.off.carol.json'
import offIn from '../../../../contracts/fixtures/settings/approval.off.in.json'
import waitingAlice from '../../../../contracts/fixtures/settings/approval.waiting.alice.json'
import waitingBob from '../../../../contracts/fixtures/settings/approval.waiting.bob.json'
import waitingByRisk from '../../../../contracts/fixtures/settings/approval.waiting-by-risk.alice.json'
import historyApproval from '../../../../contracts/fixtures/settings/history.approval.json'
import capabilities from '../../../../contracts/fixtures/planner/capabilities.json'
import systems from '../../../../contracts/fixtures/settings/systems.alice.json'
import { ApiProvider } from '../../api/context'
import { ApiError, type ApiClient } from '../../api/client'
import { createDevSession } from '../../api/session'
import { approvalControlReady, sendApproval } from '../../api/settingsQueries'
import type { ApprovalChoice, ApprovalControlView } from '../../api/types'
import type { Me } from '../../api/types'
import { APPROVAL_RULES, APPROVAL_RULES_TITLE, ApprovalPanel, askedWords, CHOICES, CONTROL_NAME, stepControl } from './ApprovalTab'
import { sectionFrom, settingsErrorWords, settingsTabsFor, tabFrom } from './settings'
import { SettingsTabs } from './SettingsTabs'

const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver', 'admin'], on_list: true }
const CAROL: Me = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true }

const registry = (state: 'planned' | 'ready') => ({
  ...capabilities,
  capabilities: capabilities.capabilities.map((capability) => (capability.id === 'approval.switch' ? { ...capability, state } : capability)),
})
const ALWAYS_BOB: ApprovalControlView = { ...(alwaysCarol as ApprovalControlView), you_can_change: true }

function render({ me = BOB, tab = 'approval', state = 'ready', view }: { me?: Me; tab?: string; state?: 'planned' | 'ready'; view?: ApprovalControlView } = {}): string {
  const session = createDevSession({ getItem: () => me.id, setItem: () => undefined })
  const user = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', user], me)
  queryClient.setQueryData(['capabilities', user], registry(state))
  queryClient.setQueryData(['systems', user], systems)
  queryClient.setQueryData(['approval-control', user], view ?? (me.id === 'bob' ? ALWAYS_BOB : (alwaysCarol as ApprovalControlView)))
  queryClient.setQueryData(['settings-history', user], historyApproval.changes)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={[`/settings?tab=${tab}`]}>
          <SettingsTabs now={new Date('2026-12-03T03:00:00Z')} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').replace(/ ([,.])/g, '$1').trim()

/** Each choice as the page draws it, and whether it is picked. */
const radios = (html: string) => [...html.matchAll(/<input type="radio"[^>]*>/g)].map((m) => [/value="([^"]*)"/.exec(m[0])?.[1], m[0].includes('checked')])
const buttonsOf = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))

const panel = (view: ApprovalControlView, { myId = 'bob', picked = null, problem }: { myId?: string; picked?: ApprovalChoice | null; problem?: string } = {}) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={createDevSession({ getItem: () => myId, setItem: () => undefined })} platformFetch={fetch} origin="http://portal.test">
        <ApprovalPanel view={view} myId={myId} now={new Date('2026-12-03T03:00:00Z')} picked={picked} busy={false} problem={problem} onEvent={() => undefined} onDecide={() => undefined} />
      </ApiProvider>
    </QueryClientProvider>,
  )

describe('ADR 0070: no rule says a workflow’s own step asks on each run', () => {
  it('says it asks whatever the choice, as the sketch does, since a step may ask only above a number of records', () => {
    expect(APPROVAL_RULES).toContain('A workflow’s own approval step still asks, whatever the choice.')
    expect(APPROVAL_RULES.join(' ')).not.toMatch(/each run|every run/)
  })
})

describe('the Approval tab while the capability is planned', () => {
  it('has no tab, so its address opens People and no control is drawn', () => {
    const html = render({ state: 'planned' })
    expect(html).not.toMatch(/>Approval</)
    expect(html).toMatch(/aria-pressed="true">People/)
    expect(html).not.toContain(CONTROL_NAME)
  })

  it('is its own tab, with its address, and its old section anchor', () => {
    expect(settingsTabsFor(true).map((tab) => tab.id)).toEqual(['connections', 'people', 'approval', 'advanced'])
    expect(settingsTabsFor(false).map((tab) => tab.id)).toEqual(['connections', 'people', 'advanced'])
    expect(tabFrom('approval', true)).toBe('approval')
    expect(tabFrom('approval', false)).toBe('people')
    // Not known yet, or the registry's read failed: the address keeps the Approval tab and never shows People (review F02).
    expect(tabFrom('approval', null)).toBe('approval')
    expect(settingsTabsFor(null).map((tab) => tab.id)).toContain('approval')
    expect(sectionFrom('approval')).toBe('approval')
    expect(approvalControlReady(registry('planned').capabilities)).toBe(false)
    expect(approvalControlReady(registry('ready').capabilities)).toBe(true)
    expect(approvalControlReady(undefined)).toBe(false)
  })
})

describe('the Approval tab once it is ready', () => {
  it('opens on its own tab from its address, and People no longer holds it', () => {
    const html = render()
    expect(html).toMatch(/<button type="button" data-tab="[a-z]+" aria-pressed="true">Approval.*id="settings-approval"/s)
    expect(html).not.toContain('id="settings-people"')
    expect(html).toMatch(/<h2[^>]*>\s*Approval\s*<\/h2>/)
    const people = render({ tab: 'people' })
    expect(people).toContain('id="settings-people"')
    expect(people).not.toContain('id="settings-approval"')
    expect(people).not.toContain(CONTROL_NAME)
  })

  it('gives an Admin the three choices under one name, with the one in use picked and marked', () => {
    const html = render()
    expect(radios(html)).toEqual([
      ['always_ask', true],
      ['ask_by_risk', false],
      ['off', false],
    ])
    expect(html).toMatch(new RegExp(`<legend[^>]*>${CONTROL_NAME}</legend>`))
    const words = text(html)
    for (const choice of CHOICES) expect(words).toContain(choice.id === 'always_ask' ? `${choice.name} In use ${choice.does}` : `${choice.name} ${choice.does}`)
    expect(words.match(/In use/g)).toHaveLength(1)
    expect(words).toContain('In use An Approver checks every workflow before it goes live.')
    expect(html).not.toContain('Ask a second Admin')
  })

  it('gives anyone else the choice in use and no control', () => {
    const html = render({ me: CAROL, view: offCarol as ApprovalControlView })
    expect(radios(html)).toEqual([])
    expect(text(html)).toContain('Off In use Workflows go live as soon as an Operator deploys them, and nobody else looks first.')
    expect(text(html)).not.toContain('Always ask An Approver')
  })

  it('shows the Approval tab to a non-Admin, read only, with no control and no button but the tabs', () => {
    for (const me of [CAROL, { id: 'erin', display: 'Erin', roles: ['approver'], on_list: true } satisfies Me]) {
      const html = render({ me, view: offCarol as ApprovalControlView })
      expect(html).toMatch(/<button type="button" data-tab="[a-z]+" aria-pressed="true">Approval/)
      expect(radios(html)).toEqual([])
      expect(html).not.toMatch(/<form|disabled=""|aria-disabled="true"/)
      expect(buttonsOf(html).filter((name) => !['Connections', 'People', 'Approval', 'Advanced'].includes(name))).toEqual([])
    }
  })

  it('keeps the rules folded under one line, for an Admin and for anyone else', () => {
    for (const html of [render(), render({ me: CAROL, view: offCarol as ApprovalControlView })]) {
      const fold = html.match(new RegExp(`<details[^>]*><summary>${APPROVAL_RULES_TITLE}</summary>.*?</details>`))?.[0] ?? ''
      expect(fold).not.toMatch(/<details[^>]* open/)
      for (const rule of APPROVAL_RULES) {
        expect(text(fold)).toContain(rule)
        expect(text(html).split(rule)).toHaveLength(2)
      }
    }
  })

  it('lists who downloaded the file apart from the changes, so neither hides the other', () => {
    const html = render()
    const [changes = '', downloads = ''] = ['Changes to these settings', 'Downloads of who approved what'].map(
      (title) => text(html.match(new RegExp(`<details[^>]*><summary>${title} .*?</details>`))?.[0] ?? ''),
    )
    expect(changes).toContain('Changes to these settings (3)')
    expect(downloads).toContain('Downloads of who approved what (1)')
    expect(downloads).toContain('Alice downloaded who approved what, 3 Sep 2026 to 3 Dec 2026.')
    expect(changes).not.toContain('downloaded')
  })

  it('shows each change with who', () => {
    const html = render()
    expect(text(html)).toContain('Alice confirmed turning approval off, as Bob asked.')
    expect(text(html)).toContain('Asked by Bob, decided by Alice.')
    expect(text(html)).toContain('Alice moved to Always ask.')
  })
})

describe('picking a choice', () => {
  it('asks first and sends nothing for the pick, so the arrow keys can move past one', () => {
    expect(stepControl('always_ask', null, { kind: 'pick', choice: 'off' })).toEqual({ picked: 'off', send: null })
    expect(stepControl('always_ask', 'ask_by_risk', { kind: 'pick', choice: 'off' })).toEqual({ picked: 'off', send: null })
    const html = panel(ALWAYS_BOB, { picked: 'off' })
    expect(radios(html).find(([, checked]) => checked)).toEqual(['off', true])
    expect(text(html)).toContain('Ask to turn approval off? A second Admin must confirm it within 24 hours. The log keeps both names, and everyone sees a banner while it is off.')
    expect(buttonsOf(html).slice(0, 2)).toEqual(['Cancel', 'Ask a second Admin'])
  })

  it('closes on Cancel, or on the choice in use, and sends nothing', () => {
    expect(stepControl('always_ask', 'off', { kind: 'cancel' })).toEqual({ picked: null, send: null })
    expect(stepControl('always_ask', 'off', { kind: 'pick', choice: 'always_ask' })).toEqual({ picked: null, send: null })
    expect(panel(ALWAYS_BOB)).not.toContain('Ask a second Admin')
  })

  it('asks for Ask by risk or Off only after the yes, with the confirm', () => {
    expect(stepControl('always_ask', 'ask_by_risk', { kind: 'yes' }).send).toEqual(byRiskIn)
    expect(stepControl('always_ask', 'off', { kind: 'yes' }).send).toEqual(offIn)
    expect(stepControl('always_ask', null, { kind: 'yes' }).send).toBeNull()
    expect(stepControl('off', 'off', { kind: 'yes' }).send).toBeNull()
  })

  it('says Always ask happens at once, and asks for no second Admin', () => {
    const html = panel(byRiskAlice as ApprovalControlView, { myId: 'alice', picked: 'always_ask' })
    expect(text(html)).toContain('Use Always ask? Every workflow then waits for an Approver before it goes live. This happens at once.')
    expect(buttonsOf(html).slice(0, 2)).toEqual(['Cancel', 'Use Always ask'])
    expect(stepControl('ask_by_risk', 'always_ask', { kind: 'yes' }).send).toEqual(alwaysIn)
  })

  it('sends the bodies the platform expects to its route', async () => {
    const sent: unknown[] = []
    const client = { PUT: (path: string, init: unknown) => (sent.push([path, init]), Promise.resolve({ data: offBob, response: { ok: true, status: 200 } })) } as unknown as ApiClient
    await sendApproval(client, { choice: 'off', confirmed: true })
    await sendApproval(client, { choice: 'always_ask', confirmed: false })
    expect(sent).toEqual([
      ['/api/v1/settings/approval', { body: offIn }],
      ['/api/v1/settings/approval', { body: alwaysIn }],
    ])
  })

  it('shows the platform’s refusal in its own words', () => {
    expect(text(panel(ALWAYS_BOB, { problem: 'Only an Admin can change Settings.' }))).toContain('Only an Admin can change Settings.')
    expect(settingsErrorWords(new ApiError(403, { detail: 'Only an Admin can change Settings.' }), 'dev')).toBe('Only an Admin can change Settings.')
    expect(settingsErrorWords(new ApiError(409, { detail: 'Confirm first.' }), 'dev')).toBe('Confirm first.')
  })
})

describe('a request for Ask by risk or Off (ADR 0070, section 1)', () => {
  it('keeps the choice in use, and lets a second Admin confirm it or say not now', () => {
    const html = panel(waitingAlice as ApprovalControlView, { myId: 'alice' })
    expect(radios(html), 'one request at a time, so nothing else is picked meanwhile').toEqual([])
    expect(text(html)).toContain('Off waits for a second Admin. Bob asked for it. Approval stays at Always ask until a second Admin confirms.')
    expect(buttonsOf(html).slice(0, 2)).toEqual(['Not now', 'Confirm, turn approval off'])
    const byRisk = panel(waitingByRisk as ApprovalControlView, { myId: 'alice' })
    expect(text(byRisk)).toContain('Ask by risk waits for a second Admin.')
    expect(buttonsOf(byRisk).slice(0, 2)).toEqual(['Not now', 'Confirm, use Ask by risk'])
  })

  it('never lets the Admin who asked confirm it, and offers them Keep Always ask', () => {
    const waiting = waitingBob as ApprovalControlView
    const html = panel(waiting)
    expect(text(html)).toContain('You asked for it.')
    expect(buttonsOf(html)[0]).toBe('Keep Always ask')
    expect(buttonsOf(html)).not.toContain('Confirm, turn approval off')
    expect(stepControl('always_ask', null, { kind: 'always_ask' })).toEqual({ picked: null, send: alwaysIn })
    expect(buttonsOf(panel({ ...waiting, choice: 'off' }))[0]).toBe('Use Always ask now')
  })

  it('says when the request ends', () => {
    const waiting = (waitingAlice as ApprovalControlView).waiting
    expect(waiting && askedWords(waiting, 'always_ask', 'alice')).toMatch(/The request ends \w{3},? \d{1,2} \w{3}, \d{2}:\d{2}\.$/)
  })

  it('shows the words alone to someone who is no Admin', () => {
    const view = waitingAlice as ApprovalControlView
    const html = panel({ ...view, you_can_change: false, waiting: { ...view.waiting!, you_can_decide: false, why_not: 'not_an_admin' } }, { myId: 'carol' })
    expect(text(html)).toContain('Off waits for a second Admin.')
    expect(buttonsOf(html).filter((name) => !name.startsWith('Changes'))).toEqual([])
  })
})
