import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import liveUseCase from '../../../contracts/fixtures/builder/use-case.turned-on.json'
import aliceHome from '../../../contracts/fixtures/builder/home.alice.json'
import bobHome from '../../../contracts/fixtures/builder/home.bob.json'
import capabilities from '../../../contracts/fixtures/planner/capabilities.json'
import { App } from '../App'
import { ApiError } from '../api/client'
import { ApiProvider } from '../api/context'
import { keys } from '../api/queries'
import { TicketLinksProvider } from '../api/ticketLinks'
import { createDevSession, SIGNED_IN, type Session } from '../api/session'
import type { DraftedItemView, HomeOut, Me, RunView, UseCaseView, WatchlistView } from '../api/types'
import drafted from '../../../contracts/fixtures/builder/drafted.list.json'
import { fromPage } from '../ui/fromList'
import { whatItCanDoPath } from '../screens/agents/agents'
import { approvalNeedsOf, approvalsTotal, needsOf, needsTotal } from '../screens/home/home'
import { focusMovedOutside } from './PersonChip'
import { TEAMS_TITLE } from './TeamsPanel'
import { oldAgentsDestination, oldExplainDestination, oldDeployApprovalDestination, PAGES, railCountFor, railCurrent, railNameFor, RAIL_PAGE_IDS, softwareDestination } from './routes'

const ORIGIN = 'http://portal.test'
const MORNING = new Date('2026-10-29T03:00:00Z')

const ALICE: Me = { id: '0a11ce00-0000-4000-8000-000000000001', display: 'Alice', roles: ['operator', 'approver'] }
const BOB: Me = { id: '0b0b0000-0000-4000-8000-000000000002', display: 'Bob', roles: ['approver'] }

const oidcSession: Session = {
  kind: 'oidc',
  cacheScope: () => 'subject-1',
  status: () => SIGNED_IN,
  subscribe: () => () => undefined,
  credentials: () => Promise.resolve({}),
  refusedByPlatform: () => undefined,
  signIn: () => Promise.resolve(),
  signOut: () => Promise.resolve(),
}

interface Setup {
  readonly path?: string
  readonly me?: Me
  readonly meError?: Error
  readonly oidc?: boolean
  readonly browseUrl?: string | null
  readonly home?: HomeOut
  readonly watchlist?: WatchlistView
  readonly now?: Date
  readonly approvalReady?: boolean
  readonly state?: unknown
  readonly runs?: readonly RunView[]
  readonly drafted?: readonly DraftedItemView[]
  readonly useCases?: readonly UseCaseView[]
}

function render({ path = '/', me = ALICE, meError, oidc = false, browseUrl = null, home, watchlist, now = MORNING, approvalReady = false, state, runs, drafted, useCases }: Setup = {}): string {
  const session = oidc ? oidcSession : createDevSession(null)
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  const key = ['me', session.cacheScope()]
  if (meError === undefined) queryClient.setQueryData(key, me)
  else queryClient.getQueryCache().build(queryClient, { queryKey: key }).setState({ status: 'error', error: meError, fetchStatus: 'idle' })
  if (approvalReady) {
    const ready = capabilities.capabilities.map((capability) => (capability.id === 'approval.switch' ? { ...capability, state: 'ready' } : capability))
    queryClient.setQueryData(['capabilities', session.cacheScope()], { ...capabilities, capabilities: ready })
  }
  if (home) queryClient.setQueryData(['home', session.cacheScope()], home)
  if (useCases) queryClient.setQueryData(['use-cases', session.cacheScope()], useCases)
  if (runs) queryClient.setQueryData(keys.runs(session.cacheScope()), runs)
  // Activity reads the newest page of 50 from the platform, with a cursor when older runs are left.
  if (runs) queryClient.setQueryData(keys.runsPage(session.cacheScope(), 50), { runs: runs.slice(0, 50), next: runs.length > 50 ? 'older' : null })
  if (drafted) queryClient.setQueryData(['drafted', session.cacheScope(), 'list', null], drafted)
  if (watchlist) queryClient.setQueryData(['watchlist', session.cacheScope()], watchlist)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin={ORIGIN}>
        <TicketLinksProvider config={{ jiraBrowseUrl: browseUrl }}>
          <MemoryRouter initialEntries={[{ pathname: path.split('?')[0] ?? path, search: path.includes('?') ? `?${path.split('?')[1] ?? ''}` : '', state }]}>
            <App now={() => now} />
          </MemoryRouter>
        </TicketLinksProvider>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const headings = (html: string) => [...html.matchAll(/<h1\b[^>]*>(.*?)<\/h1>/g)].map((match) => text(match[1] ?? ''))
const mainOf = (html: string) => /<main\b[\s\S]*<\/main>/.exec(html)?.[0] ?? ''
const railOf = (html: string) => /<nav\b[^>]*aria-label="Browse"[\s\S]*?<\/nav>/.exec(html)?.[0] ?? ''
const footOf = (html: string) => /<div class="[^"]*foot[^"]*">[\s\S]*?<\/nav>/.exec(railOf(html))?.[0] ?? ''

function currentLinks(html: string): string[] {
  return [...html.matchAll(/<a\b[^>]*>/g)]
    .map((match) => match[0])
    .filter((tag) => tag.includes('aria-current="page"'))
    .map((tag) => /href="([^"]*)"/.exec(tag)?.[1] ?? '')
}

