import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import confluence from '../../../../contracts/fixtures/settings/system.form.confluence.json'
import confluenceCloud from '../../../../contracts/fixtures/settings/system.saved.confluence-cloud.json'
import jira from '../../../../contracts/fixtures/settings/system.form.jira.json'
import pagerduty from '../../../../contracts/fixtures/settings/system.form.pagerduty.json'
import postgres from '../../../../contracts/fixtures/settings/system.form.postgres.json'
import asks from '../../../../contracts/fixtures/settings/system.saved.asks.json'
import sheets from '../../../../contracts/fixtures/settings/system.form.sheets.json'
import zendesk from '../../../../contracts/fixtures/settings/system.form.zendesk.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { MoveOut, SystemFormOut, SystemId } from '../../api/types'
import { type FormPhase, SystemForm, SystemFormView } from './SystemForm'
import { initialValues, startOf, TEST_SAVES_WORDS, UNTESTED_ASK_WORDS, type FieldValues } from './systems'

const ZEN = zendesk as SystemFormOut
const WAYS = confluence as SystemFormOut
const JIRA = jira as SystemFormOut
const SHEETS = sheets as SystemFormOut
const PG = postgres as SystemFormOut
const PD = pagerduty as SystemFormOut

const text = (html: string) =>
  html
    .replace(/<[^>]*>/g, ' ')
    .replaceAll('&#x27;', "'")
    .replace(/\s+/g, ' ')
    .replace(/ ([,.:])/g, '$1')
    .trim()
const buttonsIn = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((match) => text(match[1] ?? ''))

function draw(form: SystemFormOut, { values, phase = 'edit', problem = null, checked = null, found = null, moves = null, onBack }: { moves?: MoveOut | null; values?: FieldValues; phase?: FormPhase; problem?: string | null; checked?: string | null; found?: { address: string | null; account: string | null } | null; onBack?: () => void } = {}): string {
  const noop = () => undefined
  return renderToStaticMarkup(
    <SystemFormView form={form} values={values ?? initialValues(form.fields)} phase={phase} problem={problem} checked={checked} found={found} moves={moves} onChange={noop} onTest={noop} onDone={noop} onCancel={noop} onBack={onBack} firstField={null} />,
  )
}

const FILLED = { subdomain: 'codesparks', email: 'ops@codesparks.example', apiToken: 'k-123' }

describe('a system whose address decides how it connects', () => {
  const at = (address: string, more: FieldValues = {}) => ({ address, ...more })

  it('asks only for the address first', () => {
    const html = draw(WAYS)
    expect(text(html)).toContain('Where is your Confluence?')
    expect(text(html)).toContain('How it connects Fill in Web address first')
    expect(html).not.toContain('type="password"')
    expect(buttonsIn(html)).not.toContain('Test and save')
  })

  it('asks for a service account at atlassian.net, and for an access token anywhere else', () => {
    const cloud = draw(WAYS, { values: at('codesparks.atlassian.net') })
    for (const said of ['With a service account', 'An Atlassian admin makes one for the platform.', 'Tested against a stand-in, not yet a real Atlassian site.']) expect(text(cloud)).toContain(said)
    expect(cloud).toMatch(/<label[^>]*>Client secret/)
    expect(cloud).not.toMatch(/<label[^>]*>Access token/)
    expect(text(cloud)).toContain('Fill in Client ID first')

    const own = draw(WAYS, { values: at('https://wiki.codesparks.example') })
    expect(own).toMatch(/<label[^>]*>Access token/)
    expect(own).not.toMatch(/<label[^>]*>Client/)
  })

  it('asks when an access token ends with nothing picked, and for the day only when there is one', () => {
    const asked = at('https://wiki.codesparks.example', { accessToken: 'a-token' })
    const first = draw(WAYS, { values: asked })
    expect(text(first)).toContain('Fill in Token end date first')
    expect(first).toContain('<option value="" selected="">Pick one</option>')
    expect(first).not.toContain('type="date"')

    const day = draw(WAYS, { values: { ...asked, tokenEnds: 'day' } })
    expect(day).toContain('type="date"')
    expect(text(day)).toContain('Fill in Day it ends first')
    for (const said of [{ tokenEnds: 'never' }, { tokenEnds: 'unknown' }, { tokenEnds: 'day', tokenEndsOn: '2027-06-30' }]) {
      expect(buttonsIn(draw(WAYS, { values: { ...asked, ...said } }))).toContain('Test and save')
    }
  })

  it('offers the test once its own fields are filled in, and then says the site, the account and the access', () => {
    const values = at('codesparks.atlassian.net', { clientId: 'an-id', clientSecret: 'a-secret' })
    expect(buttonsIn(draw(WAYS, { values }))).toContain('Test and save')
    const { system } = confluenceCloud
    const passed = text(draw(WAYS, { values: { ...values, clientSecret: '' }, phase: 'pass', checked: system.state_words, found: system }))
    expect(passed).toContain('Site: https://codesparks.atlassian.net')
    expect(passed).toContain('Account: Workflow builder')
    expect(passed).toContain('Can read pages and spaces. Can’t change anything.')
  })
})

