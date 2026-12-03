import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import confirmationsAlice from '../../../../contracts/fixtures/people/confirmations.alice.json'
import confirmationsBob from '../../../../contracts/fixtures/people/confirmations.bob.json'
import list from '../../../../contracts/fixtures/people/list.json'
import meN8nInvited from '../../../../contracts/fixtures/people/me-n8n.invited.json'
import meN8nReady from '../../../../contracts/fixtures/people/me-n8n.ready.json'
import personN8n from '../../../../contracts/fixtures/people/person.n8n-access.json'
import refusalN8n from '../../../../contracts/fixtures/people/refusal.n8n_operators_only.json'
import personApprover from '../../../../contracts/fixtures/people/person.approver.json'
import capabilities from '../../../../contracts/fixtures/planner/capabilities.json'
import history from '../../../../contracts/fixtures/settings/history.json'
import connections from '../../../../contracts/fixtures/settings/connections.json'
import modelActive from '../../../../contracts/fixtures/settings/model.active.json'
import modelEmpty from '../../../../contracts/fixtures/settings/model.empty.json'
import pendingAlice from '../../../../contracts/fixtures/settings/model.pending.alice.json'
import pendingBob from '../../../../contracts/fixtures/settings/model.pending.bob.json'
import { App } from '../../App'
import { ApiProvider } from '../../api/context'
import { ApiError, type ApiClient } from '../../api/client'
import { sendN8nAccess } from '../../api/settingsQueries'
import { createDevSession } from '../../api/session'
import type { ConfirmationOut, ConnectionOut, ConnectionsView, Me, ModelOut, MyN8nOut, PersonOut } from '../../api/types'
import { MODEL_READ_ONLY_WORDS, NO_MODEL_WORDS, notNowWords } from './ModelTab'
import { PEOPLE_LEAD } from './PeopleTab'
import { checkResultWords, GITHUB_KEY_NOTE } from './connections'
import { n8nAccessWords, ONLY_OPERATORS_WORDS, SETTINGS_OFF_WORDS, settingsErrorWords } from './settings'
import { SettingsTabs } from './SettingsTabs'

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver'], on_list: true }
const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver'], on_list: true }
const CAROL: Me = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true }

const ALL = connections as ConnectionsView
const withConnection = (id: string, change: Partial<ConnectionOut>): ConnectionsView => ({ ...ALL, connections: ALL.connections.map((c) => (c.id === id ? { ...c, ...change } : c)) })
const CALM: ConnectionsView = {
  ...ALL,
  connections: ALL.connections.map((c) => ({ ...c, state: c.id === 'model' ? c.state : 'working', problem: c.id === 'model' ? c.problem : null, fix: c.id === 'model' ? c.fix : null, expires_at: null })),
}

const PEOPLE = list.people as PersonOut[]
const DAVE_ID = 'per_01JD4VE'
const withDave = (dave: PersonOut) => PEOPLE.map((person) => (person.id === DAVE_ID ? dave : person))
const CONFIRMED = withDave(personApprover as PersonOut)
const NOT_NOW = withDave({ ...(personApprover as PersonOut), approver: false })
const approverOnly = (confirmations: { confirmations: unknown[] }) =>
  (confirmations.confirmations as ConfirmationOut[]).filter((entry) => entry.kind === 'approver')

interface Setup {
  readonly me?: Me
  readonly tab?: 'connections' | 'model' | 'people' | 'how'
  readonly connections?: ConnectionsView | Error
  readonly model?: unknown
  readonly people?: PersonOut[]
  readonly confirmations?: ConfirmationOut[]
  readonly myN8n?: MyN8nOut
}

function render({ me = ALICE, tab = 'model', model = modelActive, people = PEOPLE, confirmations = [], connections: shown = CALM, myN8n }: Setup = {}): string {
  const session = createDevSession({ getItem: () => me.id, setItem: () => undefined })
  const user = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', user], me)
  queryClient.setQueryData(['model-settings', user], model)
  queryClient.setQueryData(['people', user], people)
  queryClient.setQueryData(['confirmations', user], confirmations)
  queryClient.setQueryData(['settings-history', user], history.changes)
  queryClient.setQueryData(['connections', user], shown)
  queryClient.setQueryData(['capabilities', user], capabilities)
  if (myN8n) queryClient.setQueryData(['my-n8n', user], myN8n)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={[tab === 'connections' ? '/settings' : `/settings?tab=${tab}`]}>
          <SettingsTabs now={new Date('2026-11-09T03:00:00Z')} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) =>
  html
    .replace(/<[^>]*>/g, ' ')
    .replaceAll('&#x27;', "'")
    .replaceAll('&amp;', '&')
    .replace(/\s+/g, ' ')
    .replace(/ ([,.])/g, '$1')
    .trim()
