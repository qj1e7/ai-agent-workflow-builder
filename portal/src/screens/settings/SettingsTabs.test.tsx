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
import systemsAlice from '../../../../contracts/fixtures/settings/systems.alice.json'
import modelActive from '../../../../contracts/fixtures/settings/model.active.json'
import modelEmpty from '../../../../contracts/fixtures/settings/model.empty.json'
import pendingAlice from '../../../../contracts/fixtures/settings/model.pending.alice.json'
import pendingBob from '../../../../contracts/fixtures/settings/model.pending.bob.json'
import { App } from '../../App'
import { ApiProvider } from '../../api/context'
import { ApiError, type ApiClient } from '../../api/client'
import { sendN8nAccess } from '../../api/settingsQueries'
import { createDevSession } from '../../api/session'
import type { ConfirmationOut, ConnectionOut, Me, ModelOut, MyN8nOut, PersonOut, SystemOut, SystemsView } from '../../api/types'
import { MODEL_CHECKING_WORDS, MODEL_READ_ONLY_WORDS, NO_MODEL_WORDS, notNowWords } from './ModelTab'
import { PEOPLE_LEAD } from './PeopleTab'
import { n8nAccessWords, ONLY_ADMINS_WORDS, SETTINGS_OFF_WORDS, settingsErrorWords } from './settings'
import { SettingsTabs } from './SettingsTabs'

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver', 'admin'], on_list: true }
const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver', 'admin'], on_list: true }
const CAROL: Me = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true }
/** An Approver who is no Admin, so Settings are read only. */
const ERIN: Me = { id: 'erin', display: 'Erin', roles: ['approver'], on_list: true }

const ALICE_SYSTEMS = systemsAlice as SystemsView
const withSystem = (id: string, change: Partial<SystemOut>): SystemsView => ({ ...ALICE_SYSTEMS, added: ALICE_SYSTEMS.added.map((s) => (s.system === id ? { ...s, ...change } : s)) })
/** Every added system works, so nothing marks the tab. */
const CALM: SystemsView = { ...ALICE_SYSTEMS, added: ALICE_SYSTEMS.added.map((s) => ({ ...s, state: 'working', state_words: null })) }

const PEOPLE = list.people as PersonOut[]
const DAVE_ID = 'per_01JD4VE'
const withDave = (dave: PersonOut) => PEOPLE.map((person) => (person.id === DAVE_ID ? dave : person))
const CONFIRMED = withDave(personApprover as PersonOut)
const NOT_NOW = withDave({ ...(personApprover as PersonOut), approver: false })
const approverOnly = (confirmations: { confirmations: unknown[] }) =>
  (confirmations.confirmations as ConfirmationOut[]).filter((entry) => entry.kind === 'approver')

interface Setup {
  readonly me?: Me
  readonly tab?: 'systems' | 'model' | 'people' | 'approval' | 'how' | 'defaults' | 'advanced'
  readonly systems?: SystemsView
  readonly address?: string
  readonly model?: unknown
  readonly people?: PersonOut[]
  readonly confirmations?: ConfirmationOut[]
  readonly myN8n?: MyN8nOut
  readonly connections?: ConnectionOut[]
}