/** The pages the rail leads to, which sit above its foot. */
function railLabels(html: string): string[] {
  const items = /<ul\b[^>]*>([\s\S]*?)<\/ul>/.exec(railOf(html))?.[1] ?? ''
  return [...items.matchAll(/<a\b[^>]*>([\s\S]*?)<\/a>/g)].map((match) => text(match[1] ?? ''))
}

const DRAWN_AT_ONCE = RAIL_PAGE_IDS

describe('the rail', () => {
  it('reads Home, Workflows, Activity and Approvals for an Operator, with no Watchlist of its own and no Agent library', () => {
    const html = render()
    expect(railLabels(html)).toEqual(['Home', 'Workflows', 'Activity', 'Approvals'])
    expect(html).not.toContain('href="/agents"')
    expect(html).toContain('<header')
  })

  it('has the same four items for an Approver who is not an Operator', () => {
    const html = render({ me: BOB })
    expect(railLabels(html)).toEqual(['Home', 'Workflows', 'Activity', 'Approvals'])
    expect(html).not.toContain('href="/new"')
    expect(html).not.toContain('href="/agents"')
  })

  it('is one nav, with no second tab bar', () => {
    const navs = [...render().matchAll(/<nav\b[^>]*aria-label="Browse"/g)]
    expect(navs).toHaveLength(1)
  })

  it('sends an old /new address, a saved draft’s old link and the old done page to Home, never to a blank page', () => {
    for (const path of ['/new', '/new?draft=drf-1', '/new/done/uc_1']) {
      const html = render({ path })
      expect(html, path).toContain('<main')
      expect(text(mainOf(html)), path).not.toContain('Page not found')
    }
  })

  it('sends an old Explain address to the workflow’s page, which EXPLAIN-gone follows in the browser', () => {
    expect(oldExplainDestination('uc_1')).toBe('/workflows/uc_1')
    expect(oldExplainDestination('uc a')).toBe('/workflows/uc%20a')
  })

  it('sends a set-up approval’s old address to the same approval as a deploy approval', () => {
    expect(oldDeployApprovalDestination('apr_01A')).toBe('/deploy-approvals/apr_01A')
    expect(oldDeployApprovalDestination('apr a')).toBe('/deploy-approvals/apr%20a')
  })

  it('sends the old Agent library address to What it can do for an Operator, keeping the agent and the tab, and Home for anyone else', () => {
    expect(oldAgentsDestination(true, null, null)).toBe('/what-it-can-do')
    expect(oldAgentsDestination(true, 'crd_version_checker', null)).toBe(whatItCanDoPath({ show: 'agents', agent: 'crd_version_checker' }))
    expect(oldAgentsDestination(true, 'planner', 'agents')).toBe('/what-it-can-do?show=agents&agent=planner')
    expect(oldAgentsDestination(true, null, 'tools')).toBe('/what-it-can-do?show=tools')
    expect(oldAgentsDestination(false, 'planner', 'agents')).toBe('/')
    expect(render({ path: '/agents/planner' })).toContain('<main')
  })

  it.each(DRAWN_AT_ONCE)('%s links to its path, and at that path shows its own heading with the item marked current', (id) => {
    const { path, railLabel } = PAGES[id]
    const html = render({ path, home: ALICE_HOME })
    expect(html).toContain(`href="${path}"`)
    const heading = headings(html)
    expect(heading).toHaveLength(1)
    expect(heading[0]).toBe(id === 'home' ? 'What can I help you with today?' : railLabel)
    expect(new Set(currentLinks(html))).toEqual(new Set([path]))
  })

  it('keeps Home current only at Home, and an item current on the addresses under it', () => {
    expect(currentLinks(render({ path: '/' }))).toEqual(['/'])
    expect(currentLinks(render({ path: '/workflows/uc_01JB7' }))).toEqual(['/workflows'])
  })

  it('marks Activity current on a run page and Approvals on an approval page, whichever workflow the run is', () => {
    expect(currentLinks(render({ path: '/runs/run_01JB8' }))).toEqual(['/activity'])
    expect(currentLinks(render({ path: '/approvals/apr_01JB8' }))).toEqual(['/approvals'])
    expect(railCurrent('/runs/run_01JB8')).toBe('activity')
    expect(railCurrent('/workflows')).toBe('workflows')
    expect(railCurrent('/settings')).toBeNull()
  })

  it('sends /software and any address under it to the watchlist’s workflow page, or to Workflows when there is none', () => {
    expect(softwareDestination('/software', 'uc_wl')).toBe('/workflows/uc_wl')
    expect(softwareDestination('/software/', 'uc_wl')).toBe('/workflows/uc_wl')
    expect(softwareDestination('/software/sw_1', 'uc_wl')).toBe('/workflows/uc_wl?software=sw_1')
    expect(softwareDestination('/software/a%20b', 'uc_wl')).toBe('/workflows/uc_wl?software=a+b')
    expect(softwareDestination('/software', 'uc_wl', '?row=sw_2')).toBe('/workflows/uc_wl?software=sw_2')
    expect(softwareDestination('/software', 'uc_wl', '?view=n8n')).toBe('/workflows/uc_wl?view=n8n')
    expect(softwareDestination('/software', null)).toBe('/workflows')
    expect(softwareDestination('/software/sw_1', null)).toBe('/workflows')
  })

  it('marks nothing current for a path the rail does not name', () => {
    expect(currentLinks(render({ path: '/nowhere' }))).toEqual([])
  })
})