const boxOf = (html: string, id: string) => new RegExp(`<input[^>]*id="${id}"[^>]*>`).exec(html)?.[0] ?? ''
const rowOf = (html: string, name: string) => [...html.matchAll(/<li class="[^"]*person[^"]*">([\s\S]*?)<\/li>/g)].map((match) => match[1] ?? '').find((row) => row.includes(`<b>${name}`)) ?? ''
const checkboxes = (html: string) => [...html.matchAll(/<input[^>]*type="checkbox"[^>]*>/g)].map((match) => match[0])
const buttonsIn = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((match) => text(match[1] ?? ''))

describe('the Settings tabs', () => {
  it('offer Connections, People and permissions, the AI model and How it works to an Operator, in that order, with the one shown marked pressed', () => {
    const html = render({ tab: 'connections' })
    expect(html).toMatch(/role="group" aria-label="Settings sections"/)
    expect(html).toMatch(
      /<button type="button" aria-pressed="true">Connections.*<button type="button" aria-pressed="false">People and permissions.*<button type="button" aria-pressed="false">AI model.*<button type="button" aria-pressed="false">How it works/s,
    )
    expect(render({ tab: 'people' })).toMatch(/<button type="button" aria-pressed="true">People and permissions/)
    expect(render({ tab: 'model' })).toMatch(/<button type="button" aria-pressed="true">AI model/)
    expect(render({ tab: 'how' })).toMatch(/<button type="button" aria-pressed="true">How it works/)
  })

  it('leave How it works out for an Approver who is not an Operator, and open Connections if the address asks for it', () => {
    const html = render({ me: BOB, tab: 'how' })
    expect(buttonsIn(html).slice(0, 3)).toEqual(['Connections', 'Approval', 'People and permissions'])
    expect(html).not.toContain('How it works')
    expect(html).toMatch(/<button type="button" aria-pressed="true">Connections/)
  })

  it('put the Agent library’s tabs inside How it works', () => {
    const html = render({ tab: 'how' })
    expect(html).toContain('aria-label="Show"')
    expect(text(html)).toContain('What it can do')
  })

  it('mark the tabs that need the viewer', () => {
    const bob = render({ me: BOB, model: pendingBob, confirmations: confirmationsBob.confirmations as ConfirmationOut[] })
    expect(bob.match(/\(needs you\)/g)).toHaveLength(2)
    const alice = render({ model: pendingAlice, confirmations: confirmationsAlice.confirmations as ConfirmationOut[] })
    expect(alice).not.toContain('(needs you)')
  })

  it('never mark the AI model for the person whose own address waits, even with no model yet', () => {
    expect(render({ model: { ...pendingAlice, active: null } })).not.toContain('(needs you)')
    expect(render({ me: BOB, model: { ...pendingBob, active: null } }).match(/\(needs you\)/g)).toHaveLength(1)
  })

  it('load the Settings page itself in the shell, with its heading at once', () => {
    const queryClient = new QueryClient()
    const session = createDevSession(null)
    queryClient.setQueryData(['me', session.cacheScope()], ALICE)
    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter initialEntries={['/settings']}>
            <App />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
    expect(html).toMatch(/<h1 tabindex="-1">Settings<\/h1>/)
    expect(text(html)).not.toContain('Every change here is recorded')
  })
})

const cardOf = (html: string, id: string) => new RegExp(`<article[^>]*data-connection="${id}"[\\s\\S]*?</article>`).exec(html)?.[0] ?? ''

