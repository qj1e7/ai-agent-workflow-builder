/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import cardsFixture from '../../../../contracts/fixtures/cards/list.json'
import toolsFixture from '../../../../contracts/fixtures/cards/tools.json'
import capabilitiesFixture from '../../../../contracts/fixtures/planner/capabilities.json'
import troubleFixture from '../../../../contracts/fixtures/planner/capabilities.trouble.json'
import { ApiError } from '../../api/client'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { CapabilitiesView, CardView, Me, ToolView } from '../../api/types'
import { CARDS_UNAVAILABLE_WORDS, NOT_FOUND_WORDS, WhatItCanDoPage } from './WhatItCanDoPage'
import { CHANGE_LATER_NOTE, PLATFORM_NOTE, toolsUnavailableWords, WATCHLIST_NOTE } from './agents'
import { CAPABILITIES_UNAVAILABLE_WORDS } from './capabilities'

const CARDS = cardsFixture.cards as unknown as CardView[]
const TOOLS = toolsFixture.tools as unknown as ToolView[]
const CAPABILITIES = capabilitiesFixture as unknown as CapabilitiesView
const TROUBLE = troubleFixture as unknown as CapabilitiesView
const ALICE: Me = { id: '0a11ce00-0000-4000-8000-000000000001', display: 'Alice', roles: ['operator', 'approver'] }
const BOB: Me = { id: '0b0b0000-0000-4000-8000-000000000002', display: 'Bob', roles: ['approver'] }

const HOW = '/what-it-can-do'
const HOW_AGENTS = '/what-it-can-do?show=agents'
const agentAt = (id: string) => `/what-it-can-do?show=agents&agent=${id}`

interface Setup {
  readonly path?: string
  readonly me?: Me
  readonly cards?: CardView[] | Error
  readonly tools?: ToolView[] | Error
  readonly capabilities?: CapabilitiesView | Error
}