const ALICE_HOME = aliceHome as HomeOut
const BOB_HOME: HomeOut = { ...(bobHome as HomeOut), deploy_approvals: [] }
const plain = (html: string) => html.replace(/<[^>]*>/g, '')
const linkNames = (html: string) => {
  const items = /<ul\b[^>]*>([\s\S]*?)<\/ul>/.exec(railOf(html))?.[1] ?? ''
  return [...items.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/g)].map((match) => /aria-label="([^"]*)"/.exec(match[1] ?? '')?.[1] ?? plain(match[2] ?? ''))
}


describe('Recent workflows in the rail', () => {
  const live = { ...(liveUseCase as UseCaseView), use_case_id: 'uc_live', name: 'Release check', last_run: null }
  const paused = { ...live, use_case_id: 'uc_paused', name: 'Old check', state: 'paused' as const }
  const recentOf = (html: string) => /<section\b[^>]*aria-labelledby="rail-recent"[\s\S]*?<\/section>/.exec(railOf(html))?.[0] ?? ''

  it('lists each live workflow under the main items, as a link to its page', () => {
    const html = render({ useCases: [live, paused] })
    const recent = recentOf(html)
    expect(text(recent)).toBe('Recent workflows Release check')
    expect(recent).toContain('href="/workflows/uc_live"')
    expect(recent).not.toContain('uc_paused')
    expect(railLabels(html)).toEqual(['Home', 'Workflows', 'Activity', 'Approvals'])
  })

  it('marks the one whose page the person is on', () => {
    expect(recentOf(render({ path: '/workflows/uc_live', useCases: [live] }))).toContain('aria-current="page"')
    expect(recentOf(render({ path: '/workflows', useCases: [live] }))).not.toContain('aria-current')
  })

  it('leaves only that one saying it is the page, with Workflows marked as the place it is under', () => {
    const html = render({ path: '/workflows/uc_live', useCases: [live] })
    expect(currentLinks(html)).toEqual(['/workflows/uc_live'])
    expect(railOf(html)).toMatch(/<a\b[^>]*href="\/workflows"[^>]*aria-current="true"|<a\b[^>]*aria-current="true"[^>]*href="\/workflows"/)
  })

  it('shows no heading when nothing is live', () => {
    expect(recentOf(render({ useCases: [paused] }))).toBe('')
    expect(railOf(render({ useCases: [] }))).not.toContain('Recent workflows')
  })
})

