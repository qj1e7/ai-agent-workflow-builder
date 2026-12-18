import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import systemsAlice from '../../../../contracts/fixtures/settings/systems.alice.json'
import systemsCarol from '../../../../contracts/fixtures/settings/systems.carol.json'
import confluenceSaved from '../../../../contracts/fixtures/settings/system.saved.confluence.json'
import sheetsSaved from '../../../../contracts/fixtures/settings/system.saved.sheets.json'
import teamsSaved from '../../../../contracts/fixtures/settings/system.saved.teams.json'
import zendeskForm from '../../../../contracts/fixtures/settings/system.form.zendesk.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { Me, SystemFormOut, SystemOut, SystemsView } from '../../api/types'
import { tokenEndWords } from './systems'
import { SystemCard, SystemsTab } from './SystemsTab'

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver', 'admin'], on_list: true }
const CAROL: Me = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true }
const ALICE_SYSTEMS = systemsAlice as SystemsView
const CAROL_SYSTEMS = systemsCarol as SystemsView
const withSystem = (id: string, change: Partial<SystemOut>): SystemsView => ({ ...ALICE_SYSTEMS, added: ALICE_SYSTEMS.added.map((s) => (s.system === id ? { ...s, ...change } : s)) })

function render({ me = ALICE, systems = ALICE_SYSTEMS, address = '/settings?tab=systems' }: { me?: Me; systems?: SystemsView; address?: string } = {}): string {
  const session = createDevSession({ getItem: () => me.id, setItem: () => undefined })
  const user = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', user], me)
  queryClient.setQueryData(['systems', user], systems)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={[address]}>
          <SystemsTab now={new Date('2026-12-03T03:00:00Z')} />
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
const buttonsIn = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((match) => text(match[1] ?? ''))

function renderOpenCard(system: SystemOut, form: SystemFormOut): string {
  const session = createDevSession({ getItem: () => 'alice', setItem: () => undefined })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['system-form', session.cacheScope(), system.system], form)
  const noop = () => undefined
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <SystemCard system={system} canChange now={new Date('2026-12-03T03:00:00Z')} open onOpen={noop} onClose={noop} onDone={noop} />
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const cardOf = (html: string, id: string) => new RegExp(`<article[^>]*data-system="${id}"[\\s\\S]*?</article>`).exec(html)?.[0] ?? ''
describe('the Systems tab', () => {
  it('puts Remove key last on a card for an Admin, and on no card for anyone else', () => {
    const card = cardOf(render({ systems: withSystem('jira', { from_settings: false }) }), 'jira')
    expect(buttonsIn(card).at(-1)).toBe('Remove key for Jira')
    expect(render({ me: CAROL, systems: CAROL_SYSTEMS })).not.toContain('Remove key')
  })

  it('says why a key from the platform’s settings can’t be removed, with no button', () => {
    const card = cardOf(render({ systems: withSystem('jira', { from_settings: true }) }), 'jira')
    expect(card).not.toContain('Remove key')
    expect(text(card)).toContain('Its key is set in the platform’s settings, so it can’t be removed here.')
  })

  it('says on Confluence’s card what only our Read block can do with it, and each line to know about its token', () => {
    const wiki = confluenceSaved.system as SystemOut
    const card = text(cardOf(render({ systems: { ...ALICE_SYSTEMS, added: [wiki] } }), 'confluence'))
    expect(card).toContain('Read Confluence pages')
    expect(card).toContain('None. Our Read block only reads.')
    expect(wiki.notes).toHaveLength(4)
    for (const note of wiki.notes) expect(card).toContain(note)
  })

  it.each([
    ['day', '2027-06-30', false, 'The token ends on Wed 30 Jun 2027.'],
    ['day', '2026-12-14', true, 'The token ends on Mon 14 Dec. Add a new one before then.'],
    ['day', '2026-12-03', true, 'The token ends today. Add a new one now.'],
    ['day', '2026-12-01', true, 'The token’s end date was Tue 1 Dec. Add a new one now.'],
    ['never', null, false, 'The token has no end date.'],
    ['unknown', null, false, 'Nobody said when the token ends, so no warning comes first.'],
  ] as const)('says when a token ends as an Admin gave it, and warns when it is soon: %s %s', (key_ends, key_ends_on, key_ends_soon, words) => {
    const wiki = { ...(confluenceSaved.system as SystemOut), key_ends, key_ends_on, key_ends_soon }
    const card = cardOf(render({ systems: { ...ALICE_SYSTEMS, added: [wiki] } }), 'confluence')
    expect(text(card)).toContain(words)
    expect(card.includes('callout')).toBe(key_ends_soon)
  })

  it('says the app’s secret ends where that is what ends, and not a token', () => {
    const teams = { ...(teamsSaved.system as SystemOut), key_ends_on: '2026-12-14', key_ends_soon: true }
    expect(tokenEndWords(teams, new Date('2026-12-03T03:00:00Z'))).toBe('The app’s secret ends on Mon 14 Dec. Add a new one before then.')
  })

  it('warns of each company certificate that ends, and shows nothing while none does', () => {
    const warning = 'The company certificate CN=NCS Root ends on 1 Jan 2027.'
    expect(text(render({ systems: { ...ALICE_SYSTEMS, certificate_warnings: [warning] } }))).toContain(warning)
    expect(text(render({ systems: ALICE_SYSTEMS }))).not.toContain('company certificate')
  })

  it('says on Google Sheets’ card which account it signs in as, and each line to know about its key', () => {
    const sheets = sheetsSaved.system as SystemOut
    const card = text(cardOf(render({ systems: { ...ALICE_SYSTEMS, added: [sheets] } }), 'sheets'))
    expect(card).toContain('workflows@codesparks-made-up.iam.gserviceaccount.com')
    expect(card).toContain('Reads rows in Google Sheets')
    expect(sheets.notes).toHaveLength(5)
    for (const note of sheets.notes) expect(card).toContain(note)
  })

  const html = render({ systems: ALICE_SYSTEMS })
  const UNTESTED = render({ systems: withSystem('pagerduty', { state: 'not_tested', state_words: null, tested_at: null }) })

  it('opens first and shows each added system, and not the ones that are only offered', () => {
    expect(['jira', 'slack', 'zendesk', 'pagerduty'].map((id) => cardOf(html, id) !== '')).toEqual([true, true, true, true])
    expect(cardOf(html, 'gitlab')).toBe('')
  })

  it('says one word for each state, from the same words on the card as in the count', () => {
    expect(text(cardOf(html, 'jira'))).toContain('Working')
    expect(text(cardOf(UNTESTED, 'pagerduty'))).toContain('Not tested')
    expect(text(cardOf(render({ systems: withSystem('zendesk', { state: 'not_working', state_words: 'Zendesk didn’t accept it.' }) }), 'zendesk'))).toContain('Not working')
    expect(text(html)).toContain('4 of 4 working.')
    expect(text(UNTESTED)).toContain('3 of 4 working.')
  })

  it('says where each key points and who it signs in as', () => {
    expect(text(cardOf(html, 'jira'))).toContain('https://codesparks.atlassian.net · workflows@codesparks.example')
    expect(text(cardOf(html, 'slack'))).toContain('https://slack.com/api')
  })

  it('says who added a system and when, who updated it, and that the platform’s own were there from the start', () => {
    expect(text(cardOf(html, 'zendesk'))).toContain('Added by Alice, today 10:02.')
    expect(text(cardOf(html, 'jira'))).toContain('Added when the platform was set up. Updated by Carol, today 10:07.')
    expect(text(cardOf(html, 'slack'))).not.toContain('Updated by')
  })

  it('lists what workflows can read and change, and says Nothing yet where there is nothing', () => {
    const jira = text(cardOf(render({ systems: { ...ALICE_SYSTEMS, approved_changes: null } }), 'jira'))
    expect(jira).toContain('Reads Reads Jira issues')
    expect(jira).toContain('Changes Nothing yet')
    expect(text(cardOf(html, 'slack'))).toContain('Reads Nothing yet Changes Posts a message in Slack')
  })

  it('shows where approved changes are written, right after Jira, read only and with no state of its own', () => {
    const card = cardOf(html, 'approved_changes')
    expect(text(card)).toContain('Jira, for approved changes https://codesparks.atlassian.net · changes@codesparks.example Set in the platform’s settings, not here.')
    expect(text(card)).toContain('The account our Make the approved changes block writes with.')
    expect(text(card)).toContain('Changes Create a Jira ticket')
    expect(buttonsIn(card)).toEqual([])
    expect(card).not.toMatch(/data-tone=/)
    expect(html.indexOf('data-system="approved_changes"')).toBeGreaterThan(html.indexOf('data-system="jira"'))
    expect(html.indexOf('data-system="approved_changes"')).toBeLessThan(html.indexOf('data-system="slack"'))
    expect(text(cardOf(render({ me: CAROL, systems: CAROL_SYSTEMS }), 'approved_changes'))).toContain('Changes Create a Jira ticket')
  })

  it('says on Jira’s card that its key changes nothing, and where approved changes go instead', () => {
    expect(text(cardOf(html, 'jira'))).toContain('Changes None with this key. See Jira, for approved changes.')
    expect(text(cardOf(html, 'zendesk'))).not.toContain('None with this key')
  })

  it('gives a system that does not work an amber callout with n8n’s words and a Fix button, never a plain card', () => {
    const broken = render({ systems: withSystem('zendesk', { state: 'not_working', state_words: 'Zendesk didn’t accept it. n8n said: Couldn’t connect with these settings' }) })
    const card = cardOf(broken, 'zendesk')
    expect(text(card)).toContain('Zendesk didn’t accept it. n8n said: Couldn’t connect with these settings')
    expect(card).toMatch(/data-tone="bad"/)
    expect(buttonsIn(card)).toEqual(['Check now for Zendesk', 'Fix Zendesk', 'Remove key for Zendesk'])
    expect(text(html)).not.toContain('Fix Zendesk')
  })

  it('says on Jira’s card that workflows read whatever its key can read, and still offers Update', () => {
    const note = 'Workflows read whatever this key can read, for anyone who builds them. Use a key that sees only what the team should read.'
    const card = cardOf(render({ systems: withSystem('jira', { notes: [note] }) }), 'jira')
    expect(text(card)).toContain(note)
    expect(buttonsIn(card)).toEqual(['Check now for Jira', 'Update Jira'])
    expect(text(cardOf(html, 'zendesk'))).not.toContain('Workflows read whatever')
  })

  it('says what to know about Jira’s key once while its Update form is open', () => {
    const note = 'Workflows read whatever this key can read, for anyone who builds them. Use a key that sees only what the team should read.'
    const jira = { ...(ALICE_SYSTEMS.added.find((s) => s.system === 'jira') as SystemOut), notes: [note] }
    const html = renderOpenCard(jira, { ...(zendeskForm as SystemFormOut), system: 'jira', name: 'Jira', notes: [note] })
    expect(text(html)).toContain('Fill in what Jira needs')
    expect(text(html).split(note)).toHaveLength(2)
  })

  it('never says Working for a system nothing could test', () => {
    const pagerduty = cardOf(UNTESTED, 'pagerduty')
    expect(text(pagerduty)).not.toMatch(/Working|answered/)
    expect(pagerduty).toMatch(/data-tone="off"/)
  })

  it('says on a working card what its check could not tell, as plain text and not as a problem', () => {
    const card = cardOf(html, 'pagerduty')
    expect(text(card)).toContain('Working')
    expect(text(card)).toContain('The check only reads, so it can’t say if this key may also make changes.')
    expect(card).not.toMatch(/callout/)
    expect(buttonsIn(card)).toEqual(['Check now for PagerDuty', 'Update PagerDuty', 'Remove key for PagerDuty'])
  })

  it('offers an Admin Add a system, Check now and Update on each card, and says who can change what', () => {
    expect(buttonsIn(html)).toContain('Add a system')
    expect(buttonsIn(html).filter((b) => b.startsWith('Check now'))).toEqual(['Check now for Jira', 'Check now for Slack', 'Check now for Zendesk', 'Check now for PagerDuty'])
    expect(buttonsIn(html).filter((b) => b.startsWith('Update'))).toEqual(['Update Jira', 'Update Slack', 'Update Zendesk', 'Update PagerDuty'])
    expect(text(html)).toContain('Any Admin can add, update, fix or remove a system. Nobody sees a key after it is saved.')
  })

  it('is read only for an Operator who is not an Admin, with no Check now, since a check calls out to the system', () => {
    const forCarol = render({ me: CAROL, systems: CAROL_SYSTEMS })
    expect(buttonsIn(forCarol)).toEqual([])
    expect(text(forCarol)).toContain('Everyone can see if a system works. Admins add, update, fix and remove them.')
    expect(forCarol).not.toMatch(/disabled=""|aria-disabled="true"/)
    expect(forCarol).not.toContain('<input')
  })

  it('counts from the same states the pills show, with one dot for each system', () => {
    expect([...UNTESTED.matchAll(/<i data-tone="([^"]*)"/g)].map((m) => m[1])).toEqual(['ok', 'ok', 'ok', 'off'])
    expect(text(html)).toContain('A check only reads, so it never changes anything.')
  })

  it('opens the picker when the address says add=1 and the viewer is an Operator, and not for anyone else', () => {
    const picker = render({ systems: ALICE_SYSTEMS, address: '/settings?tab=systems&add=1' })
    expect(text(picker)).toContain('Pick the one you want workflows to use. n8n tells us what it needs.')
    expect(buttonsIn(picker)).not.toContain('Add a system')
    expect(text(render({ me: CAROL, systems: CAROL_SYSTEMS, address: '/settings?tab=systems&add=1' }))).not.toContain('Pick the one you want')
  })

  it('lists every offered system in the picker: pickable ones as buttons, added ones as Added, ones n8n needs something for with the reason', () => {
    const picker = render({ systems: ALICE_SYSTEMS, address: '/settings?tab=systems&add=1' })
    const list = /<ul[^>]*aria-label="Systems n8n can connect to"[\s\S]*?<\/ul>/.exec(picker)?.[0] ?? ''
    expect(buttonsIn(list)).toContain('GitLab')
    expect(buttonsIn(list)).toContain('Microsoft Teams')
    expect(buttonsIn(list)).not.toContain('Jira')
    expect(text(list)).toContain('Jira Added')
    expect(text(list), 'one that can’t be added waits below the grid, so its long reason never stretches a row').not.toContain('Salesforce')
    const later = /<ul[^>]*aria-label="Systems that can’t be added yet"[\s\S]*?<\/ul>/.exec(picker)?.[0] ?? ''
    expect(text(later)).toContain("Salesforce: Needs setup. Signing in to Salesforce needs an app the platform doesn’t have yet.")
    expect(buttonsIn(later)).toEqual([])
    expect(list).not.toMatch(/disabled=""|aria-disabled="true"/)
  })

  /** Walk of 18 Dec: Systems said "1 of 1 working" and listed only Jira, though live workflows read GitHub. */
  it('says GitHub is read with no key when it isn’t added, and nothing when it is', () => {
    const githubLine = 'GitHub isn’t listed because workflows read public GitHub repositories with no key. Add it to read private ones.'
    expect(text(render({ systems: ALICE_SYSTEMS }))).toContain(githubLine)
    const github = { ...ALICE_SYSTEMS.added[0]!, system: 'github' as const, name: 'GitHub' }
    expect(text(render({ systems: { ...ALICE_SYSTEMS, added: [...ALICE_SYSTEMS.added, github] } }))).not.toContain(githubLine)
  })
})
