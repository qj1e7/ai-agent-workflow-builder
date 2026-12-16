import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import noPrice from '../../../../contracts/fixtures/settings/ai-usage.no_price.json'
import notCounted from '../../../../contracts/fixtures/settings/ai-usage.not_counted.json'
import notRead from '../../../../contracts/fixtures/settings/ai-usage.not_read.json'
import soFar from '../../../../contracts/fixtures/settings/ai-usage.so_far.json'
import systems from '../../../../contracts/fixtures/settings/systems.alice.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { AiUsageCounted, AiUsageOut, Me } from '../../api/types'
import { MonthView } from './AiUsageSection'
import { costWords } from './aiUsage'
import { SettingsTabs } from './SettingsTabs'

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver', 'admin'], on_list: true }
const CAROL: Me = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true }
const DECEMBER = soFar as AiUsageCounted
const NOVEMBER = noPrice as AiUsageCounted

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const rows = (html: string) => [...html.matchAll(/<tr[^>]*>([\s\S]*?)<\/tr>/g)].map((row) => text(row[1] ?? ''))

function advanced(me: Me, usage?: AiUsageOut): string {
  const session = createDevSession({ getItem: () => me.id, setItem: () => undefined })
  const user = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', user], me)
  queryClient.setQueryData(['systems', user], systems)
  if (usage) queryClient.setQueryData(['ai-usage', user, null], usage)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={['/settings?tab=advanced']}>
          <SettingsTabs now={new Date('2026-12-17T03:00:00Z')} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

function month(usage: AiUsageCounted, loading = false): string {
  return renderToStaticMarkup(
    <MemoryRouter>
      <MonthView usage={usage} picked={usage.month} loading={loading} onPick={() => undefined} />
    </MemoryRouter>,
  )
}

describe('AI usage on Settings, Advanced', () => {
  it('sits between the AI model and the team defaults, for an Admin only', () => {
    expect(advanced(ALICE, DECEMBER)).toMatch(/id="settings-model".*id="usage-heading".*id="settings-defaults"/s)
    expect(advanced(CAROL, DECEMBER)).not.toContain('AI usage')
  })

  it('gives each workflow, the Planner’s chat and the total a row, with calls, tokens and an estimated cost', () => {
    expect(rows(month(DECEMBER))).toEqual([
      'Workflow AI calls Tokens in Tokens out Estimated cost',
      'LangGraph release check 34 212K 18K US$0.60',
      'Weekly closed-ticket summary 17 96K 8.1K US$0.27',
      'Planner chat 128 1.1M 61K US$2.82',
      'All AI calls counted 179 1.4M 87K US$3.69',
    ])
  })

  it('links a workflow to its page, and a deleted one says so with no link', () => {
    const html = month(NOVEMBER)
    expect(html).toContain('href="/workflows/uc_01JB7"')
    expect(html).not.toContain('href="/workflows/uc_01JA1"')
    expect(rows(html)[2]).toContain('React release check Deleted')
  })

  it('says a cost is not known, never US$0.00, and why', () => {
    const html = month(NOVEMBER)
    expect(rows(html)).toEqual([
      'Workflow AI calls Tokens in Tokens out Estimated cost',
      'LangGraph release check 21 131K 11K US$0.37',
      'React release check Deleted 12 67K 5.7K Cost not known for 12 calls',
      'Planner chat 64 540K 30K US$1.38 Cost not known for 3 calls',
      'Not tied to a workflow 1 9.4K 800 Under US$0.01',
      'All AI calls counted 98 748K 48K US$1.76 Cost not known for 15 calls',
    ])
    expect(html).not.toContain('US$0.00')
    expect(text(html)).toContain(
      'Langfuse had no price for azure_ai/claude-haiku-5-5 when these calls were made. Once the team that runs the platform adds one, new calls show a cost.',
    )
    expect(text(html)).toContain('3 calls failed, and Langfuse gives a failed call no cost.')
  })

  it('says the currency, that it is an estimate, and that some calls are not counted', () => {
    const said = text(month(DECEMBER))
    expect(said).toContain('What AI calls cost each month, in US dollars. Costs are estimates from list prices, not the bill.')
    expect(said).toContain('Some AI calls aren’t counted yet')
    expect(said).toContain('Drafting, explaining, practising or fixing a workflow')
  })

  it('says a month is still going, and which day the numbers start', () => {
    expect(month(DECEMBER)).toMatch(/<option value="2026-12" selected="">December 2026, so far<\/option><option value="2026-11">November 2026<\/option>/)
    expect(text(month(DECEMBER))).not.toContain('no calls from before')
    expect(text(month(NOVEMBER))).toContain('Langfuse has no calls from before 14 November 2026.')
  })

  it('shows no numbers of another month while the picked one loads', () => {
    const html = month(DECEMBER, true)
    expect(html).not.toContain('<table')
    expect(text(html)).toContain('Loading')
  })

  it('says a month has no calls instead of a table of zeros', () => {
    const none: AiUsageCounted = {
      ...DECEMBER,
      workflows: [],
      planner_chat: null,
      total: { calls: 0, tokens_in: 0, tokens_out: 0, cost_usd: 0, calls_without_cost: 0 },
    }
    expect(text(month(none))).toContain('No AI calls counted in December 2026 yet.')
    expect(text(month({ ...none, so_far: false }))).toContain('No AI calls counted in December 2026.')
    expect(month(none)).not.toContain('<table')
  })

  it('says when Langfuse does not answer, with Try again, and when nothing is counted here', () => {
    const down = advanced(ALICE, notRead as AiUsageOut)
    expect(text(down)).toContain('The platform couldn’t read the AI calls just now, because Langfuse, which records them, didn’t answer.')
    expect(down).toMatch(/Try again/)
    const off = advanced(ALICE, notCounted as AiUsageOut)
    expect(text(off)).toContain('AI calls aren’t counted on this platform. The team that runs the platform can turn this on.')
    for (const html of [down, off]) expect(html).not.toContain('<table')
  })

  it('counts one call as one call', () => {
    expect(costWords({ calls: 1, tokens_in: 1, tokens_out: 1, cost_usd: null, calls_without_cost: 1 })).toEqual({ cost: null, notKnown: 'Cost not known for 1 call' })
  })
})