describe('the rail’s counts', () => {
  const needs = needsTotal(ALICE_HOME)

  it('are Home’s Needs you count and Approvals’ count in the links’ names, and no other link has one (ADR 0081)', () => {
    const html = render({ home: ALICE_HOME })
    expect(linkNames(html)).toEqual([`Home, ${String(needs)} things need you`, 'Workflows', 'Activity', 'Approvals'])
  })

  it('keep Home’s count grey, as Direction B draws it, and leave Workflows without one', () => {
    const html = railOf(render({ home: ALICE_HOME }))
    expect(html).not.toContain('data-tone="alert"')
    expect(/<a\b[^>]*aria-label="Home, [^"]*"[\s\S]*?<span class="[^"]*count[^"]*"[^>]*>\d+<\/span>[\s\S]*?<\/a>/.test(html)).toBe(true)
  })

  it('are the same numbers an Approver who is not an Operator reads on their Home', () => {
    const html = render({ me: BOB, home: BOB_HOME })
    expect(linkNames(html)).toEqual([`Home, ${String(needsTotal(BOB_HOME))} things need you`, 'Workflows', 'Activity', railNameFor('approvals', approvalsTotal(BOB_HOME)) ?? 'Approvals'])
  })

  it('start the link’s name with its visible label, and show the number once', () => {
    const html = render({ home: ALICE_HOME })
    expect(html.match(/<a\b[^>]*aria-label="Home, \d+ things? needs? you"/g)).toHaveLength(1)
    expect(plain(railOf(html))).not.toMatch(/Workflows\d/)
  })

  it('show nothing for none, or before the numbers have loaded', () => {
    expect(linkNames(render())).toEqual(['Home', 'Workflows', 'Activity', 'Approvals'])
  })

  it('leave a calm Home with no count', () => {
    const calm: HomeOut = { ...ALICE_HOME, approvals_total: 0, confirmations: [], deploy_approvals: [], stopped_total: 0, fixes: [], declined_total: 0, questions_for_me_total: 0, connections: [], addresses: [], replied: [] }
    expect(needsTotal(calm)).toBe(0)
    const html = railOf(render({ home: calm }))
    expect(html).not.toContain('data-tone="alert"')
    expect(linkNames(render({ home: calm }))[0]).toBe('Home')
  })

  it('follow one rule for every item: Home has Needs you and Approvals has what waits for the person', () => {
    expect(railCountFor('home', { needs: 3, approvals: 2 })).toBe(3)
    expect(railCountFor('home', { needs: 0 })).toBeNull()
    expect(railCountFor('approvals', { needs: 3, approvals: 2 })).toBe(2)
    expect(railCountFor('approvals', { needs: 3, approvals: 0 })).toBeNull()
    expect(railCountFor('approvals', { needs: 3 })).toBeNull()
    expect(railCountFor('workflows', { needs: 3, approvals: 2 })).toBeNull()
    expect(railCountFor('activity', { needs: 3, approvals: 2 })).toBeNull()
    expect(railNameFor('home', 1)).toBe('Home, 1 thing needs you')
    expect(railNameFor('approvals', 1)).toBe('Approvals, 1 thing waits for you')
    expect(railNameFor('approvals', 4)).toBe('Approvals, 4 things wait for you')
    expect(railNameFor('workflows', 4)).toBeUndefined()
    expect(railNameFor('home', null)).toBeUndefined()
  })

  it('draw Approvals’ count in the amber style, and read it from the same list as Needs you', () => {
    expect(approvalsTotal(ALICE_HOME)).toBe(0)
    const home = { ...BOB_HOME, deploy_approvals: (bobHome as HomeOut).deploy_approvals }
    for (const one of [BOB_HOME, home]) {
      expect(approvalsTotal(one)).toBeGreaterThan(0)
      const html = railOf(render({ home: one, me: BOB }))
      expect(/<a\b[^>]*aria-label="Approvals, [^"]*"[\s\S]*?data-tone="wait"[\s\S]*?<\/a>/.test(html)).toBe(true)
      expect(approvalNeedsOf(one).total).toBe(approvalsTotal(one))
      expect(approvalNeedsOf(one).shown).toHaveLength(needsOf(one).shown.filter((need) => ['approval', 'deploy', 'confirmation'].includes(need.kind)).length)
      expect(approvalNeedsOf(one).shown.length).toBe(approvalsTotal(one))
    }
  })
})

