import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import offBob from '../../../../contracts/fixtures/settings/approval.off.bob.json'
import offCarol from '../../../../contracts/fixtures/settings/approval.off.carol.json'
import onCarol from '../../../../contracts/fixtures/settings/approval.on.carol.json'
import offIn from '../../../../contracts/fixtures/settings/approval.off.in.json'
import onIn from '../../../../contracts/fixtures/settings/approval.on.in.json'
import historyApproval from '../../../../contracts/fixtures/settings/history.approval.json'
import capabilities from '../../../../contracts/fixtures/planner/capabilities.json'
import connections from '../../../../contracts/fixtures/settings/connections.json'
import { ApiProvider } from '../../api/context'
import { ApiError, type ApiClient } from '../../api/client'
import { createDevSession } from '../../api/session'
import { approvalSwitchReady, sendApproval } from '../../api/settingsQueries'
import type { ApprovalSwitchView } from '../../api/types'
import type { Me } from '../../api/types'
import { ApprovalPanel, stepSwitch } from './ApprovalTab'
import { settingsErrorWords, settingsTabsFor, tabFrom } from './settings'
import { SettingsTabs } from './SettingsTabs'

const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver'], on_list: true }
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
  queryClient.setQueryData(['connections', user], connections)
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
  it('is not in the tab list, and its address opens Connections', () => {
    const html = render({ state: 'planned' })
    expect(html).not.toContain('>Approval<')
    expect(html).toMatch(/<button type="button" aria-pressed="true">Connections/)
    expect(html).not.toContain('Approve each deploy to live')
  })

  it('is offered and accepted only once the registry says ready', () => {
    expect(settingsTabsFor(true, false).map((tab) => tab.id)).not.toContain('approval')
    expect(settingsTabsFor(true, true).map((tab) => tab.id).slice(0, 2)).toEqual(['connections', 'approval'])
    expect(tabFrom('approval', true, false)).toBe('connections')
    expect(tabFrom('approval', false, true)).toBe('approval')
    expect(approvalSwitchReady(registry('planned').capabilities)).toBe(false)
    expect(approvalSwitchReady(registry('ready').capabilities)).toBe(true)
    expect(approvalSwitchReady(undefined)).toBe(false)
  })
})

describe('the Approval tab once it is ready', () => {
  it('sits between Connections and People and permissions and opens from its address', () => {
    const html = render()
    expect(html).toMatch(/Connections.*<button type="button" aria-pressed="true">Approval.*People and permissions/s)
    expect(html).toMatch(/<h2[^>]*>\s*Approval\s*<\/h2>/)
  })

  it('gives an Approver the switch, named for what it does, and the words from the sketch', () => {
    const html = render()
    const control = /<button[^>]*role="switch"[^>]*>[\s\S]*?<\/button>/.exec(html)?.[0] ?? ''
    expect(control).toContain('aria-checked="true"')
    expect(control).toContain('aria-label="Approve each deploy to live"')
    expect(text(control)).toBe('On')
    const words = text(html)
    expect(words).toContain('Approve each deploy to live')
    expect(words).toContain('Only Approvers can change this.')
    expect(words).toContain('Runs don’t wait for anyone, unless a workflow has its own approval step. This switch never turns those steps off.')
    expect(html).not.toContain('Turn approval off?')
  })

  it('gives anyone else the state and no control', () => {
    const html = render({ me: CAROL, view: offCarol })
    expect(html).not.toContain('role="switch"')
    expect(text(html)).toContain('Only an Approver can change this.')
    expect(text(html)).toMatch(/Only an Approver can change this\. Off/)
    expect(html).not.toContain('Keep it on')
  })

  it('shows each flip with who, under Changes to this setting', () => {
    const html = render()
    expect(text(html)).toContain('Changes to this setting (3)')
    expect(text(html)).toContain('Bob turned approval off.')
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

  it('asks before turning off, and sends nothing for the press', () => {
    expect(stepSwitch(true, false, 'press')).toEqual({ asking: true, send: null })
    const html = panel(ON_BOB, true)
    expect(html).toContain('role="group"')
    expect(text(html)).toContain('Turn approval off?')
    expect(text(html)).toContain('Workflows then go live as soon as an Operator deploys them')
    const buttons = [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((match) => text(match[1] ?? ''))
    expect(buttons.slice(-2)).toEqual(['Keep it on', 'Yes, turn it off'])
  })

  it('closes on Keep it on and sends nothing', () => {
    expect(stepSwitch(true, true, 'keep')).toEqual({ asking: false, send: null })
    expect(panel(ON_BOB, false)).not.toContain('Turn approval off?')
  })

  it('turns off only after the yes, with the confirm', () => {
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
    const html = panel(ON_BOB, false, 'Only an Approver can change this.')
    expect(text(html)).toContain('Only an Approver can change this.')
    expect(settingsErrorWords(new ApiError(403, { detail: 'Only an Approver can change this.' }), 'dev')).toBe('Only an Approver can change this.')
    expect(settingsErrorWords(new ApiError(409, { detail: 'Confirm first.' }), 'dev')).toBe('Confirm first.')
  })
})