function render({ me = ALICE, tab = 'model', model = modelActive, people = PEOPLE, confirmations = [], systems: shown = CALM, address, myN8n, connections }: Setup = {}): string {
  const session = createDevSession({ getItem: () => me.id, setItem: () => undefined })
  const user = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', user], me)
  queryClient.setQueryData(['model-settings', user], model)
  queryClient.setQueryData(['people', user], people)
  queryClient.setQueryData(['confirmations', user], confirmations)
  queryClient.setQueryData(['settings-history', user], history.changes)
  queryClient.setQueryData(['systems', user], shown)
  queryClient.setQueryData(['capabilities', user], capabilities)
  if (myN8n) queryClient.setQueryData(['my-n8n', user], myN8n)
  if (connections) queryClient.setQueryData(['connections', user], { connections })
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={[address ?? (tab === 'systems' ? '/settings' : `/settings?tab=${tab}`)]}>
          <SettingsTabs now={new Date(tab === 'systems' ? '2026-12-03T03:00:00Z' : '2026-11-09T03:00:00Z')} />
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
  it('offer Connections, People, Approval and Advanced, in that order, with the one shown marked pressed', () => {
    const html = render({ tab: 'systems' })
    expect(html).toMatch(/role="group" aria-label="Settings sections"/)
    expect(html).toMatch(/<button type="button" data-tab="[a-z]+" aria-pressed="true">Connections.*<button type="button" data-tab="[a-z]+" aria-pressed="false">People.*<button type="button" data-tab="[a-z]+" aria-pressed="false">Approval.*<button type="button" data-tab="[a-z]+" aria-pressed="false">Advanced/s)
    expect(render({ tab: 'people' })).toMatch(/<button type="button" data-tab="[a-z]+" aria-pressed="true">People/)
    expect(render({ tab: 'approval' })).toMatch(/<button type="button" data-tab="[a-z]+" aria-pressed="true">Approval/)
    expect(render({ tab: 'model' })).toMatch(/<button type="button" data-tab="[a-z]+" aria-pressed="true">Advanced/)
    expect(render({ tab: 'defaults' })).toMatch(/<button type="button" data-tab="[a-z]+" aria-pressed="true">Advanced/)
  })

  it('keep no link to What it can do, which the person menu opens', () => {
    expect(render({ tab: 'advanced' })).not.toMatch(/How it works|What it can do/)
  })

  it('keep the AI model and the team defaults on Advanced, and the approval control on its own tab', () => {
    const advanced = render({ tab: 'advanced' })
    expect(advanced).toMatch(/id="model-heading".*id="defaults-heading"/s)
    expect(advanced).not.toContain('id="people-heading"')
    expect(render({ tab: 'people' })).toMatch(/id="people-heading"/)
  })

  it('leave What it can do to Operators, and open Connections if the address asks for it', () => {
    const html = render({ me: BOB, tab: 'how' })
    expect(buttonsIn(html).slice(0, 4)).toEqual(['Connections', 'People', 'Approval', 'Advanced'])
    expect(html).toContain('What it can do is for Operators, so this shows Connections.')
    expect(html).toMatch(/<button type="button" data-tab="[a-z]+" aria-pressed="true">Connections/)
  })

  it('leaves the page for an Operator who opens the old How it works address, to What it can do', () => {
    // A Navigate draws nothing, so the Settings tabs are gone.
    expect(render({ tab: 'how' })).not.toContain('aria-label="Settings sections"')
  })

  it('mark the tabs that need the viewer', () => {
    const bob = render({ me: BOB, model: pendingBob, confirmations: confirmationsBob.confirmations as ConfirmationOut[] })
    expect(bob.match(/\(needs you\)/g)).toHaveLength(2)
    const alice = render({ model: pendingAlice, confirmations: approverOnly(confirmationsAlice) })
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

describe('the Connections tab mark', () => {
  it('marks the tab when a system does not work, and not when all work or one is only not tested', () => {
    const broken = withSystem('zendesk', { state: 'not_working', state_words: 'x' })
    expect(render({ tab: 'people', systems: broken })).toMatch(/Connections[^<]*<span class="[^"]*dot[^"]*"/)
    expect(render({ tab: 'people', systems: withSystem('pagerduty', { state: 'not_tested', state_words: null }) })).not.toMatch(/Connections[^<]*<span class="[^"]*dot[^"]*"/)
    expect(render({ tab: 'people' })).not.toMatch(/Connections[^<]*<span class="[^"]*dot[^"]*"/)
  })

  it('is what an old Connections address opens', () => {
    const html = render({ tab: 'systems', systems: ALICE_SYSTEMS, address: '/settings?tab=connections' })
    expect(html).toMatch(/<button type="button" data-tab="[a-z]+" aria-pressed="true">Connections/)
    expect(text(html)).toContain('4 of 4 working.')
  })
})

describe('the AI model tab', () => {
  it('shows the model in use with only the last 2 characters of its key, and calls it Saved until the health check answers (F21)', () => {
    const main = text(render())
    expect(main).toContain('Saved AI Singapore gateway')
    expect(main).toContain(MODEL_CHECKING_WORDS)
    expect(main).not.toContain('Connected')
    expect(main).toContain('AI Singapore gateway · claude-haiku-5-5')
    expect(main).toContain('API key ending x7. Saved by Alice on Mon 2 Nov. It answered the test in 1.4 s.')
  })

  it('says when the model in use refuses its calls, why in the platform’s words, and what to do, and says Working, with when it was checked, once a call works', () => {
    const model = (state: ConnectionOut['state'], problem: string | null, fix: string | null): ConnectionOut => ({
      id: 'model',
      name: 'AI model',
      practice: false,
      state,
      checked_at: '2026-11-09T02:00:00Z',
      last_ok_at: '2026-11-08T03:00:00Z',
      problem,
      key_ends_in: 'x7',
      expires_at: null,
      fix,
    })
    const refused = text(render({ connections: [model('needs_attention', 'Anthropic refused the last call: your credit or quota is used up.', 'Add credit with the provider, then try again.')] }))
    expect(refused).toContain('Needs attention')
    expect(refused).not.toContain('Connected')
    expect(refused).toContain('Anthropic refused the last call: your credit or quota is used up. Last seen working Sun 8 Nov, 11:00. Add credit with the provider, then try again.')
    const quiet = text(render({ connections: [model('not_answering', 'Anthropic is not answering.', 'Nothing to change yet. Try again in a few minutes.')] }))
    expect(quiet).toContain('Not working right now')
    expect(quiet).toContain('Anthropic is not answering.')
    const back = text(render({ connections: [model('working', null, null)] }))
    expect(back).toContain('Working AI Singapore gateway')
    expect(back).toContain('It answered the test in 1.4 s. Checked today, 10:00.')
    expect(back).not.toContain('Needs attention')
  })

  it('says when every call fails, with the provider’s answer and when it last worked, in place of the test it passed when saved (#476)', () => {
    const failing: ConnectionOut = {
      id: 'model',
      name: 'AI model',
      practice: false,
      state: 'needs_attention',
      checked_at: '2026-11-09T02:00:00Z',
      last_ok_at: '2026-11-08T03:00:00Z',
      problem: 'AI Singapore gateway answered 400 to the last call.',
      key_ends_in: 'x7',
      expires_at: null,
      fix: 'Connect again under Settings, AI model, and save to test it.',
    }
    const main = text(render({ connections: [failing] }))
    expect(main).toContain('Needs attention')
    expect(main).not.toContain('Connected')
    expect(main).toContain('AI Singapore gateway answered 400 to the last call. Last seen working Sun 8 Nov, 11:00. Connect again under Settings, AI model, and save to test it.')
    expect(main).toContain('API key ending x7. Saved by Alice on Mon 2 Nov.')
    expect(main).not.toContain('answered the test')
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

  it('shows a new address waiting for a second Admin to the person who entered it, who cannot confirm it', () => {
    const html = render({ model: pendingAlice })
    const main = text(html)
    expect(main).toContain('A new address is waiting for a second Admin')
    expect(main).toContain('https://ai-gateway.ncs.example/v1 · ncs-llm-small. Entered by Alice.')
    expect(main).toContain('runs keep using claude-haiku-5-5')
    expect(main).toContain('You entered this address, so another Admin must confirm it.')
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

  it('lets a second Admin who did not ask confirm the address or say not now', () => {
    const html = render({ me: BOB, model: pendingBob })
    expect(buttonsIn(html)).toEqual(expect.arrayContaining(['Not now', 'Confirm address']))
  })

  it('is read only for an Operator or an Approver who is no Admin, who can’t confirm the address either', () => {
    const pending = { ...pendingBob.pending, you_can_decide: false, why_not: 'Only an Admin can confirm an address.' }
    const html = render({ me: CAROL, model: { ...pendingBob, you_can_change: false, pending } })
    expect(buttonsIn(html)).not.toContain('Confirm address')
    const main = text(html)
    expect(main).toContain(MODEL_READ_ONLY_WORDS)
    expect(main).toContain(ONLY_ADMINS_WORDS)
    expect(main).toContain('Only an Admin can confirm an address.')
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

describe('a waiting request for Ask by risk or Off', () => {
  const dot = (html: string, tab: string) => new RegExp(`aria-pressed="(?:true|false)">${tab}<span class="[^"]*dot[^"]*"`).test(html)
  const asked = (confirmationsBob.confirmations as ConfirmationOut[]).map((entry) => ({ ...entry, kind: 'approval' as const }))

  it('marks the Approval tab for an Admin who can decide it, and leaves People and Advanced unmarked', () => {
    for (const tab of ['people', 'approval', 'systems'] as const) {
      const html = render({ me: BOB, tab, confirmations: asked, systems: CALM, model: modelActive })
      expect(dot(html, 'Approval'), tab).toBe(true)
      expect(dot(html, 'People'), tab).toBe(false)
    }
  })

  it('leaves the Approval tab unmarked for a role change, which marks People', () => {
    const html = render({ me: BOB, tab: 'approval', confirmations: approverOnly(confirmationsBob), systems: CALM })
    expect(dot(html, 'Approval')).toBe(false)
    expect(dot(html, 'People')).toBe(true)
  })

  it('does not draw the request on People', () => {
    const html = render({ me: BOB, tab: 'people', confirmations: asked })
    expect(html).not.toContain('id="settings-approval"')
    expect(text(html)).not.toMatch(/Ask by risk|Always ask/)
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

  it('shows a pending Approver to the Admin who asked, who cannot confirm it', () => {
    const html = render({ tab: 'people', confirmations: approverOnly(confirmationsAlice) })
    const dave = rowOf(html, 'Dave')
    expect(text(dave)).toContain('Approver: waiting for a second Admin to confirm')
    expect(text(dave)).toContain('Asked by you, so a second Admin must confirm it.')
    expect(buttonsIn(dave)).toEqual([])
    expect(boxOf(dave, 'person-per_01JD4VE-approver')).toContain('checked=""')
    expect(boxOf(dave, 'person-per_01JD4VE-approver')).toContain('disabled=""')
  })

  it('shows the request to an Admin who did not ask, with Confirm and Not now', () => {
    const html = render({ me: BOB, tab: 'people', confirmations: approverOnly(confirmationsBob) })
    const dave = rowOf(html, 'Dave')
    expect(text(dave)).toContain('Approver: waiting for a second Admin to confirm')
    expect(buttonsIn(dave)).toEqual(['Not now to Dave as an Approver', 'Confirm Dave as an Approver'])
  })

  it('shows a new Admin waiting, and the Admin who asked can’t confirm it', () => {
    const html = render({ me: BOB, tab: 'people', confirmations: confirmationsBob.confirmations as ConfirmationOut[] })
    const carol = rowOf(html, 'Carol')
    expect(text(carol)).toContain('Admin: waiting for a second Admin to confirm')
    expect(text(carol)).toContain('Asked by you, so a second Admin must confirm it.')
    expect(buttonsIn(carol)).toEqual([])
    const forAlice = rowOf(render({ tab: 'people', confirmations: confirmationsAlice.confirmations as ConfirmationOut[] }), 'Carol')
    expect(buttonsIn(forAlice)).toEqual(['Not now to Carol as an Admin', 'Confirm Carol as an Admin'])
  })

  it('tells an Operator who is not an Admin that it waits for one', () => {
    const forCarol = approverOnly(confirmationsAlice).map((entry) => ({ ...entry, why_not: 'not_an_admin' as const }))
    const dave = rowOf(render({ me: CAROL, tab: 'people', confirmations: forCarol }), 'Dave')
    expect(text(dave)).toContain('Asked by Alice. Waiting for a second Admin to confirm.')
    expect(buttonsIn(dave)).toEqual([])
  })

  it('shows a confirmed Approver as an Approver, with nothing waiting', () => {
    const dave = rowOf(render({ tab: 'people', people: CONFIRMED }), 'Dave')
    expect(boxOf(dave, 'person-per_01JD4VE-approver')).toContain('checked=""')
    expect(boxOf(dave, 'person-per_01JD4VE-approver')).not.toContain('disabled')
    expect(text(dave)).not.toContain('waiting for a second Admin')
  })

  it('shows someone an Admin said not now to as not an Approver, with nothing waiting', () => {
    const dave = rowOf(render({ tab: 'people', people: NOT_NOW }), 'Dave')
    expect(boxOf(dave, 'person-per_01JD4VE-approver')).not.toContain('checked')
    expect(text(dave)).not.toContain('waiting for a second Admin')
  })

  it('lets an Admin add a person and tick roles', () => {
    const html = render({ tab: 'people' })
    const main = text(html)
    expect(main).toContain('Add a person')
    expect(html).toMatch(/<label for="add-email">Work email<\/label>/)
    expect(html).toMatch(/<label for="add-name">Name<\/label>/)
    const waiting = ['person-carol-admin', 'person-per_01JD4VE-approver'].map((id) => checkboxes(html).find((box) => box.includes(`id="${id}"`)))
    expect(checkboxes(html).filter((box) => box.includes('disabled') && !box.includes('-n8n'))).toEqual(waiting)
    expect(text(html)).toContain('The Approver and Admin roles start once a second Admin confirms them.')
    expect(buttonsIn(html)).toContain('Add')
  })

  it('is read-only for an Operator or an Approver who is not an Admin: each person’s roles in words, and no control they can’t use', () => {
    for (const me of [CAROL, ERIN]) {
      const html = render({ me, tab: 'people', people: CONFIRMED })
      expect(text(html)).toContain(ONLY_ADMINS_WORDS)
      expect(checkboxes(html)).toEqual([])
      expect(html).not.toMatch(/disabled=""|aria-disabled="true"/)
      expect(text(rowOf(html, 'Alice'))).toContain('Operator, Approver and Admin')
      expect(text(rowOf(html, 'Bob'))).toMatch(/Approver and Admin$/)
      expect(text(rowOf(html, 'Carol'))).toContain('Operator')
      expect(text(rowOf(html, 'Dave'))).toMatch(/Operator and Approver$/)
      expect(html).not.toContain('<form')
      expect(buttonsIn(html).filter((name) => !['Connections', 'People', 'Approval', 'Advanced'].includes(name))).toEqual([])
    }
  })

  it('keeps the rules for roles folded under one line', () => {
    const fold = render({ tab: 'people' }).match(/<details[^>]*><summary>Rules for roles<\/summary>.*?<\/details>/)?.[0] ?? ''
    expect(fold).not.toMatch(/<details[^>]* open/)
    expect(fold, 'plain text, with no decorative icon').not.toContain('<svg')
    expect(text(fold)).toContain('A new Approver or Admin, or a change to your own roles, needs a second Admin.')
    expect(text(fold)).toContain('At least 2 Approvers, 2 Admins and 1 Operator must stay.')
    expect(text(fold)).toContain('Only Operators can have n8n access. Becoming an Approver ends it.')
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

describe('n8n access on People and permissions', () => {
  const REASON = 'Only Operators can have n8n access, and Approvers never can.'
  const boxFor = (html: string, id: string) => boxOf(html, `person-${id}-n8n`)
  const CAROL_ID = 'carol'
  const withCarol = (carol: Partial<PersonOut>) => PEOPLE.map((person) => (person.id === CAROL_ID ? { ...(personN8n as PersonOut), ...carol } : person))

  it('lets an Admin tick it for an Operator who is not an Approver', () => {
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

  it('says the rule once for the list, not on each Approver’s row', () => {
    const html = render({ tab: 'people' })
    for (const name of ['Alice', 'Bob', 'Dave', 'Carol']) expect(text(rowOf(html, name)), name).not.toContain('can’t have n8n access')
    expect(text(html).split('Only Operators can have n8n access.').length - 1).toBe(1)
    const hidden = [...html.matchAll(/<span class="visually-hidden">([^<]*)<\/span>/g)].map((m) => m[1])
    expect(hidden, 'the role labels for a screen reader stay out of sight').toContain(' for Carol')
  })

  it('always lets an Admin end it, whatever else the person is waiting for', () => {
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
    const html = render({ me: ERIN, tab: 'people', people: withCarol({}) })
    expect(text(rowOf(html, 'Carol'))).toContain('Operator, n8n access')
    expect(checkboxes(html)).toEqual([])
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

  it('says under Act as that the password link is the chosen person’s own, as n8n’s sign-in stays theirs (ADR 0069, section 5)', () => {
    const acting: Me = { ...CAROL, real_person: { id: 'alice', display: 'Alice' } }
    const row = text(rowOf(render({ me: acting, tab: 'people', people: withCarol({ n8n_account: 'invited' }), myN8n: meN8nReady as MyN8nOut }), 'Carol'))
    expect(row).toContain('n8n: waiting for them to set a password')
    expect(row).toContain('Only Carol sees the link to set it, when Carol signs in. n8n’s sign-in stays Carol’s under Act as.')
    expect(row).not.toContain('waiting for you')
    expect(row).not.toContain('Set your n8n password')
  })

  it('puts that Act as line in an info note with its icon, so it is not missed where the link would be', () => {
    const acting: Me = { ...CAROL, real_person: { id: 'alice', display: 'Alice' } }
    const html = rowOf(render({ me: acting, tab: 'people', people: withCarol({ n8n_account: 'invited' }), myN8n: meN8nReady as MyN8nOut }), 'Carol')
    const note = html.match(/<div [^>]*data-acted-as-password[^>]*>[\s\S]*?Only Carol sees the link to set it/)?.[0] ?? ''
    expect(note, 'an info note').toMatch(/^<div [^>]*class="[^"]*_note_[^"]*_info_/)
    expect(note, 'with its icon first').toMatch(/^<div [^>]*><svg[^>]*aria-hidden="true"/)
  })

  it('never shows the link on another person’s row', () => {
    const html = render({ me: ALICE, tab: 'people', people: withCarol({ n8n_account: 'invited' }), myN8n: meN8nInvited as MyN8nOut })
    expect(html).not.toContain('Set your n8n password')
    expect(html).not.toContain('example-not-a-real-token')
  })
})

describe('the Settings tabs, in the taste pass', () => {
  it('show the Connections name as its heading, and show a heading for each section that shares a tab', () => {
    expect(render({ tab: 'systems' })).toMatch(/<h2 id="systems-heading">Systems<\/h2>/)
    for (const [tab, name] of [['people', 'People'], ['model', 'AI model'], ['defaults', 'Team defaults']] as const) {
      expect(render({ tab })).toMatch(new RegExp(`<h2[^>]*class="[^"]*sectionTitle[^"]*"[^>]*>${name}</h2>`))
    }
  })

  it('give every row the same four role slots, so the boxes line up', () => {
    const html = render({ tab: 'people' })
    for (const name of ['Alice', 'Carol']) expect(rowOf(html, name)).toMatch(/class="[^"]*roles[^"]*"/)
    expect(rowOf(html, 'Carol').match(/class="[^"]*roleSlot[^"]*"/g)).toHaveLength(4)
    expect(rowOf(html, 'Alice').match(/class="[^"]*roleSlot[^"]*"/g)).toHaveLength(4)
  })
})