describe('Settings at the rail’s foot', () => {
  it('is a link to /settings and, there, shows the Settings heading with the link marked current', () => {
    const html = render()
    expect(footOf(html)).toMatch(/<a\b[^>]*href="\/settings"[^>]*>/)
    const settings = render({ path: '/settings' })
    expect(headings(settings)).toEqual(['Settings'])
    expect(currentLinks(settings)).toEqual(['/settings'])
  })

  it('opens for an Approver who is not an Operator', () => {
    expect(headings(render({ path: '/settings', me: BOB }))).toEqual(['Settings'])
  })
})

describe('an unknown path', () => {
  it('says Page not found and offers Home', () => {
    const html = render({ path: '/nowhere/abc' })
    expect(headings(html)).toEqual(['Page not found'])
    expect(mainOf(html)).toMatch(/<a\b[^>]*href="\/"[^>]*>Go to Home<\/a>/)
  })
})

describe('a run or an approval link', () => {
  it.each(['/runs/run_01JB8', '/approvals/apr_01JB8'])('%s opens the run page, which loads on demand', (path) => {
    const html = render({ path })
    expect(headings(html)).toEqual([])
    expect(text(mainOf(html))).toBe('Loading')
    expect(currentLinks(html)).toEqual([path.startsWith('/runs') ? '/activity' : '/approvals'])
  })
})

describe('the pages', () => {
  it('give every heading a tabindex so focus can move to it', () => {
    for (const path of [...DRAWN_AT_ONCE.map((id) => PAGES[id].path), '/settings', '/nowhere']) {
      const tags = [...render({ path, home: ALICE_HOME }).matchAll(/<h1\b[^>]*>/g)]
      expect(tags.length, path).toBeGreaterThan(0)
      expect(tags.every((tag) => tag[0].includes('tabindex="-1"')), path).toBe(true)
    }
  })

  it('open Home with the greeting in Singapore time, as a line above the heading', () => {
    const main = text(mainOf(render({ home: ALICE_HOME })))
    expect(main).toContain('Good morning, Alice What can I help you with today?')
  })

  it('greet Alice and give Home’s times in the team time zone /api/v1/me names', () => {
    const evening = new Date('2026-10-28T20:00:00Z')
    const london = text(mainOf(render({ home: ALICE_HOME, me: { ...ALICE, time_zone: 'Europe/London' }, now: evening })))
    expect(london).toContain('Good evening, Alice')
    expect(london).toContain('Software watchlist stopped Wed 4 Nov at 2:14')
    const singapore = text(mainOf(render({ home: ALICE_HOME, now: evening })))
    expect(singapore, 'an answer that names no zone is Singapore’s').toContain('Good morning, Alice')
    expect(singapore).toContain('Software watchlist stopped Wed 4 Nov at 10:14')
  })

  it('never use the retired names', () => {
    for (const path of ['/', '/workflows', '/software', '/settings', '/what-it-can-do', '/nowhere']) {
      expect(text(render({ path })), path).not.toMatch(/room lead|release checker|use case/i)
    }
  })
})

describe('the person', () => {
  it('shows the signed-in person beside their initial, their name over their roles, and names the button “Name, Role”', () => {
    const header = railOf(render())
    expect(header).toMatch(/aria-label="Alice, Operator and Approver"/)
    expect(text(header)).toContain('A Alice , Operator and Approver')
    expect(header).toMatch(/aria-hidden="true"[^>]*>A<\/span>/)
  })

  it('adds n8n access for someone who has it, as the sketch’s “Alice, Operator, n8n access”', () => {
    expect(railOf(render({ me: { id: 'alice', display: 'Alice', roles: ['operator'], n8n_access: true } }))).toContain('aria-label="Alice, Operator, n8n access"')
    expect(text(railOf(render()))).not.toContain('n8n access')
  })

  it('has Help and tour at the rail’s foot, after Settings and above the person, for someone with a tour', () => {
    expect(text(railOf(render()))).toMatch(/Settings Help and tour A Alice/)
    const noTour = text(railOf(render({ me: { id: 'eve', display: 'Eve', roles: [] } })))
    expect(noTour, 'someone with no role has no tour').toMatch(/Settings E Eve/)
    expect(noTour).not.toContain('Help and tour')
  })

  it('shows Bob as an Approver', () => {
    expect(railOf(render({ me: BOB }))).toContain('aria-label="Bob, Approver"')
    expect(text(railOf(render({ me: BOB })))).not.toContain('Operator')
  })

  it('is a button with the dev sign-in too, so a keyboard or a touch can read who they are, with no Sign out', () => {
    const html = railOf(render())
    expect(html).toMatch(/<button\b[^>]*aria-expanded="false"[^>]*>/)
    expect(html).not.toContain('Sign out')
  })

  it('is a collapsed button with real sign-in, and Sign out is not shown yet', () => {
    const header = railOf(render({ oidc: true }))
    expect(header).toMatch(/<button\b[^>]*aria-expanded="false"[^>]*>/)
    expect(header).not.toContain('Sign out')
  })
})