describe('the Connections tab', () => {
  const html = render({ tab: 'connections', connections: ALL })

  it('opens first and shows Jira, GitHub and Teams, but not the AI model, which has its own tab', () => {
    expect(['jira', 'github', 'teams'].map((id) => cardOf(html, id) !== '')).toEqual([true, true, true])
    expect(cardOf(html, 'model')).toBe('')
  })

  it('says a working connection works, when it was checked, what uses it and the key’s last two characters', () => {
    const jira = text(cardOf(render({ tab: 'connections', connections: withConnection('jira', { key_ends_in: '9c' }) }), 'jira'))
    expect(jira).toContain('Working')
    expect(jira).not.toContain('Jira is working.')
    expect(jira).toContain('Checked today, 9:00')
    expect(jira).toContain('Practice copy')
    expect(jira).toContain('What uses it Read Jira tickets Find tickets by when they were last updated, their type or who owns them Create a Jira ticket after approval')
    expect(cardOf(render({ tab: 'connections', connections: withConnection('jira', { key_ends_in: '9c' }) }), 'jira').match(/<li>/g)).toHaveLength(3)
    expect(jira).toContain('Key Ends in 9c')
    expect(jira).not.toContain('Post messages')
  })

  it('says a key that runs out soon, with the one fix the platform gave, and that the result may be old for GitHub', () => {
    const github = text(cardOf(html, 'github'))
    expect(github).toContain('Working')
    expect(github).not.toContain('Key running out')
    expect(github).toContain('The key runs out soon. Ask whoever set up GitHub for a new key before this one runs out.')
    expect(github).toContain(GITHUB_KEY_NOTE)
    expect(text(cardOf(html, 'jira'))).not.toContain(GITHUB_KEY_NOTE)
  })

  it('gives a card that needs someone the amber pill, so it is never plain', () => {
    expect(cardOf(html, 'teams')).toMatch(/data-tone="wait"/)
    expect(cardOf(html, 'jira')).toMatch(/data-tone="ok"/)
  })

  it('says a connection that does not answer, when it last worked, and the one fix', () => {
    const teams = text(cardOf(html, 'teams'))
    expect(teams).toContain('Not working right now')
    expect(teams).toContain('Teams did not take the last message. Last seen working')
    expect(teams).toContain('Ask whoever set up the Teams address to check that it still works.')
  })

  it('never says a connection that was not checked works, and leaves out a time it has not got', () => {
    const teams = text(cardOf(render({ tab: 'connections', connections: withConnection('teams', { state: 'not_checked', checked_at: null, problem: 'Not checked yet. Teams is tried when the first approval request is sent.', fix: null }) }), 'teams'))
    expect(teams).toContain('Not checked yet. Teams is tried when the first approval request is sent.')
    expect(teams).not.toMatch(/is working|Checked /)
  })

  it('offers Check now to an Operator on each of the three, and nothing to replace a key', () => {
    expect(buttonsIn(html).filter((b) => b.startsWith('Check now'))).toEqual(['Check now for Jira', 'Check now for GitHub', 'Check now for Teams'])
    expect(text(html)).not.toMatch(/Replace the key/)
  })

  it('is read-only for an Approver who is not an Operator, and says only Operators change settings', () => {
    const forBob = render({ me: BOB, tab: 'connections', connections: { ...ALL, you_can_check: false } })
    expect(buttonsIn(forBob).filter((b) => b.startsWith('Check now'))).toEqual([])
    expect(forBob).not.toMatch(/disabled=""|aria-disabled="true"/)
    expect(text(forBob)).toContain(ONLY_OPERATORS_WORDS)
  })

  it('puts the name over the time it was checked', () => {
    expect(cardOf(html, 'jira')).toMatch(/<h3>Jira<\/h3><p[^>]*>Checked today, 9:00\.?<\/p>/)
  })

  it('counts every card it shows: the Tell flow sits under them, out of the cards a check reaches (walkthrough 3)', () => {
    const cards = html.match(/<article class="_connection_\w+"/g) ?? []
    expect(text(html)).toContain(`of ${String(cards.length)} working.`)
    expect(html.match(/<i data-tone=/g)).toHaveLength(cards.length)
    expect(text(cardOf(html, 'tell'))).toContain('Tell flow')
  })

  it('shows the Tell flow as a connection fact, read only, and never its address or a claim that it posts yet', () => {
    const set = text(cardOf(html, 'tell'))
    expect(set).toContain('Tell flow Set Workflows can post and email with it once Tell blocks arrive.')
    expect(set).toContain('Posts in CODESparks Ops')
    expect(set).toContain('Emails ops-lead@codesparks.example, support@codesparks.example')
    expect(set).toContain('Who changes these Whoever set up the platform, in its settings. The chat can’t change them.')
    const unset = text(cardOf(render({ tab: 'connections', connections: { ...ALL, tell: { flow_set: false, channel: 'CODESparks Ops', email_to: [] } } }), 'tell'))
    expect(unset).toContain('Tell flow Not set Not set up yet. Workflows can post and email with it once it is set and Tell blocks arrive.')
    expect(unset).toContain('Emails Nobody yet')
    expect(buttonsIn(cardOf(html, 'tell'))).toEqual([])
    expect(html).not.toMatch(/sig=|logic\.azure/)
  })

  it('marks the tab when a connection needs someone, and not when all is well', () => {
    expect(render({ tab: 'people', connections: ALL })).toMatch(/Connections[^<]*<span class="[^"]*dot[^"]*"/)
    expect(render({ tab: 'people' })).not.toMatch(/Connections[^<]*<span class="[^"]*dot[^"]*"/)
  })

  it('shows Confluence not set up on its card, and marks no tab for it', () => {
    const unset = { ...CALM, connections: CALM.connections.map((c) => (c.id === 'confluence' ? (ALL.connections.find((a) => a.id === 'confluence') as ConnectionOut) : c)) }
    expect(render({ tab: 'people', connections: unset })).not.toMatch(/Connections[^<]*<span class="[^"]*dot[^"]*"/)
    const card = text(render({ tab: 'connections', connections: unset }))
    expect(card).toContain('Confluence')
    expect(card).toContain('Not set up')
    expect(card).toContain('Confluence is not connected. Ask whoever set up the platform to connect Confluence.')
    expect(buttonsIn(render({ tab: 'connections', connections: unset }))).not.toContain('Check now for Confluence')
  })
})

