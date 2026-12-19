import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import alice from '../../../../contracts/fixtures/settings/team-defaults.alice.json'
import carol from '../../../../contracts/fixtures/settings/team-defaults.carol.json'
import systems from '../../../../contracts/fixtures/settings/systems.alice.json'
import { ApiProvider } from '../../api/context'
import type { ApiClient } from '../../api/client'
import { createDevSession } from '../../api/session'
import { sendTeamDefault } from '../../api/settingsQueries'
import type { Me, TeamDefaultKey, TeamDefaultsOut } from '../../api/types'
import { settingsTabsFor, tabFrom } from './settings'
import { SettingsTabs } from './SettingsTabs'
import { TeamDefaultsPanel } from './TeamDefaultsTab'

const ALICE = alice as TeamDefaultsOut
const CAROL = carol as TeamDefaultsOut
const ALICE_ME: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver', 'admin'], on_list: true }
const CAROL_ME: Me = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true }

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))

function panel(view: TeamDefaultsOut, open: TeamDefaultKey | null = null, problem?: string, typed = '25'): string {
  return renderToStaticMarkup(<TeamDefaultsPanel view={view} open={open} busy={false} problem={problem} typed={typed} onType={() => undefined} onOpen={() => undefined} onSet={() => undefined} />)
}