describe('the person chip panel', () => {
  const root = { contains: (node: unknown) => node === 'inside' } as unknown as Pick<Node, 'contains'>

  it('stays open when focus is lost with no target, as Safari does on a press of Sign out', () => {
    expect(focusMovedOutside(root, null)).toBe(false)
  })

  it('stays open when focus moves inside', () => {
    expect(focusMovedOutside(root, 'inside' as unknown as EventTarget)).toBe(false)
  })

  it('closes when focus moves to an element outside', () => {
    expect(focusMovedOutside(root, 'outside' as unknown as EventTarget)).toBe(true)
  })
})

describe('the Teams button', () => {
  it('is named the practice copy, and its panel is a dialog of the same name that stays empty until opened', () => {
    const html = render()
    expect(html).toMatch(new RegExp(`<button\\b[^>]*aria-label="${TEAMS_TITLE}"`))
    expect(html).toMatch(new RegExp(`<dialog\\b[^>]*aria-label="${TEAMS_TITLE}"`))
    expect(text(/<dialog\b[\s\S]*?<\/dialog>/.exec(html)?.[0] ?? '')).toBe('')
  })
})

describe('the frame', () => {
  it('puts the skip link before the rail', () => {
    const html = render()
    expect(html.indexOf('Skip to main content')).toBeGreaterThanOrEqual(0)
    expect(html.indexOf('Skip to main content')).toBeLessThan(html.indexOf('<nav'))
  })

  it('puts the AI mark at the rail’s top, named for the product', () => {
    expect(railOf(render())).toContain('aria-label="AI Workflow Builder"')
  })
})

describe('when the platform is down', () => {
  it.each([
    ['a network failure', new TypeError('Failed to fetch')],
    ['a 502', new ApiError(502, null)],
    ['a 500', new ApiError(500, null)],
  ])('after %s, still shows the rail and says it cannot reach the platform', (_name, meError) => {
    const html = render({ meError })
    expect(headings(html)).toEqual(['We can’t reach the platform'])
    expect(text(mainOf(html))).toContain('Check your connection, or try again in a moment.')
    expect(mainOf(html)).toMatch(/<button\b[^>]*>Try again<\/button>/)
    expect(railOf(html)).toContain('aria-label="AI Workflow Builder"')
    expect(railLabels(html)).toEqual(['Home', 'Workflows', 'Activity', 'Approvals'])
    expect(railOf(html)).not.toContain('Operator')
  })

  it('does not say so for a refusal below 500', () => {
    const html = render({ meError: new ApiError(403, null), home: BOB_HOME })
    expect(headings(html)).toEqual(['3 things need you'])
    expect(text(mainOf(html))).toContain('Good morning 3 things need you')
  })
})

describe('the way in to the practice Jira', () => {
  const jiraLink = /<a\b[^>]*aria-label="Jira, practice copy"[^>]*href="\/jira"[^>]*>[\s\S]*?<\/a>/

  const PRACTICE: Me = { ...ALICE, practice_jira: true }

  it('is a link at the rail’s foot, next to Teams and Settings, with a visible Jira label, and not among its pages', () => {
    const html = render({ me: PRACTICE })
    const link = jiraLink.exec(footOf(html))?.[0] ?? ''
    expect(text(link)).toBe('Jira')
    expect(railLabels(html)).not.toContain('Practice Jira')
  })

  it('is left out for someone who is not on the People list, as Teams is', () => {
    const mallory: Me = { id: 'mallory', display: 'Mallory', roles: [], on_list: false }
    expect(railOf(render({ me: mallory }))).not.toContain('href="/jira"')
  })

  it('is left out when a real Jira address is configured, because the page has nothing to show then', () => {
    expect(railOf(render({ me: PRACTICE, browseUrl: 'https://jira.example.test/browse/{key}' }))).not.toContain('href="/jira"')
  })

  it('is left out when the platform serves no practice Jira, even with no Jira address in the Portal’s settings', () => {
    expect(railOf(render({ me: { ...ALICE, practice_jira: false } }))).not.toContain('href="/jira"')
    expect(railOf(render()).length).toBeGreaterThan(0)
    expect(railOf(render())).not.toContain('href="/jira"')
  })

  it('shows the practice Jira page at /jira/KEY with its own heading, loaded on demand', () => {
    const html = render({ path: '/jira/OPS-1' })
    expect(headings(html)).toEqual(['Practice Jira'])
    expect(text(mainOf(html))).toContain('Loading')
  })
})