describe('what a Check now found', () => {
  const found = (change: Partial<ConnectionOut>): ConnectionOut => ({ ...(ALL.connections[0] as ConnectionOut), ...change })
  it('says it answered only when the state is working', () => {
    expect(checkResultWords(found({ state: 'working' }))).toBe('Checked just now. Jira answered.')
  })
  it('says nothing was tried when the platform tried nothing, and never claims a test', () => {
    const words = checkResultWords(found({ id: 'teams', name: 'Teams', state: 'not_checked', problem: 'Not checked yet. Teams is tried when the first approval request is sent.' }))
    expect(words).toBe('Not checked yet. Teams is tried when the first approval request is sent.')
    expect(words).not.toMatch(/Checked just now|answered|works/)
  })
  it('says what is still wrong when the connection does not work', () => {
    expect(checkResultWords(found({ state: 'not_answering', problem: 'Jira is not answering.' }))).toBe('Checked just now. Jira is not answering.')
  })
})

describe('the AI model tab', () => {
  it('shows the model in use with only the last 2 characters of its key', () => {
    const main = text(render())
    expect(main).toContain('Connected')
    expect(main).toContain('AI Singapore gateway · claude-haiku-5-5')
    expect(main).toContain('API key ending x7. Saved by Alice on Mon 2 Nov. It answered the test in 1.4 s.')
  })

  it('never shows more of a key than its last 2 characters', () => {
    const longHint = { ...modelActive, active: { ...modelActive.active, key_hint: 'not-a-key-xyz9c' } }
    const html = render({ model: longHint })
    expect(html).toContain('API key ending 9c')
    expect(html).not.toContain('not-a-key')
    expect(html).not.toContain('xyz9c')
  })

  it('offers Connect with every known provider and another address, and a key field that holds no value', () => {
    const html = render()
    const main = text(html)
    expect(main).toContain('Change the model or key')
    for (const name of ['AI Singapore gateway', 'OpenAI', 'Anthropic', 'Google Gemini', 'Another address']) expect(main).toContain(name)
    const key = /<input[^>]*id="model-key"[^>]*>/.exec(html)?.[0] ?? ''
    expect(key).toContain('type="password"')
    expect(key).toMatch(/autocomplete="off"/i)
    expect(key).not.toMatch(/\svalue=/)
    expect(main).toContain('Leave it empty to keep the key ending x7.')
    expect(buttonsIn(html)).toContain('Connect')
  })

  it('says what runs do until a model is connected', () => {
    const main = text(render({ model: modelEmpty }))
    expect(main).toContain('Not connected')
    expect(main).toContain(NO_MODEL_WORDS)
    // An agent workflow run gets 409 "Connect an AI model in Settings to run agents." Only the watchlist summary has a template.
    expect(main).toContain('Without an AI model, the Planner can’t answer questions. The Software watchlist keeps checking for new releases.')
    expect(main).not.toMatch(/simple text from templates|keep using simple templates/)
    expect(main).toContain('Connect a model')
    expect(main).not.toContain('Leave it empty')
  })

  it('shows a new address waiting for an Approver to the person who entered it, who cannot confirm it', () => {
    const html = render({ model: pendingAlice })
    const main = text(html)
    expect(main).toContain('A new address is waiting for an Approver')
    expect(main).toContain('https://ai-gateway.ncs.example/v1 · ncs-llm-small. Entered by Alice.')
    expect(main).toContain('runs keep using claude-haiku-5-5')
    expect(main).toContain('You entered this address, so another Approver must confirm it.')
    expect(buttonsIn(html)).not.toContain('Confirm address')
  })

  it('says agent workflows can’t run while the first address waits, and that only the watchlist summary has a template', () => {
    const main = text(render({ model: { ...pendingAlice, active: null } }))
    expect(main).toContain('Until then, agent workflows can’t run, and only the Software watchlist’s summary uses a simple template.')
    expect(main).not.toContain('keep using simple templates')
  })

  it('says what runs use after not now, with a model and without one', () => {
    expect(notNowWords(modelActive.active as ModelOut)).toBe('You said not now. Runs keep using claude-haiku-5-5.')
    expect(notNowWords(null)).toBe('You said not now. Agent workflows can’t run, and only the Software watchlist’s summary uses a simple template.')
  })

  it('lets an Approver who did not ask confirm the address or say not now, read-only otherwise', () => {
    const html = render({ me: BOB, model: pendingBob })
    expect(buttonsIn(html)).toEqual(expect.arrayContaining(['Not now', 'Confirm address']))
    const main = text(html)
    expect(main).toContain(MODEL_READ_ONLY_WORDS)
    expect(main).toContain(ONLY_OPERATORS_WORDS)
    expect(html).not.toContain('<form')
    expect(html).not.toContain('<select')
    expect(html).not.toContain('<input')
    expect(html).not.toMatch(/disabled=""|aria-disabled="true"/)
  })

  it('says when the platform has the settings switched off', () => {
    const off = { ...modelEmpty, available: false, unavailable_message: 'Settings are off until SETTINGS_ENCRYPTION_KEY is set for platform-api.', you_can_change: false }
    const html = render({ model: off })
    expect(text(html)).toContain(SETTINGS_OFF_WORDS)
    expect(html).not.toContain('SETTINGS_ENCRYPTION_KEY')
    expect(html).not.toContain('<form')
  })

  it('keeps a history that never holds a key', () => {
    const main = text(render())
    expect(main).toContain('Change history')
    expect(main).toContain('The history never holds a key, only its last 2 characters.')
  })
})

