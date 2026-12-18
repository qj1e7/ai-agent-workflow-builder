import type { AiUsageCounted, UsageOut } from '../../api/types'

export const USAGE_LEAD = 'What AI calls cost each month, in US dollars. Costs are estimates from list prices, not the bill.'
/** Langfuse records the calls the page counts. Where it isn't set up, the platform still makes paid model calls, so the page says why it shows none. */
export const NOT_COUNTED_WORDS = 'The platform still makes AI calls, but nothing counts them here, because Langfuse, which records them, isn’t set up. The team that runs the platform can set it up.'
export const NOT_READ_WORDS = 'The platform couldn’t read the AI calls just now, because Langfuse, which records them, didn’t answer.'
export const LEFT_OUT_TITLE = 'Some AI calls aren’t counted yet'
/**
 * Model calls the agent runtime doesn't make, those a person makes inside Langfuse itself, and those it made before #583 recorded
 * them, which reached every platform before this page or with it (docs/design/ai-usage-page.md).
 */
export const LEFT_OUT: readonly string[] = [
  'AI blocks n8n runs itself',
  'Prompt experiments the team runs inside Langfuse',
  'Drafting, explaining, practising or fixing a workflow, the Software watchlist’s summaries, and model tests, from before this page was added',
]

const monthName = new Intl.DateTimeFormat('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })
const dayName = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
const whole = new Intl.NumberFormat('en')
const short = new Intl.NumberFormat('en', { notation: 'compact' })
const dollars = new Intl.NumberFormat('en', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

const callsWords = (calls: number): string => `${whole.format(calls)} ${calls === 1 ? 'call' : 'calls'}`

/** "December 2026", from the platform's "2026-12". */
export const monthWords = (month: string): string => monthName.format(new Date(`${month}-01T00:00:00Z`))
export const countWords = (calls: number): string => whole.format(calls)
export const tokenWords = (tokens: number): string => short.format(tokens)

export function costWords(usage: UsageOut): { readonly cost: string | null; readonly notKnown: string | null } {
  const { cost_usd: cost, calls_without_cost: without } = usage
  return {
    cost: cost === null ? null : cost > 0 && cost < 0.01 ? 'Under US$0.01' : `US$${dollars.format(cost)}`,
    notKnown: without > 0 ? `Cost not known for ${callsWords(without)}` : null,
  }
}

export const noCallsWords = (usage: AiUsageCounted): string => `No AI calls counted in ${monthWords(usage.month)}${usage.so_far ? ' yet' : ''}.`

/** What a reader must know to trust this month's numbers, one sentence each. */
export function usageNotes(usage: AiUsageCounted): string[] {
  const notes: string[] = []
  if (usage.models_without_price.length > 0) {
    notes.push(
      `Langfuse had no price for ${usage.models_without_price.join(', ')} when these calls were made. Once the team that runs the platform adds one, new calls show a cost.`,
    )
  }
  if (usage.failed_without_cost > 0) notes.push(`${callsWords(usage.failed_without_cost)} failed, and Langfuse gives a failed call no cost.`)
  if (usage.no_calls_before !== null) notes.push(`Langfuse has no calls from before ${dayName.format(new Date(`${usage.no_calls_before}T00:00:00Z`))}.`)
  return notes
}
