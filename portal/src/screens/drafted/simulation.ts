import type { SimulationView, SimulatedCaseView } from '../../api/types'
import { andList } from '../home/card'

/** The six kinds of scenario, in the glossary's words (ADR 0054). */
export const KIND_WORDS: Readonly<Record<SimulatedCaseView['kind'], string>> = {
  happy_path: 'Normal run',
  nothing_new: 'Nothing new to report',
  source_not_found: 'Source can’t be found',
  timeout: 'Source too slow',
  approver_says_no: 'An Approver says no',
  odd_data: 'Unusual data',
}

/** Code's grade, the verdict. A case no block could play is Not tried, never passed. */
export const VERDICT_WORDS: Readonly<Record<SimulatedCaseView['verdict'], string>> = { passed: 'Passed', failed: 'Failed', not_tried: 'Not tried' }

export const NOT_AVAILABLE = 'Practice systems aren’t available here.'
export const NOT_STARTED = 'It hasn’t been tried on practice systems yet.'
/** A revision that still needs a setting: a blank would fail every case, so it is tried once the person fills it. */
export const WAITING = 'It will be tried on practice systems once every setting is filled.'
/** The running state's one wording, as platform-api's refusal says it too. */
export const SIMULATING = 'Trying it on practice systems.'
export const NOT_FINISHED = 'It didn’t finish on practice systems in time, so there is no result.'
/** A pass never stands in for the real test run, so every result says what Deploy to live still does (ADR 0061). */
export const STILL_TESTS_DEPLOY = 'Deploy to live tests it once more first. That test changes nothing.'
/** On an approval page Deploy to live was pressed already, so the last test comes after the yes (walk, 12 Dec 2026). */
export const TESTED_ONCE_APPROVED = 'Once it’s approved, it’s tested once more before it goes live. That test changes nothing.'
export const YOU_DECIDE_DEPLOY = 'A failed case doesn’t stop Deploy to live. You decide.'
export const EXPECTED = 'Expected:'
export const HAPPENED = 'What happened:'
/** The explainer's sentence is help for the reader. Code's grade above it is the verdict. */
export const AI_NOTE = 'The AI’s note:'
/** Said of a step practice gave a stand-in answer for, or never reached, before the platform's reason (W16h A4). */
/** Under a passed case while a step never ran in any case: its tick says the ending was right, never that every step worked. */
export const PASSED_BUT_UNPROVEN = 'Passed, but some steps never ran, so this is no proof of them.'
export const NOT_RUN = (block: string): string => `Practice didn’t run “${block}”.`

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`

/** Whether every case was tried and passed, and practice ran every step (#418, walk 12 Dec). The platform's `tried` leaves out the cases it couldn't try, so the cases decide. Only this earns a tick. */
export const allClear = (simulation: SimulationView): boolean =>
  simulation.state === 'done' && simulation.cases.length > 0 && simulation.cases.every((c) => c.verdict === 'passed') && simulation.not_tried.length === 0

/**
 * The practice result in one wording, on the card, a workflow's page and both approval pages (walk 12 Dec). A pass covers only the
 * steps a case ran, so a step practice never ran leads: a stand-in answer in its place, one after a write, or one no case reached.
 * Then the count, where a case no block could play is counted and named, never passed. Null until there is one.
 */
export function practiceResult(simulation: SimulationView): string | null {
  if (simulation.state !== 'done') return null
  const steps = simulation.not_tried.map((b) => `“${b.block}”`)
  const lead = steps.length > 0 ? `Not every step was tried: ${andList(steps)} never ran. ` : ''
  return `${lead}Practice run: ${countWords(simulation)}.`
}

function countWords(simulation: SimulationView): string {
  if (simulation.tried === 0) return 'no case could be tried'
  const count = (verdict: SimulatedCaseView['verdict']) => simulation.cases.filter((c) => c.verdict === verdict).length
  const of = plural(simulation.cases.length, 'case')
  if (simulation.cases.every((c) => c.verdict === 'passed')) return simulation.cases.length === 1 ? 'the case passed' : `all ${of} passed`
  const failed = count('failed')
  const untried = count('not_tried')
  const counted = failed > 0 ? `${String(failed)} of ${of} failed` : `${String(count('passed'))} of ${of} passed`
  return untried > 0 ? `${counted}, ${String(untried)} not tried` : counted
}

/** The most each case may take, from the platform's own number. */
export function caseLimitWords(seconds: number): string {
  const limit = seconds % 60 === 0 ? plural(seconds / 60, 'minute') : plural(seconds, 'second')
  return `Each case can take up to ${limit}.`
}

const ORDER: Readonly<Record<SimulatedCaseView['verdict'], number>> = { failed: 0, not_tried: 1, passed: 2 }

/** What failed first, then what was not tried, then what passed, each in the platform's order. */
export function casesInOrder(cases: readonly SimulatedCaseView[]): SimulatedCaseView[] {
  return [...cases].sort((a, b) => ORDER[a.verdict] - ORDER[b.verdict])
}