describe('the People and permissions tab', () => {
  it('lists everyone with their roles, and says who has not signed in yet', () => {
    const html = render({ tab: 'people', confirmations: approverOnly(confirmationsAlice) })
    const main = text(html)
    expect(main).toContain(PEOPLE_LEAD)
    for (const name of ['Alice', 'Bob', 'Carol', 'Dave']) expect(rowOf(html, name)).not.toBe('')
    expect(text(rowOf(html, 'Alice'))).toContain('You')
    expect(text(rowOf(html, 'Dave'))).toContain('Hasn’t signed in yet')
    expect(text(rowOf(html, 'Bob'))).not.toContain('Hasn’t signed in yet')
    const bob = rowOf(html, 'Bob')
    expect(boxOf(bob, 'person-bob-operator')).not.toContain('checked')
    expect(boxOf(bob, 'person-bob-approver')).toContain('checked=""')
    expect(text(bob)).toContain('Operator for Bob')
  })

  it('shows a pending Approver to the Operator who asked, who cannot confirm it', () => {
    const html = render({ tab: 'people', confirmations: approverOnly(confirmationsAlice) })
    const dave = rowOf(html, 'Dave')
    expect(text(dave)).toContain('Approver: waiting for another Approver to confirm')
    expect(text(dave)).toContain('Asked by you, so another Approver must confirm it.')
    expect(buttonsIn(dave)).toEqual([])
    expect(boxOf(dave, 'person-per_01JD4VE-approver')).toContain('checked=""')
    expect(boxOf(dave, 'person-per_01JD4VE-approver')).toContain('disabled=""')
  })

  it('shows the request to an Approver who did not ask, with Confirm and Not now', () => {
    const html = render({ me: BOB, tab: 'people', confirmations: approverOnly(confirmationsBob) })
    const dave = rowOf(html, 'Dave')
    expect(text(dave)).toContain('Approver: waiting for another Approver to confirm')
    expect(buttonsIn(dave)).toEqual(['Not now for Dave', 'Confirm Dave as an Approver'])
  })

  it('tells an Operator who is not an Approver that it waits for one', () => {
    const forCarol = approverOnly(confirmationsAlice).map((entry) => ({ ...entry, why_not: 'not_an_approver' as const }))
    const dave = rowOf(render({ me: CAROL, tab: 'people', confirmations: forCarol }), 'Dave')
    expect(text(dave)).toContain('Asked by Alice. Waiting for an Approver to confirm.')
    expect(buttonsIn(dave)).toEqual([])
  })

  it('shows a confirmed Approver as an Approver, with nothing waiting', () => {
    const dave = rowOf(render({ tab: 'people', people: CONFIRMED }), 'Dave')
    expect(boxOf(dave, 'person-per_01JD4VE-approver')).toContain('checked=""')
    expect(boxOf(dave, 'person-per_01JD4VE-approver')).not.toContain('disabled')
    expect(text(dave)).not.toContain('waiting for another Approver')
  })

  it('shows someone an Approver said not now to as not an Approver, with nothing waiting', () => {
    const dave = rowOf(render({ tab: 'people', people: NOT_NOW }), 'Dave')
    expect(boxOf(dave, 'person-per_01JD4VE-approver')).not.toContain('checked')
    expect(text(dave)).not.toContain('waiting for another Approver')
  })

  it('lets an Operator add a person and tick roles', () => {
    const html = render({ tab: 'people' })
    const main = text(html)
    expect(main).toContain('Add a person')
    expect(html).toMatch(/<label for="add-email">Work email<\/label>/)
    expect(html).toMatch(/<label for="add-name">Name<\/label>/)
    expect(checkboxes(html).filter((box) => box.includes('disabled') && !box.includes('-n8n'))).toEqual([checkboxes(html).find((box) => box.includes('per_01JD4VE-approver'))])
    expect(buttonsIn(html)).toContain('Add')
  })

  it('is read-only for an Approver who is not an Operator: each person’s roles in words, and no control they can’t use', () => {
    const html = render({ me: BOB, tab: 'people', people: CONFIRMED })
    expect(text(html)).toContain(ONLY_OPERATORS_WORDS)
    expect(checkboxes(html)).toEqual([])
    expect(html).not.toMatch(/disabled=""|aria-disabled="true"/)
    expect(text(rowOf(html, 'Alice'))).toContain('Operator and Approver')
    expect(text(rowOf(html, 'Bob'))).toMatch(/You .*Approver$/)
    expect(text(rowOf(html, 'Carol'))).toMatch(/Operator$/)
    expect(text(rowOf(html, 'Dave'))).toMatch(/Operator and Approver$/)
    expect(html).not.toContain('<form')
    expect(buttonsIn(html).filter((name) => !['Connections', 'Approval', 'AI model', 'People and permissions'].includes(name))).toEqual([])
  })

  it('explains the rules, two Approvers and one Operator among them', () => {
    const main = text(render({ tab: 'people' }))
    expect(main).toContain('Making someone an Approver needs another Approver to confirm it.')
    expect(main).toContain('At least 2 people are Approvers, so nobody has to approve their own work.')
    expect(main).toContain('At least 1 person is an Operator, so someone can always change settings.')
  })

  it('keeps a history that names who asked and who decided', () => {
    const main = text(render({ tab: 'people' }))
    expect(main).toContain('Change history (4)')
    expect(main).toContain('Bob confirmed Dave as an Approver, as Alice asked.')
    expect(main).toContain('Asked by Alice, decided by Bob.')
  })

  it('never uses the retired names', () => {
    for (const html of [render(), render({ tab: 'people' }), render({ me: BOB, tab: 'people' })]) {
      expect(text(html)).not.toMatch(/room lead|release checker|use case/i)
    }
  })
})

