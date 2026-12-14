import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import offBob from '../../../../contracts/fixtures/settings/approval.off.bob.json'
import offCarol from '../../../../contracts/fixtures/settings/approval.off.carol.json'
import onCarol from '../../../../contracts/fixtures/settings/approval.on.carol.json'
import offIn from '../../../../contracts/fixtures/settings/approval.off.in.json'
import waitingAlice from '../../../../contracts/fixtures/settings/approval.waiting.alice.json'
import waitingBob from '../../../../contracts/fixtures/settings/approval.waiting.bob.json'
import onIn from '../../../../contracts/fixtures/settings/approval.on.in.json'
import historyApproval from '../../../../contracts/fixtures/settings/history.approval.json'
import capabilities from '../../../../contracts/fixtures/planner/capabilities.json'
import systems from '../../../../contracts/fixtures/settings/systems.alice.json'
import { ApiProvider } from '../../api/context'
import { ApiError, type ApiClient } from '../../api/client'
import { createDevSession } from '../../api/session'
import { approvalSwitchReady, sendApproval } from '../../api/settingsQueries'
import type { ApprovalSwitchView } from '../../api/types'
import type { Me } from '../../api/types'
import { ADMIN_ONLY_WORDS, ApprovalPanel, offRequestWords, stepSwitch } from './ApprovalTab'
import { sectionFrom, settingsErrorWords, settingsTabsFor, tabFrom } from './settings'
import { SettingsTabs } from './SettingsTabs'

const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver', 'admin'], on_list: true }
const CAROL: Me = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true }

const registry = (state: 'planned' | 'ready') => ({
  ...capabilities,
  capabilities: capabilities.capabilities.map((capability) => (capability.id === 'approval.switch' ? { ...capability, state } : capability)),
})
const ON_BOB: ApprovalSwitchView = { ...(onCarol as ApprovalSwitchView), you_can_change: true }