describe('the approval-off banner', () => {
  const OFF: Me = { ...ALICE, approval_off: { by: 'bob', by_name: 'Bob', at: '2026-10-29T02:12:00Z' } }

  it('sits across the top of the column, outside main, so main keeps its one primary button', () => {
    const html = render({ me: OFF, approvalReady: true })
    const banner = /<p[^>]*role="status"[^>]*>[\s\S]*?Approval is off\.[\s\S]*?<\/p>/.exec(html)
    expect(banner).not.toBeNull()
    expect(mainOf(html)).not.toContain('Approval is off.')
    expect(html.indexOf('Approval is off.')).toBeLessThan(html.indexOf('<main'))
    expect(html.indexOf('Approval is off.')).toBeGreaterThan(html.indexOf('aria-label="Browse"'))
  })

  it('is drawn whenever approval is off, whatever the registry says, and not while it is on (review F02)', () => {
    expect(render({ me: OFF })).toContain('Approval is off.')
    expect(render({ approvalReady: true })).not.toContain('Approval is off.')
  })

  it('leaves the page laid out as before while it is hidden, with a column that draws no box', () => {
    expect(render({ approvalReady: true })).toMatch(/<div class="[^"]*bare[^"]*"><main /)
    expect(render({ me: OFF })).toMatch(/<div class="[^"]*column[^"]*"><p /)
  })
})

const headerOf = (html: string) => /<header\b[\s\S]*?<\/header>/.exec(html)?.[0] ?? ''

describe('the header', () => {
  it('names the page, with no link up on a rail page', () => {
    for (const [path, name] of [['/', 'Home'], ['/workflows', 'Workflows'], ['/activity', 'Activity'], ['/approvals', 'Approvals']] as const) {
      const header = headerOf(render({ path }))
      expect(text(header), path).toBe(name)
      expect(header, path).not.toContain('<a')
    }
  })

  it('links a page under a rail page up to it', () => {
    expect(headerOf(render({ path: '/workflows/uc_1' }))).toMatch(/<a\b[^>]*href="\/workflows"[^>]*>[\s\S]*Workflows<\/a>/)
    expect(headerOf(render({ path: '/runs/run_1' }))).toMatch(/<a\b[^>]*href="\/activity"[^>]*>[\s\S]*Activity<\/a>/)
    expect(headerOf(render({ path: '/approvals/apr_1' }))).toMatch(/<a\b[^>]*href="\/approvals"[^>]*>[\s\S]*Approvals<\/a>/)
    expect(text(headerOf(render({ path: '/runs/run_1' })))).toBe('Activity Run')
  })

  it('draws a chevron, never read out, between the link up and the page, as Direction B does', () => {
    expect(headerOf(render({ path: '/runs/run_1' }))).toMatch(/Activity<\/a><svg [^>]*aria-hidden="true"[\s\S]*?<\/svg><span [^>]*aria-current="page"[^>]*>Run<\/span>/)
  })

  it('leads a run opened from a workflow’s page up to Workflows, and marks Workflows current', () => {
    const html = render({ path: '/runs/run_1', state: fromPage('workflows') })
    expect(headerOf(html)).toMatch(/href="\/workflows"/)
    expect(currentLinks(html)).toEqual(['/workflows'])
  })
})

const RUNS = [
  { run_id: 'run_a', state: 'succeeded', started_at: '2026-10-29T01:00:00Z', use_case_name: 'Release check', written: [], outcome: 'nothing_to_write', started_by: ALICE.id, trigger: 'person', test: false },
  { run_id: 'run_b', state: 'failed', started_at: '2026-10-29T02:00:00Z', use_case_name: 'Access review', what_happened: 'Jira did not answer.', started_by: ALICE.id, trigger: 'person', test: false },
] as unknown as RunView[]