describe('the Teams card', () => {
  it('says Teams sends approval requests to Approvers, and nothing about messages', () => {
    const teams = text(cardOf(render({ tab: 'connections' }), 'teams'))
    expect(teams).toContain('What it does Sends approval requests to Approvers')
    expect(teams).not.toMatch(/post|message/i)
    expect(text(cardOf(render({ tab: 'connections' }), 'jira'))).not.toContain('What it does')
  })
})

describe('n8n access on People and permissions', () => {
  const REASON = 'Only Operators can have n8n access, and Approvers never can.'
  const boxFor = (html: string, id: string) => boxOf(html, `person-${id}-n8n`)
  const CAROL_ID = 'carol'
  const withCarol = (carol: Partial<PersonOut>) => PEOPLE.map((person) => (person.id === CAROL_ID ? { ...(personN8n as PersonOut), ...carol } : person))

  it('lets an Operator tick it for an Operator who is not an Approver', () => {
    const html = render({ tab: 'people' })
    expect(boxFor(html, CAROL_ID)).not.toContain('disabled')
    expect(text(rowOf(html, 'Carol'))).toContain('n8n access for Carol')
    expect(text(rowOf(html, 'Carol'))).not.toContain(REASON)
  })

  it('offers no box that can never be ticked: not for an Approver, nor while an Approver role waits', () => {
    const html = render({ tab: 'people' })
    for (const id of ['alice', 'bob', DAVE_ID]) expect(html, id).not.toContain(`id="person-${id}-n8n"`)
    expect(checkboxes(html).filter((box) => box.includes('-n8n') && box.includes('disabled'))).toEqual([])
  })

  it('says on the row why an Approver has no box', () => {
    const html = render({ tab: 'people' })
    for (const name of ['Alice', 'Bob', 'Dave']) expect(text(rowOf(html, name)), name).toContain('Approvers can’t have n8n access.')
    expect(text(rowOf(html, 'Carol'))).not.toContain('Approvers can’t')
    expect(text(rowOf(render({ me: BOB, tab: 'people' }), 'Alice'))).not.toContain('Approvers can’t')
  })

  it('always lets an Operator end it, whatever else the person is waiting for', () => {
    const people = PEOPLE.map((person) => (person.id === DAVE_ID ? { ...person, n8n_access: true, n8n_account: 'ready' as const } : person))
    expect(boxFor(render({ tab: 'people', people }), DAVE_ID)).not.toContain('disabled')
  })

  it('shows it ticked, and what their n8n account is waiting for, but nothing once the account is ready', () => {
    expect(boxFor(render({ tab: 'people', people: withCarol({}) }), CAROL_ID)).toContain('checked')
    expect(text(rowOf(render({ tab: 'people', people: withCarol({ n8n_account: 'invited' }) }), 'Carol'))).toContain('n8n: waiting for them to set a password')
    expect(text(rowOf(render({ tab: 'people', people: withCarol({ n8n_account: 'none' }) }), 'Carol'))).toContain('n8n: no account yet')
    expect(text(rowOf(render({ tab: 'people', people: withCarol({}) }), 'Carol'))).not.toContain('n8n:')
  })

  it('says n8n access in words for someone who can only read the page', () => {
    const html = render({ me: BOB, tab: 'people', people: withCarol({}) })
    expect(text(rowOf(html, 'Carol'))).toMatch(/Operator, n8n access$/)
    expect(checkboxes(html)).toEqual([])
  })

  it('lists the rule', () => {
    expect(text(render({ tab: 'people' }))).toContain('Only Operators can have n8n access. Gaining the Approver role ends it.')
  })

  it('sends the tick to the n8n access route', async () => {
    const sent: unknown[] = []
    const client = { PUT: (path: string, init: unknown) => (sent.push([path, init]), Promise.resolve({ data: personN8n, response: { ok: true, status: 200 } })) } as unknown as ApiClient
    await sendN8nAccess(client, CAROL_ID, true)
    expect(sent).toEqual([['/api/v1/people/{person_id}/n8n-access', { params: { path: { person_id: CAROL_ID } }, body: { n8n_access: true } }]])
  })

  it('says it was given or ended in plain words', () => {
    expect(n8nAccessWords('Carol', true)).toBe('Carol has n8n access.')
    expect(n8nAccessWords('Carol', false)).toBe('Carol’s n8n access ended.')
  })

  it('shows the platform’s refusal words as they are', () => {
    expect(settingsErrorWords(new ApiError(409, refusalN8n), 'dev', 'person', 'Bob')).toBe(refusalN8n.message)
  })

  it('shows your own row a link to set your n8n password while the account is waiting for one', () => {
    const html = render({ me: CAROL, tab: 'people', people: withCarol({ n8n_account: 'invited' }), myN8n: meN8nInvited as MyN8nOut })
    const link = new RegExp('<a [^>]*href="([^"]*)"[^>]*>Set your n8n password</a>').exec(html)
    expect(link?.[1]).toBe(meN8nInvited.set_password_url)
    expect(link?.[0]).toContain('target="_blank"')
    expect(link?.[0]).toContain('rel="noopener noreferrer"')
  })

  it('shows no link once the account is ready', () => {
    const html = render({ me: CAROL, tab: 'people', people: withCarol({}), myN8n: meN8nReady as MyN8nOut })
    expect(html).not.toContain('Set your n8n password')
  })

  it('speaks to you on your own row while your account waits for its password', () => {
    const html = render({ me: CAROL, tab: 'people', people: withCarol({ n8n_account: 'invited' }), myN8n: meN8nInvited as MyN8nOut })
    expect(text(rowOf(html, 'Carol'))).toContain('n8n: waiting for you to set a password')
    expect(text(rowOf(html, 'Carol'))).not.toContain('them')
  })

  it('never shows the link on another person’s row', () => {
    const html = render({ me: ALICE, tab: 'people', people: withCarol({ n8n_account: 'invited' }), myN8n: meN8nInvited as MyN8nOut })
    expect(html).not.toContain('Set your n8n password')
    expect(html).not.toContain('example-not-a-real-token')
  })
})