describe('Jira, at Atlassian or where the company hosts it', () => {
  it('asks for the address first, which picks an email and an API token or a personal access token', () => {
    expect(text(draw(JIRA))).toContain('Where is your Jira?')
    const cloud = draw(JIRA, { values: { domain: 'codesparks.atlassian.net' } })
    expect(cloud).toMatch(/<label[^>]*>API Token/)
    expect(cloud).not.toMatch(/<label[^>]*>Personal Access Token/)
    expect(text(cloud)).toContain('Fill in Email first')

    const own = draw(JIRA, { values: { domain: 'https://jira.codesparks.example' } })
    expect(own).toMatch(/<label[^>]*>Personal Access Token/)
    expect(own).not.toMatch(/<label[^>]*>(Email|API Token)/)
    for (const said of ['It needs Jira 8.14 or later. For Jira Cloud, use its atlassian.net address.', 'Tested against a stand-in, not yet a real Jira your company hosts.', 'Token end date']) expect(text(own)).toContain(said)
  })

  it('starts an update from the account it has, and never from a secret', () => {
    const ways = JIRA.ways.map((way) => ({ ...way, fields: way.fields.map((f) => (f.name === 'email' ? { ...f, default: 'ops@codesparks.example' } : f)) }))
    expect(startOf({ ...JIRA, ways })).toMatchObject({ email: 'ops@codesparks.example', apiToken: '', personalAccessToken: '' })
  })
})