describe('Activity', () => {
  it('lists the runs newest first, each a link to its run page marked as opened from Activity', () => {
    const html = render({ path: '/activity', runs: RUNS })
    expect(headings(html)).toEqual(['Activity'])
    const rows = [...mainOf(html).matchAll(/<li data-run-id="([^"]*)"/g)].map((match) => match[1])
    expect(rows).toEqual(['run_b', 'run_a'])
    expect(text(mainOf(html))).toContain('Jira did not answer.')
    expect(mainOf(html)).toContain('href="/runs/run_b"')
  })

  it('offers All and a filter for each state that occurs, All pressed first', () => {
    const html = mainOf(render({ path: '/activity', runs: RUNS }))
    const buttons = [...html.matchAll(/<button\b[^>]*aria-pressed="(true|false)"[^>]*>([^<]*)<\/button>/g)].map((match) => `${match[2] ?? ''}:${match[1] ?? ''}`)
    expect(buttons).toEqual(['All:true', 'Stopped:false', 'Done:false'])
  })

  it('keeps one state with ?state=, and presses its filter', () => {
    const html = mainOf(render({ path: '/activity?state=stopped', runs: RUNS }))
    expect([...html.matchAll(/<li data-run-id="([^"]*)"/g)].map((match) => match[1])).toEqual(['run_b'])
    expect(html).toMatch(/aria-pressed="true"[^>]*>Stopped</)
  })

  it('says so in plain words with no runs, and while it loads', () => {
    expect(text(mainOf(render({ path: '/activity', runs: [] })))).toContain('No runs yet.')
    expect(text(mainOf(render({ path: '/activity' })))).toContain('Loading the runs')
  })

  it('shows 50 runs and a Show more button for the rest', () => {
    const many = Array.from({ length: 53 }, (_, index) => ({ ...(RUNS[0] as object), run_id: `run_${String(index)}`, started_at: `2026-10-${String(1 + (index % 28)).padStart(2, '0')}T01:00:00Z` })) as unknown as RunView[]
    const html = mainOf(render({ path: '/activity', runs: many }))
    expect(html.match(/<li data-run-id=/g)).toHaveLength(50)
    expect(html).toMatch(/<button\b[^>]*>Show more<\/button>/)
  })
})

describe('Approvals', () => {
  const waitingForBob = render({ path: '/approvals', me: BOB, home: BOB_HOME, drafted: drafted.drafted as DraftedItemView[] })

  it('has Waiting for you with Needs you’s own rows for the decisions, and You asked', () => {
    const html = mainOf(waitingForBob)
    expect(headings(waitingForBob)).toEqual(['Approvals'])
    expect(html).toMatch(/<h2[^>]*>Waiting for you<\/h2>/)
    expect(html).toMatch(/<h2[^>]*>You asked<\/h2>/)
    expect(html).not.toContain('Decided')
    const kinds = [...html.matchAll(/data-home-item="[^"]*" data-kind="([^"]*)"/g)].map((match) => match[1])
    expect(kinds.length).toBe(approvalsTotal(BOB_HOME))
    for (const kind of kinds) expect(['approval', 'deploy', 'confirmation']).toContain(kind)
  })

  it('draws the person’s own runs and drafts that wait for another’s yes under You asked', () => {
    const html = mainOf(render({ path: '/approvals', home: ALICE_HOME, drafted: drafted.drafted as DraftedItemView[] }))
    const asked = [...html.matchAll(/data-asked="([^"]*)"/g)].map((match) => match[1])
    expect(asked).toContain(`run:${ALICE_HOME.waiting_on_others[0]?.run_id ?? ''}`)
    expect(asked.filter((key) => key?.startsWith('draft:')).length).toBe(drafted.drafted.filter((item) => item.state === 'waiting' && !item.approval_to_decide).length)
    expect(html).toContain('Waiting for approval')
  })

  it('says so in plain words when nothing waits for the person or was asked', () => {
    const calm: HomeOut = { ...ALICE_HOME, approvals: [], approvals_total: 0, confirmations: [], deploy_approvals: [], waiting_on_others: [], waiting_on_others_total: 0 }
    const html = text(mainOf(render({ path: '/approvals', home: calm, drafted: [] })))
    expect(html).toContain('Nothing is waiting for your decision.')
    expect(html).toContain('Nothing you asked is waiting for another Approver.')
  })
})