describe('the Settings tabs, in the taste pass', () => {
  it('lead with one finding on Connections, counted from the cards, and carry no intro lines', () => {
    const some = text(render({ tab: 'connections', connections: ALL }))
    expect(some).toContain('2 of 4 working. A check only reads, so it never changes anything.')
    expect(text(render({ tab: 'connections' }))).toContain('4 of 4 working.')
    expect(some).not.toContain('The systems the platform signs in to')
    expect(text(render({ tab: 'model' }))).not.toContain('The model the agents use to plan')
  })

  it('count the working connections from the same words as the card pills, and give not set up the grey tone on the dot', () => {
    const html = render({ tab: 'connections', connections: ALL })
    const cards = ['jira', 'github', 'teams', 'confluence'].map((id) => text(cardOf(html, id)))
    const pills = cards.filter((card) => / Working /.test(` ${card} `) && !card.includes('Not working')).length
    expect(text(html)).toContain(`${pills} of 4 working.`)
    const dots = [...html.matchAll(/<i data-tone="([^"]*)"/g)].map((m) => m[1])
    expect(dots).toEqual(['ok', 'ok', 'wait', 'off'])
  })

  it('still mark the Connections tab when an expiring key is the only issue', () => {
    const calm = { ...CALM, connections: CALM.connections.map((c) => (c.id === 'github' ? { ...c, expires_at: '2026-11-18T09:00:00Z' } : c)) }
    expect(render({ tab: 'people', connections: calm })).toMatch(/Connections[^<]*<span class="[^"]*dot[^"]*"/)
    expect(text(render({ tab: 'connections', connections: calm }))).toContain('4 of 4 working.')
  })

  it('keep each tab name as a hidden heading, not a visible repeat', () => {
    for (const [tab, name] of [['connections', 'Connections'], ['people', 'People and permissions'], ['model', 'AI model']] as const) {
      const html = render({ tab })
      expect(html).toMatch(new RegExp(`<h2[^>]*class="[^"]*visually-hidden[^"]*"[^>]*>${name}</h2>`))
    }
  })

  it('list the role rules as plain text, with no decorative icon', () => {
    const rules = /<ul[^>]*aria-label="The rules"[^>]*>([\s\S]*?)<\/ul>/.exec(render({ tab: 'people' }))?.[1] ?? ''
    expect(rules).toContain('<li')
    expect(rules).not.toContain('<svg')
  })

  it('give every row the same three role slots, so the boxes line up', () => {
    const html = render({ tab: 'people' })
    for (const name of ['Alice', 'Carol']) expect(rowOf(html, name)).toMatch(/class="[^"]*roles[^"]*"/)
    expect(rowOf(html, 'Carol').match(/class="[^"]*roleSlot[^"]*"/g)).toHaveLength(3)
    expect(rowOf(html, 'Alice').match(/class="[^"]*roleSlot[^"]*"/g)).toHaveLength(3)
  })
})