describe('the system form, step 1', () => {
  it('says what to know about the key before anything is filled in, and nothing when there is none', () => {
    const note = 'Workflows read whatever this key can read, for anyone who builds them. Use a key that sees only what the team should read.'
    const withNote = text(draw({ ...ZEN, notes: [note] }))
    expect(withNote).toContain(note)
    expect(withNote.indexOf(note)).toBeLessThan(withNote.indexOf('Fill in what'))
    expect(text(draw(ZEN))).not.toContain('Workflows read whatever')
  })

  it('draws the platform’s own form for Confluence, with each line to know first and no word of n8n asking', () => {
    const html = draw(WAYS, { values: { address: 'https://wiki.codesparks.example' } })
    const notes = WAYS.ways[1]?.notes ?? []
    expect(text(html)).not.toContain('n8n says')
    for (const note of notes) expect(html).toContain(`<li>${note}</li>`)
    expect(notes).toHaveLength(4)
    expect(html).toMatch(/<label[^>]*>Web address/)
    expect(html.match(/type="password"/g)).toHaveLength(1)
  })

  it('asks for a Google service account’s email and key alone, with each line to know first, and hides the key', () => {
    const html = draw(SHEETS)
    expect(text(html)).toContain('Google Sheets needs 2 things.')
    expect([...html.matchAll(/<label[^>]*>([^<]+)/g)].map((m) => m[1])).toEqual(['Service account email', 'Private key'])
    expect(html).toMatch(/<input[^>]*type="password"/)
    expect(SHEETS.notes).toHaveLength(5)
    for (const note of SHEETS.notes) expect(html).toContain(`<li>${note}</li>`)
  })

  it('says what n8n says the system needs, and draws one box for each', () => {
    const html = draw(ZEN)
    expect(text(html)).toContain('Fill in what Zendesk needs')
    expect(text(html)).toContain('n8n says Zendesk needs 3 things.')
    for (const label of ['Subdomain', 'Email', 'API Token']) expect(html).toMatch(new RegExp(`<label[^>]*>${label}`))
  })

  it('marks a required field and gives each box a label a screen reader finds', () => {
    const html = draw(ZEN)
    expect(html.match(/aria-required="true"/g)).toHaveLength(3)
    for (const id of [...html.matchAll(/<label for="([^"]+)"/g)].map((m) => m[1])) expect(html).toContain(`id="${id}"`)
  })

  it('draws a secret as a password box that no browser fills, with the vault words, and never with a value', () => {
    const html = draw(ZEN, { values: FILLED })
    const key = /<input[^>]*type="password"[^>]*>/.exec(html)?.[0] ?? ''
    expect(key).toContain('autoComplete="new-password"')
    expect(text(html)).toContain('It goes straight to the platform’s vault. Nobody sees it again, not even you.')
    expect(text(html.replace(/<input[^>]*>/g, ''))).not.toContain('k-123')
  })

  it('starts a field from n8n’s default, as a number, a choice or text', () => {
    const html = draw(PG)
    expect(html).toMatch(/<input[^>]*type="number"[^>]*value="5432"/)
    expect(html).toMatch(/<option value="disable" selected="">Disable|<option selected="" value="disable">/)
    expect(html).not.toContain('localhost')
    expect(text(html)).toContain('n8n says Postgres needs 6 things.')
  })

  it('shows a way back to the list only when it was picked from one', () => {
    expect(buttonsIn(draw(ZEN))).not.toContain('Pick another system')
    expect(buttonsIn(draw(ZEN, { onBack: () => undefined }))).toContain('Pick another system')
  })
})

describe('the live workflows a change touches', () => {
  it('are named before anything is filled in, and nothing shows when there are none', () => {
    const html = text(draw(ZEN))
    expect(html).toContain('Live workflows that use Zendesk Ticket summary Weekly support summary With the same address and account, they use the new key.')
    expect(html.indexOf('Ticket summary')).toBeLessThan(html.indexOf('Fill in what'))
    expect(text(draw({ ...ZEN, used_by: ['Ticket summary'] }))).toContain('A live workflow uses Zendesk Ticket summary With the same address and account, it uses the new key.')
    expect(text(draw({ ...ZEN, used_by: [] }))).not.toContain('live workflow')
  })

  it('are named again when a tested key would pause them, with nothing saved until a yes', () => {
    const html = draw(ZEN, { values: FILLED, phase: 'asks', moves: asks.moves })
    expect(text(html)).toContain('Use svc-workflows at https://jira.codesparks.example instead of ops? This pauses a live workflow until it is deployed again: React release check')
    expect(buttonsIn(html)).toEqual(['Keep the old one', 'Use svc-workflows', 'Cancel'])
    expect(text(html)).not.toContain('It is Working')
    expect(html).toContain('disabled')
  })
})

describe('the system form, step 2', () => {
  it('says which field to fill in first until the required ones are filled, and offers no button yet', () => {
    const html = draw(ZEN)
    expect(text(html)).toContain('Fill in Subdomain first')
    expect(buttonsIn(html)).toEqual(['Cancel'])
    expect(text(draw(ZEN, { values: { ...FILLED, email: '' } }))).toContain('Fill in Email first')
  })

  it('offers Test and save once they are filled', () => {
    expect(buttonsIn(draw(ZEN, { values: FILLED }))).toEqual(['Test and save', 'Cancel'])
  })

  it('says it is asking while the test runs, and locks the boxes', () => {
    const html = draw(ZEN, { values: FILLED, phase: 'testing' })
    expect(text(html)).toContain('Asking Zendesk…')
    expect(html).toMatch(/<fieldset[^>]*disabled/)
    expect(buttonsIn(html)).toEqual(['Cancel'])
  })

  it('says the system answered and is Working only after a pass, then offers Done', () => {
    const html = draw(ZEN, { values: { ...FILLED, apiToken: '' }, phase: 'pass' })
    expect(text(html)).toContain('Zendesk answered. It is Working.')
    expect(buttonsIn(html)).toEqual(['Done'])
    expect(draw(ZEN, { values: FILLED })).not.toContain('answered')
  })

  it('shows the words n8n gave in a callout, and keeps the test button', () => {
    const html = draw(ZEN, { values: FILLED, problem: 'Zendesk didn’t accept it. n8n said: Couldn’t connect with these settings' })
    expect(html).toMatch(/role="alert"/)
    expect(text(html)).toContain('Zendesk didn’t accept it. n8n said: Couldn’t connect with these settings')
    expect(buttonsIn(html)).toEqual(['Test and save', 'Cancel'])
  })

  it('tests a system n8n cannot test as any other, then says what the check could not tell', () => {
    const checked = 'The check only reads, so it can’t say if this key may also make changes.'
    expect(buttonsIn(draw(PD, { values: { apiToken: 'k' } }))).toEqual(['Test and save', 'Cancel'])
    expect(text(draw(PD, { values: { apiToken: '' }, phase: 'pass', checked }))).toContain(`PagerDuty answered. It is Working. ${checked}`)
  })

  it('says the person can stop at any step, and never that nothing changes, since testing a key also saves it (F13)', () => {
    expect(text(draw(ZEN))).toContain('You can stop at any step. Nothing is saved until you press Test and save.')
    expect(text(draw(ZEN))).not.toContain('Nothing changes until the test passes')
  })

  it('says before the click that Test and save asks first about a key n8n has no test for (F13)', () => {
    expect(text(draw(ZEN, { values: FILLED }))).toContain(TEST_SAVES_WORDS)
  })

  it('asks before keeping a key nothing could test, with Save anyway last (F13)', () => {
    const html = draw(ZEN, { values: FILLED, phase: 'untested' })
    expect(text(html)).toContain(UNTESTED_ASK_WORDS)
    expect(buttonsIn(html)).toEqual(['Cancel', 'Save anyway'])
  })
})

function drawLoaded(system: SystemId, form: SystemFormOut | undefined): string {
  const session = createDevSession({ getItem: () => 'alice', setItem: () => undefined })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  if (form) queryClient.setQueryData(['system-form', session.cacheScope(), system], form)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <SystemForm system={system} onDone={() => undefined} onCancel={() => undefined} />
      </ApiProvider>
    </QueryClientProvider>,
  )
}

describe('the system form as a component', () => {
  it('draws the form from what n8n said, with nothing about Zendesk written into it', () => {
    expect(text(drawLoaded('zendesk', ZEN))).toContain('n8n says Zendesk needs 3 things.')
  })

  it('says it is asking n8n while the form loads', () => {
    expect(text(drawLoaded('zendesk', undefined))).toContain('Asking n8n what it needs')
  })
})
