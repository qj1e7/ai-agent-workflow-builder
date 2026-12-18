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
import { UsageView } from './AiUsageSection'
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

type View = Parameters<typeof UsageView>[0]

function view(shown: Partial<View>): string {
  return renderToStaticMarkup(
    <MemoryRouter>
      <UsageView usage={undefined} problem={null} picked={null} fetching={false} onPick={() => undefined} onRetry={() => undefined} {...shown} />
    </MemoryRouter>,
  )
}

const month = (usage: AiUsageCounted): string => view({ usage, picked: { month: usage.month, offered: usage.months } })
const PICKED_NOVEMBER = { month: '2026-11', offered: DECEMBER.months }
const pickerOn = (month: string) => new RegExp(`<select[^>]*>.*<option value="${month}" selected="">.*</select>`)

describe('AI usage on Settings, Advanced', () => {
  it('sits between the AI model and the team defaults, for an Admin only', () => {
    expect(advanced(ALICE, DECEMBER)).toMatch(/id="settings-model".*id="usage-heading".*id="settings-defaults"/s)
    expect(advanced(CAROL, DECEMBER)).not.toContain('AI usage')
  })

  it('gives each workflow, the Planner’s chat, the judge and the total a row, with calls, tokens and an estimated cost', () => {
    expect(rows(month(DECEMBER))).toEqual([
      'Workflow AI calls Tokens in Tokens out Estimated cost',
      'LangGraph release check 34 212K 18K US$0.60',
      'Weekly closed-ticket summary 17 96K 8.1K US$0.27',
      'Planner chat 128 1.1M 61K US$2.82',
      'Checking the Planner’s answers 74 81K 22K US$0.77',
      'All AI calls counted 253 1.5M 109K US$4.46',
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
      'Checking the Planner’s answers 31 34K 9.3K US$0.32',
      'Not tied to a workflow 1 9.4K 800 Under US$0.01',
      'All AI calls counted 129 782K 57K US$2.08 Cost not known for 15 calls',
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
    expect(said).toContain('AI blocks n8n runs itself')
    expect(said).toContain('Prompt experiments the team runs inside Langfuse')
    expect(said, 'a month from before every call was recorded shows less than was spent').toContain('Drafting, explaining, practising or fixing a workflow, the Software watchlist’s summaries, and model tests, from before this page was added')
  })

  it('says a month is still going, and which day the numbers start', () => {
    expect(month(DECEMBER)).toMatch(/<option value="2026-12" selected="">December 2026, so far<\/option><option value="2026-11">November 2026<\/option>/)
    expect(month(NOVEMBER)).toContain('<option value="2026-12">December 2026, so far</option><option value="2026-11" selected="">November 2026</option>')
    expect(text(month(DECEMBER))).not.toContain('no calls from before')
    expect(text(month(NOVEMBER))).toContain('Langfuse has no calls from before 14 November 2026.')
  })

  it('keeps the month picker and shows no numbers while the picked month loads', () => {
    const html = view({ picked: PICKED_NOVEMBER })
    expect(html).toMatch(pickerOn('2026-11'))
    expect(html).not.toContain('<table')
    expect(text(html)).toContain('Loading')
  })

  it('keeps the month picker when the picked month can’t be read, so another can be picked without a reload', () => {
    const unread = view({ picked: PICKED_NOVEMBER, usage: notRead as AiUsageOut })
    expect(text(unread)).toContain('The platform couldn’t read the AI calls just now')
    const refused = view({ picked: PICKED_NOVEMBER, problem: 'Something went wrong. Try again.' })
    expect(text(refused)).toContain('Something went wrong.')
    for (const html of [unread, refused]) {
      expect(html).toMatch(pickerOn('2026-11'))
      expect(html).toContain('<option value="2026-12">December 2026, so far</option>')
      expect(html).toContain('Try again')
      expect(html).not.toContain('<table')
    }
  })

  it('says a month has no calls instead of a table of zeros', () => {
    const none: AiUsageCounted = {
      ...DECEMBER,
      workflows: [],
      planner_chat: null,
      judge: null,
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
    expect(text(off)).toContain('The platform still makes AI calls, but nothing counts them here, because Langfuse, which records them, isn’t set up. The team that runs the platform can set it up.')
    for (const html of [down, off]) expect(html).not.toContain('<table')
  })

  it('puts a separator in a cost of a thousand and more', () => {
    const cost = (usd: number) => costWords({ calls: 2, tokens_in: 1, tokens_out: 1, cost_usd: usd, calls_without_cost: 0 }).cost
    expect([cost(12_345.678), cost(1_000), cost(999.5)]).toEqual(['US$12,345.68', 'US$1,000.00', 'US$999.50'])
  })

  it('counts one call as one call', () => {
    expect(costWords({ calls: 1, tokens_in: 1, tokens_out: 1, cost_usd: null, calls_without_cost: 1 })).toEqual({ cost: null, notKnown: 'Cost not known for 1 call' })
  })
})