function tab(me: Me, view: TeamDefaultsOut): string {
  const session = createDevSession({ getItem: () => me.id, setItem: () => undefined })
  const user = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', user], me)
  queryClient.setQueryData(['systems', user], systems)
  queryClient.setQueryData(['team-defaults', user], view)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={['/settings?tab=defaults']}>
          <SettingsTabs now={new Date('2026-12-04T03:00:00Z')} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

describe('the Team defaults tab', () => {
  it('is a section of Advanced, and its old link opens Advanced', () => {
    expect(settingsTabsFor(true).map((entry) => entry.id)).toContain('advanced')
    expect(tabFrom('defaults', true)).toBe('advanced')
  })

  it('shows each default with its sub-line and its value, or Ask each time', () => {
    const html = panel(ALICE)
    expect(text(html)).toContain('The Planner fills these in when it drafts a workflow.')
    expect(text(html)).toContain('It never guesses a time to run.')
    expect(text(html)).toContain('Jira project Operations OPS')
    expect(text(html)).toContain('Who approves The Planner asks each time. Ask each time')
    expect(text(html)).toContain('Time zone The platform’s settings set it, and every workflow runs on it. Asia/Singapore')
  })

  it('gives an Operator Change only on a row the platform lets change', () => {
    const html = panel(ALICE)
    expect(buttons(html)).toEqual(['Change', 'Change', 'Change'])
    expect(html).toContain('aria-label="Change Jira project"')
    expect(html).toContain('aria-label="Change Who approves"')
    expect(html).toContain('aria-label="Change Records before an Approver is asked"')
    expect(html).not.toContain('aria-label="Change Teams channel"')
    expect(html).not.toContain('aria-label="Change Time zone"')
    expect(html.match(/aria-expanded="false"/g)).toHaveLength(3)
  })

  it('opens the choices with the current one pressed, and Ask each time to clear it', () => {
    const html = panel(ALICE, 'jira_project')
    expect(html).toContain('aria-expanded="true"')
    expect(buttons(html)).toEqual(expect.arrayContaining(['MOCK, Practice board', 'SUP, Support', 'OPS, Operations', 'Ask each time']))
    expect(html).toMatch(/aria-pressed="true"[^>]*>OPS, Operations/)
    expect(html).toMatch(/aria-pressed="false"[^>]*>MOCK, Practice board/)
    expect(html).toMatch(/aria-pressed="false"[^>]*>Ask each time/)
    const cleared = panel(ALICE, 'approvers')
    expect(cleared).toMatch(/aria-pressed="true"[^>]*>Ask each time/)
  })

  it('offers Any Approver on the team and 2 Approvers, one after the other for who approves', () => {
    const html = panel(ALICE, 'approvers')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Any Approver on the team', '2 Approvers, one after the other', 'Ask each time']))
  })

  it('shows 2 Approvers, one after the other as the value once the team set it, pressed among the choices', () => {
    const two = { ...ALICE, rows: ALICE.rows.map((row) => (row.key === 'approvers' ? { ...row, value: '2 Approvers, one after the other' } : row)), changes: [] }
    expect(text(panel(two))).toContain('Who approves The Planner asks each time. 2 Approvers, one after the other')
    expect(panel(two, 'approvers')).toMatch(/aria-pressed="true"[^>]*>2 Approvers, one after the other/)
    expect(panel(two, 'approvers')).toMatch(/aria-pressed="false"[^>]*>Any Approver on the team/)
  })

  it('lists the changes of every default under one Changes, with the platform’s own words, who, what, from and to', () => {
    const html = panel(ALICE)
    expect(html).toMatch(/<h3[^>]*>Changes<\/h3>/)
    expect(html).not.toContain('<details')
    expect(text(html)).toContain('Alice moved the records before an Approver is asked from 20 to 25.')
    expect(text(html)).toContain('Alice set the Jira project to OPS.')
    expect(text(html).indexOf('moved the records')).toBeLessThan(text(html).indexOf('set the Jira project'))
  })

  it('ADR 0070: says the number it started at, as the platform sends it, at the foot of the list', () => {
    expect(text(panel(ALICE))).toContain('Records before an Approver is asked 20 records, since the platform was set up.')
  })

  it('says the usual number in records, one as one', () => {
    expect(text(panel(ALICE))).toContain('A step can use another. 25 records')
    const one = { ...ALICE, rows: ALICE.rows.map((row) => (row.key === 'ask_above' ? { ...row, value: '1' } : row)) }
    expect(text(panel(one))).toContain('1 record Change')
  })

  it('ADR 0070: opens a box for the number, labelled, with the number now in it, and Save', () => {
    const html = panel(ALICE, 'ask_above')
    expect(html).toMatch(/<input[^>]*aria-label="Records, 1 to 100"[^>]*value="25"/)
    expect(html).toMatch(/inputMode="numeric"|inputmode="numeric"/)
    expect(buttons(html)).toContain('Save')
    expect(buttons(html)).not.toContain('Ask each time')
    expect(html).not.toContain('aria-invalid')
  })

  it('ADR 0070: says Use a whole number from 1 to 100. in an alert, and marks the box', () => {
    const html = panel(ALICE, 'ask_above', 'Use a whole number from 1 to 100.', '150')
    expect(html).toMatch(/<input[^>]*aria-invalid="true"/)
    expect(html).toMatch(/aria-describedby="[^"]+"/)
    expect(html).toMatch(/role="alert">Use a whole number from 1 to 100\./)
  })

  it('shows a refusal in words', () => {
    expect(text(panel(ALICE, 'jira_project', 'That isn’t one of the choices.'))).toContain('That isn’t one of the choices.')
  })

  it('shows Carol, an Operator who is no Admin, the rows and the changes, and nothing to press', () => {
    expect(CAROL.you_can_change).toBe(false)
    const html = tab(CAROL_ME, CAROL)
    expect(text(html)).toContain('Admins change these.')
    expect(html).not.toContain('Change Jira project')
    expect(html).not.toContain('<input')
    expect(buttons(panel(CAROL, 'jira_project'))).toEqual([])
    expect(buttons(panel(CAROL, 'ask_above'))).toEqual([])
  })

  it('shows Alice the tab through Settings, with Change on two rows', () => {
    const html = tab(ALICE_ME, ALICE)
    expect(html).toContain('aria-pressed="true"')
    expect(html).toContain('aria-label="Change Jira project"')
    expect(html).toContain('aria-label="Change Records before an Approver is asked"')
    expect(text(html)).not.toContain('Admins change these.')
  })

  it('sends the value, or null for Ask each time, to the key’s own address', async () => {
    const sent: unknown[] = []
    const client = { PUT: (path: string, init: unknown) => (sent.push([path, init]), Promise.resolve({ data: ALICE, response: { ok: true, status: 200 } })) } as unknown as ApiClient
    await sendTeamDefault(client, 'jira_project', 'SUP')
    await sendTeamDefault(client, 'approvers', null)
    await sendTeamDefault(client, 'ask_above', '30')
    expect(sent).toEqual([
      ['/api/v1/settings/team-defaults/{key}', { params: { path: { key: 'jira_project' } }, body: { value: 'SUP' } }],
      ['/api/v1/settings/team-defaults/{key}', { params: { path: { key: 'approvers' } }, body: { value: null } }],
      ['/api/v1/settings/team-defaults/{key}', { params: { path: { key: 'ask_above' } }, body: { value: '30' } }],
    ])
  })
})