function render({ me = BOB, tab = 'approval', state = 'ready', view }: { me?: Me; tab?: string; state?: 'planned' | 'ready'; view?: ApprovalSwitchView } = {}): string {
  const session = createDevSession({ getItem: () => me.id, setItem: () => undefined })
  const user = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', user], me)
  queryClient.setQueryData(['capabilities', user], registry(state))
  queryClient.setQueryData(['systems', user], systems)
  queryClient.setQueryData(['approval-switch', user], view ?? (me.id === 'bob' ? ON_BOB : (onCarol as ApprovalSwitchView)))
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

describe('the Approval tab while the capability is planned', () => {
  it('is not on People until the registry says ready, and its address opens People', () => {
    const html = render({ state: 'planned' })
    expect(html).not.toContain('>Approval<')
    expect(html).toMatch(/<button type="button" aria-pressed="true">People/)
    expect(html).not.toContain('Approve each deploy to live')
  })

  it('is a section of People, and its old address opens People and lands on it', () => {
    expect(settingsTabsFor().map((tab) => tab.id)).toEqual(['connections', 'people', 'advanced'])
    expect(tabFrom('approval', true)).toBe('people')
    expect(sectionFrom('approval')).toBe('approval')
    expect(approvalSwitchReady(registry('planned').capabilities)).toBe(false)
    expect(approvalSwitchReady(registry('ready').capabilities)).toBe(true)
    expect(approvalSwitchReady(undefined)).toBe(false)
  })
})

describe('the Approval tab once it is ready', () => {
  it('sits under the people on the People tab and opens from its address', () => {
    const html = render()
    expect(html).toMatch(/<button type="button" aria-pressed="true">People.*id="settings-people".*id="settings-approval"/s)
    expect(html).toMatch(/<h2[^>]*>\s*Approval\s*<\/h2>/)
  })

  it('gives an Admin the switch, named for what it does, and the words from the sketch', () => {
    const html = render()
    const control = /<button[^>]*role="switch"[^>]*>[\s\S]*?<\/button>/.exec(html)?.[0] ?? ''
    expect(control).toContain('aria-checked="true"')
    expect(control).toContain('aria-label="Approve each deploy to live"')
    expect(text(control)).toBe('On')
    const words = text(html)
    expect(words).toContain('Approve each deploy to live')
    expect(words).toContain(ADMIN_ONLY_WORDS)
    expect(ADMIN_ONLY_WORDS).toBe('Only an Admin can change this. Turning it off needs a second Admin to confirm.')
    expect(words).toContain('Runs don’t wait for anyone, unless a workflow has its own approval step. This switch never turns those steps off.')
    expect(html).not.toContain('Ask to turn approval off?')
  })

  it('gives anyone else the state and no control', () => {
    const html = render({ me: CAROL, view: offCarol })
    expect(html).not.toContain('role="switch"')
    expect(text(html)).toMatch(/Only an Admin can change this\. Turning it off needs a second Admin to confirm\. Off/)
    expect(html).not.toContain('Keep it on')
  })

  it('shows each change with who, under Changes to this setting', () => {
    const html = render()
    expect(text(html)).toContain('Changes to this setting (3)')
    expect(text(html)).toContain('Alice confirmed turning approval off, as Bob asked.')
    expect(text(html)).toContain('Asked by Bob, decided by Alice.')
    expect(text(html)).toContain('Alice turned approval on.')
  })
})

describe('the switch and its question', () => {
  const noop = () => undefined
  const panel = (view: ApprovalSwitchView, asking: boolean, problem?: string) =>
    renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <ApiProvider session={createDevSession({ getItem: () => 'bob', setItem: () => undefined })} platformFetch={fetch} origin="http://portal.test">
          <ApprovalPanel view={view} asking={asking} busy={false} problem={problem} onEvent={noop} />
        </ApiProvider>
      </QueryClientProvider>,
    )

  it('asks before asking to turn off, and sends nothing for the press', () => {
    expect(stepSwitch(true, false, 'press')).toEqual({ asking: true, send: null })
    const html = panel(ON_BOB, true)
    expect(html).toContain('role="group"')
    expect(text(html)).toContain('Ask to turn approval off?')
    expect(text(html)).toContain('A second Admin must confirm it within 24 hours. Then workflows go live as soon as an Operator deploys them')
    const buttons = [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((match) => text(match[1] ?? ''))
    expect(buttons.slice(-2)).toEqual(['Keep it on', 'Yes, ask'])
  })

  it('closes on Keep it on and sends nothing', () => {
    expect(stepSwitch(true, true, 'keep')).toEqual({ asking: false, send: null })
    expect(panel(ON_BOB, false)).not.toContain('Ask to turn approval off?')
  })

  it('asks to turn off only after the yes, with the confirm', () => {
    expect(stepSwitch(true, true, 'yes')).toEqual({ asking: true, send: { on: false, confirmed: true } })
    expect(stepSwitch(true, false, 'yes').send).toBeNull()
  })

  it('turns on at once, with no question and no confirm', () => {
    expect(stepSwitch(false, false, 'press')).toEqual({ asking: false, send: { on: true, confirmed: false } })
    expect(panel(offBob as ApprovalSwitchView, false)).toContain('aria-checked="false"')
  })

  it('sends the bodies the platform expects to its route', async () => {
    const sent: unknown[] = []
    const client = { PUT: (path: string, init: unknown) => (sent.push([path, init]), Promise.resolve({ data: offBob, response: { ok: true, status: 200 } })) } as unknown as ApiClient
    await sendApproval(client, { on: false, confirmed: true })
    await sendApproval(client, { on: true, confirmed: false })
    expect(sent).toEqual([
      ['/api/v1/settings/approval', { body: offIn }],
      ['/api/v1/settings/approval', { body: { on: true, confirmed: false } }],
    ])
    expect(onIn.on).toBe(true)
  })

  it('shows the platform’s refusal in its own words', () => {
    const html = panel(ON_BOB, false, 'Only an Admin can change Settings.')
    expect(text(html)).toContain('Only an Admin can change Settings.')
    expect(settingsErrorWords(new ApiError(403, { detail: 'Only an Admin can change Settings.' }), 'dev')).toBe('Only an Admin can change Settings.')
    expect(settingsErrorWords(new ApiError(409, { detail: 'Confirm first.' }), 'dev')).toBe('Confirm first.')
  })
})

describe('a request to turn approval off (ADR 0069, section 4)', () => {
  const noop = () => undefined
  const panel = (view: ApprovalSwitchView, myId: string) =>
    renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <ApiProvider session={createDevSession({ getItem: () => myId, setItem: () => undefined })} platformFetch={fetch} origin="http://portal.test">
          <ApprovalPanel view={view} myId={myId} asking={false} busy={false} problem={undefined} onEvent={noop} />
        </ApiProvider>
      </QueryClientProvider>,
    )
  const buttonsOf = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((match) => text(match[1] ?? ''))

  it('keeps approval on and lets a second Admin confirm it or say not now', () => {
    const html = panel(waitingAlice, 'alice')
    expect(html).not.toContain('role="switch"')
    expect(text(html)).toContain('Off: waiting for a second Admin')
    expect(text(html)).toContain('Bob asked to turn approval off. It stays on until a second Admin confirms.')
    expect(buttonsOf(html)).toEqual(['Not now', 'Confirm, turn approval off'])
  })

  it('never lets the Admin who asked confirm it, and offers them Keep approval on', () => {
    const html = panel(waitingBob as ApprovalSwitchView, 'bob')
    expect(text(html)).toContain('You asked to turn approval off.')
    expect(buttonsOf(html)).toEqual(['Keep approval on'])
    expect(stepSwitch(true, false, 'keep_on')).toEqual({ asking: false, send: { on: true, confirmed: false } })
  })

  it('says when the request ends', () => {
    const waiting = (waitingAlice as ApprovalSwitchView).waiting
    expect(waiting && offRequestWords(waiting, 'alice')).toMatch(/The request ends \w{3} \d{1,2} \w{3}, \d{2}:\d{2}\.$/)
  })

  it('shows the state alone to someone who is no Admin', () => {
    const html = panel({ ...(waitingAlice as ApprovalSwitchView), you_can_change: false, waiting: { ...(waitingAlice as ApprovalSwitchView).waiting!, you_can_decide: false, why_not: 'not_an_admin' } }, 'carol')
    expect(buttonsOf(html)).toEqual([])
    expect(text(html)).toContain('Bob asked to turn approval off.')
  })
})