function render({ path = HOW_AGENTS, me = ALICE, cards = CARDS, tools = TOOLS, capabilities = CAPABILITIES }: Setup = {}): string {
  const session = createDevSession(null)
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  const seed = (key: readonly unknown[], value: unknown) => {
    if (value instanceof Error) queryClient.getQueryCache().build(queryClient, { queryKey: key }).setState({ status: 'error', error: value, fetchStatus: 'idle' })
    else queryClient.setQueryData(key, value)
  }
  queryClient.setQueryData(['me', session.cacheScope()], me)
  seed(['agent-cards', session.cacheScope()], cards)
  seed(['tools'], tools instanceof Error ? tools : { tools, jira_projects: [] })
  seed(['capabilities', session.cacheScope()], capabilities)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={[path]}>
          <main>
            <WhatItCanDoPage now={new Date('2026-11-09T03:00:00Z')} />
          </main>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const mainOf = (html: string) => text(/<main\b[\s\S]*<\/main>/.exec(html)?.[0] ?? '')
const dialogOf = (html: string) => /<dialog\b[\s\S]*<\/dialog>/.exec(/<main\b[\s\S]*<\/main>/.exec(html)?.[0] ?? '')?.[0] ?? ''
const tileNames = (html: string) => [...html.matchAll(/<h3><a id="agent-tile-[^"]*"[^>]*>(.*?)<\/a>/g)].map((match) => match[1])
const down = new ApiError(503, { message: 'The agent runtime is down.' })

/** The page's one line under its title, with the tags taken out and nothing put between the pieces. */
const leadOf = (html: string) => (/<\/h1><p>([\s\S]*?)<\/p>/.exec(html)?.[1] ?? '').replace(/<[^>]*>/g, '')
const boxOf = (html: string, title: string) => text(new RegExp(`<section[^>]*>\\s*<h2[^>]*>${title}</h2>[\\s\\S]*?</section>`).exec(html)?.[0] ?? '')

describe('What it can do', () => {
  const html = render({ path: HOW })
  const main = mainOf(html)

  it('opens with its title, one line with the real counts as links, and two boxes', () => {
    expect(/<h1\b[^>]*>(.*?)<\/h1>/.exec(html)?.[1]).toBe('What it can do')
    expect(leadOf(html)).toBe('6 agents and 7 tools. An agent uses only what is listed here.')
    expect(html).toMatch(/<a href="\/what-it-can-do\?show=agents"[^>]*>6 agents<\/a>/)
    expect(html).toMatch(/<a href="\/what-it-can-do\?show=tools"[^>]*>7 tools<\/a>/)
    expect(main).not.toContain('software versioning')
    expect(main).toMatch(/Agents can .*Every workflow can/)
    expect(html).not.toContain('<details')
    expect(tileNames(html)).toEqual([])
  })

  it('leaves a count out when it can’t be read, and never guesses one', () => {
    expect(leadOf(render({ path: HOW, tools: down }))).toBe('6 agents. An agent uses only what is listed here.')
    expect(leadOf(render({ path: HOW, tools: down, cards: down }))).toBe('An agent uses only what is listed here.')
    expect(mainOf(render({ path: HOW, tools: down, cards: down }))).not.toMatch(/\d+ agents/)
  })

  it('puts what agents do in Agents can, with the agent’s name on its line, the drafter too', () => {
    const agents = boxOf(html, 'Agents can')
    for (const line of ['Read Jira tickets', 'Check software for new releases on GitHub', 'Sum up the results', 'Create a Jira ticket', 'Draft an n8n workflow from your words']) expect(agents).toContain(line)
    expect(agents).toContain('Read Jira tickets Version checker')
    expect(agents).not.toContain('Ask an Approver')
  })

  it('puts what the platform does for every workflow in its own box, with no sentence repeated on each line', () => {
    const everyone = boxOf(html, 'Every workflow can')
    expect(everyone).toContain('Ask an Approver at an Ask an Approver step, with a notice in Teams')
    expect(everyone).toContain('Explain any workflow')
    expect(everyone).not.toContain('Draft an n8n workflow')
    expect(main).not.toContain('The platform does this for every workflow.')
    expect(main).not.toContain('Used by')
  })

  it('puts no Planned, Not yet or roadmap words on the page', () => {
    expect(main).not.toMatch(/\bPlanned\b|roadmap|ADR|Not yet|can’t I do yet|Posts in Teams|Close, edit, move/i)
  })

  it('draws a line that is not ready in a box of its own with its reason and fix, never as ready', () => {
    const trouble = render({ path: HOW, capabilities: TROUBLE })
    const words = mainOf(trouble)
    expect(words).toContain('Not working right now.')
    expect(words).toContain('Last seen working today, 9:00')
    expect(words).toContain('Try again in a minute.')
    expect(words).toContain('No AI model is connected.')
    expect(trouble).toContain('href="/settings?tab=systems"')
    expect(trouble).toContain('href="/settings?tab=model"')
    const lines = [...trouble.matchAll(/<(?:li|section)\b[^>]*data-capability="([^"]*)"[^>]*data-state="([^"]*)"/g)].map((match) => [match[1], match[2]])
    expect(lines.length).toBeGreaterThan(0)
    expect(boxOf(trouble, 'Agents can')).not.toContain('Draft an n8n workflow from your words')
    for (const [, state] of lines) expect(['ready', 'needs_setup', 'down']).toContain(state)
    const ready = new Set([...trouble.matchAll(/<li\b[^>]*data-capability="([^"]*)"/g)].map((match) => match[1]))
    for (const [id, state] of lines) if (state !== 'ready') expect(ready.has(id), `${id} is not drawn as ready`).toBe(false)
  })

  it('says it is not available when the registry is, and still gives the links', () => {
    const words = mainOf(render({ path: HOW, capabilities: down }))
    expect(words).toContain(CAPABILITIES_UNAVAILABLE_WORDS)
    expect(leadOf(render({ path: HOW, capabilities: down }))).toContain('6 agents and 7 tools')
  })

  it('opens an agent’s own address on the Agents view', () => {
    expect(tileNames(render({ path: '/what-it-can-do?agent=crd_version_checker' }))).toContain('Version checker')
  })

  it('has a way back from the Agents and Tools views, and none on the page itself', () => {
    expect(html).not.toMatch(/<a [^>]*href="\/what-it-can-do"/)
    for (const path of [HOW_AGENTS, `${HOW}?show=tools`]) expect(render({ path })).toMatch(/<a [^>]*href="\/what-it-can-do"[^>]*>(?:<svg[\s\S]*?<\/svg>)?What it can do<\/a>/)
  })

  it('is not offered to an Approver who is not an Operator, who is sent Home', () => {
    const forBob = render({ me: BOB })
    expect(tileNames(forBob)).toEqual([])
    expect(mainOf(forBob)).not.toContain('Platform agents')
    expect(mainOf(forBob)).not.toContain('Agents can')
  })
})

describe('the Agents view', () => {
  it('shows the four platform agents and every card once, each with its tool count', () => {
    const html = render()
    expect(tileNames(html)).toEqual(['Planner', 'AI troubleshooter', 'Fix drafter', 'Scenario writer', 'Version checker', 'Weekly summary'])
    const main = mainOf(html)
    expect(main).toContain('Platform agents')
    expect(main).toContain('Specialist agents')
    expect(main.match(/Platform agent\b/g)?.length).toBe(4)
    expect(main).toContain('Changes data 5 tools')
    expect(main).toContain('Reads only 1 tool')
    expect(main).toContain('No access to other systems')
  })

  it('links each tile to its own address', () => {
    const html = render()
    expect(html).toContain('href="/what-it-can-do?show=agents&amp;agent=crd_version_checker"')
    expect(html).toContain('href="/what-it-can-do?show=agents&amp;agent=planner"')
  })

  it('is read only for an Operator, with no change controls', () => {
    expect(mainOf(render())).not.toMatch(/Suggest a change|Save as version|What should change/)
  })
})

describe('a card', () => {
  it('opens on its address with its steps and tools, and says a write waits for a yes', () => {
    const dialog = text(dialogOf(render({ path: agentAt('crd_version_checker') })))
    expect(dialog).toContain('Version checker')
    expect(dialog).toContain('Version 1. Ships with the platform')
    expect(dialog).toContain('Read the newest releases of the repository.')
    for (const name of ['Read GitHub releases', 'Search Jira', 'Create a Jira ticket']) expect(dialog).toContain(name)
    expect(dialog).toContain('Changes data Create a Jira ticket At an Ask an Approver step, 1 Approver')
    expect(dialog).toContain(CHANGE_LATER_NOTE)
    expect(dialog).toContain('Close')
  })

  it('says what the Version checker also reads on the Software watchlist, and lists those tools, as the Tools tab does', () => {
    const dialog = text(dialogOf(render({ path: agentAt('crd_version_checker') })))
    expect(dialog).toContain(WATCHLIST_NOTE)
    expect(dialog).toContain('Reads only Read Maven Central and npm On the Software watchlist')
    expect(dialog).toContain('Reads only Look up known vulnerabilities in packages On the Software watchlist')
    expect(mainOf(render())).toContain(WATCHLIST_NOTE)
    const weekly = text(dialogOf(render({ path: agentAt('crd_01JD0WEEKLYSUMMARY000001') })))
    expect(weekly).toContain('Weekly summary')
    expect(weekly).not.toContain('On the Software watchlist')
  })

  it('numbers its How it works steps with muted markers, as the prototype’s plan does', () => {
    const dialog = dialogOf(render({ path: agentAt('crd_version_checker') }))
    expect(dialog).toMatch(/<h3>How it works<\/h3><ol\b[^>]*class="[^"]*steps[^"]*"[^>]*><li>/)
    // Vitest blanks a CSS import, so the rules are read from the file. base.css takes every list's numbers away.
    const css = readFileSync(new URL('./WhatItCanDo.module.css', import.meta.url), 'utf8')
    const rule = (selector: string) => new RegExp(`(^|\\n)${selector.replace(/[.:]/g, '\\$&')}\\s*\\{([^}]*)\\}`).exec(css)?.[2] ?? ''
    expect(rule('.steps')).toMatch(/list-style:\s*decimal;/)
    expect(rule('.steps li::marker')).toMatch(/color:\s*var\(--muted\);/)
  })

  it('has a Close button at the top, beside its title, and another after the card', () => {
    for (const path of [agentAt('crd_version_checker'), agentAt('planner')]) {
      const dialog = dialogOf(render({ path }))
      const top = dialog.indexOf('aria-label="Close"')
      expect(top).toBeGreaterThan(dialog.indexOf('<h2'))
      expect(top).toBeLessThan(dialog.indexOf('How it works'))
      expect(dialog.lastIndexOf('>Close</button>')).toBeGreaterThan(dialog.indexOf('How it works'))
    }
  })

  it('tells the shell that the page moves focus itself once an agent that exists is asked for, and not otherwise', () => {
    const heading = (path: string, me: Me = ALICE) => /<h1\b[^>]*>/.exec(render({ path, me }))?.[0] ?? ''
    expect(heading(HOW)).not.toContain('data-page-moves-focus')
    expect(heading(agentAt('crd_version_checker'))).toContain('data-page-moves-focus')
    expect(heading(agentAt('planner'))).toContain('data-page-moves-focus')
    expect(heading(agentAt('crd_nothing')), 'a missing agent opens no dialog, so the heading takes focus').not.toContain('data-page-moves-focus')
  })

  it('labels the dialog with its title', () => {
    const dialog = dialogOf(render({ path: agentAt('crd_version_checker') }))
    const labelled = /aria-labelledby="([^"]+)"/.exec(dialog)?.[1]
    expect(dialog).toContain(`<h2 id="${labelled}">Version checker</h2>`)
  })

  it('says only the team that runs the platform can change the Planner', () => {
    const dialog = text(dialogOf(render({ path: agentAt('planner') })))
    expect(dialog).toContain(PLATFORM_NOTE)
    expect(dialog).toContain('Platform agent')
    expect(dialog).not.toContain(CHANGE_LATER_NOTE)
  })

  it('says what each platform agent reaches instead of other systems, in the prototype’s words', () => {
    expect(text(dialogOf(render({ path: agentAt('planner') })))).toContain('Tools it may use No access to other systems. It only plans. Rules')
    expect(text(dialogOf(render({ path: agentAt('troubleshooter') })))).toContain('Tools it may use No access to other systems. It reads the run’s own record. Rules')
  })

  it('says so when the address names no agent, as a status above the agents', () => {
    const html = render({ path: agentAt('crd_nothing') })
    expect(dialogOf(html)).toBe('')
    const notice = html.indexOf(`role="status">${NOT_FOUND_WORDS}`)
    expect(notice).toBeGreaterThan(-1)
    expect(notice).toBeLessThan(html.indexOf('Platform agents'))
  })

  it('lists tool ids when the tool list is down', () => {
    const dialog = text(dialogOf(render({ path: agentAt('crd_version_checker'), tools: down })))
    expect(dialog).toContain('jira.create_ticket')
    expect(dialog).toContain('At an Ask an Approver step, 1 Approver')
  })
})

describe('the Tools view', () => {
  it('lists the focus tools by name and system, marks Create a Jira ticket as a write that waits for a yes, and names who uses each', () => {
    const html = render({ path: `${HOW}?show=tools` })
    const main = mainOf(html)
    expect((html.match(/<li class="[^"]*" data-tool-id=/g) ?? []).length).toBe(7)
    expect(main).toContain('Tools that change data 1')
    expect(main).toContain('Tools that only read 6')
    expect(main).toContain('Create a Jira ticket Jira')
    expect(main).toContain('Read GitHub releases GitHub')
    expect(main).not.toContain('jira.create_ticket')
    expect(main).toContain('Changes data At an Ask an Approver step, 1 Approver')
    expect(main).toContain('Used by Version checker')
    expect(main).not.toContain('Platform agents')
  })

  it('shows the tools behind every focus capability, the Jira and Confluence reads too', () => {
    const html = render({ path: `${HOW}?show=tools` })
    for (const id of ['jira.search', 'jira.read_ticket', 'confluence.read_page', 'github.read_releases', 'jira.create_ticket']) expect(html).toContain(`data-tool-id="${id}"`)
  })

  it('lists the Maven Central, npm and vulnerability reads the Version checker does on the Software watchlist', () => {
    const main = mainOf(render({ path: `${HOW}?show=tools` }))
    expect(main).toContain('Tools are how agents reach GitHub, Maven Central, npm, OSV, NVD, Jira and Confluence.')
    expect(main).toContain('Read Maven Central and npm Maven Central and npm')
    expect(main).toContain('Look up known vulnerabilities in packages OSV and NVD')
    expect(main).toContain('Used by the Version checker, on the Software watchlist')
  })

  it('gives each tool its health from the registry, and says what is down', () => {
    const ok = mainOf(render({ path: `${HOW}?show=tools` }))
    expect(ok).toContain('Ready. Last seen working today, 9:00.')
    expect(ok).not.toContain('Not working right now')
    const bad = mainOf(render({ path: `${HOW}?show=tools`, capabilities: TROUBLE }))
    // The registry's own words, which name the AI model when its calls fail rather than the system the tool reads (#476).
    expect(bad).toContain('Not working right now. Jira is not answering. Last seen working today, 9:00.')
  })

  it('offers no Draft button and no request for new tools', () => {
    const html = render({ path: `${HOW}?show=tools` })
    expect(mainOf(html)).not.toMatch(/Draft|Ask the team|new tools/)
  })

  it('leaves out a health line while the registry is not there', () => {
    expect(mainOf(render({ path: `${HOW}?show=tools`, capabilities: down }))).not.toContain('Ready.')
  })
})

describe('when the agent runtime is down', () => {
  it('says the tool list is not available and keeps the cards', () => {
    const html = render({ tools: down })
    const main = mainOf(html)
    expect(main).toContain(toolsUnavailableWords(true))
    expect(tileNames(html)).toEqual(['Planner', 'AI troubleshooter', 'Fix drafter', 'Scenario writer', 'Version checker', 'Weekly summary'])
    expect(mainOf(render({ path: HOW, tools: down }))).not.toContain(toolsUnavailableWords(true))
  })

  it('says it on the Tools tab too, with no tool rows and no cards below to point at', () => {
    const html = render({ path: `${HOW}?show=tools`, tools: down })
    const main = mainOf(html)
    expect(main).toContain(toolsUnavailableWords(false))
    expect(main).not.toContain('below')
    expect(html).not.toContain('data-tool-id')
  })

  it('does not point at the cards when they failed too', () => {
    const main = mainOf(render({ tools: down, cards: down }))
    expect(main).toContain(toolsUnavailableWords(false))
    expect(main).toContain(CARDS_UNAVAILABLE_WORDS)
    expect(main).not.toContain('below')
  })

  it('keeps the platform agents when the cards fail', () => {
    const html = render({ cards: down })
    expect(mainOf(html)).toContain(CARDS_UNAVAILABLE_WORDS)
    expect(tileNames(html)).toEqual(['Planner', 'AI troubleshooter', 'Fix drafter', 'Scenario writer'])
  })
})
