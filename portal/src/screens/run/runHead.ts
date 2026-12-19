import type { RunView } from '../../api/types'
import { statusOf, workingLine } from './happened'
import type { StatusWords } from './StatusBox'
import { failureText } from './support'
import { cardTime, stageWords, withCurrentNames, type NameOf, type StageFacts } from './words'

/** The grey line under the page's title: "version 1 · started by Alice · Tue 3 Nov, 10:14". A run has no run number here, so none is said. */
export function startedLine(run: Pick<RunView, 'use_case_version' | 'started_at' | 'test'>, trigger: 'person' | 'schedule', startedBy: string | null, nameOf: NameOf, now: Date): string {
  const test = run.test === true ? 'check run ' : ''
  const by = trigger === 'schedule' ? `${test}started on its schedule` : startedBy ? `${test}started by ${nameOf(startedBy)}` : test.trim()
  return [`version ${String(run.use_case_version)}`, by, cardTime(run.started_at, now)].filter((part) => part !== '').join(' · ')
}

/**
 * What the status box says: a heading in the pill's own words, and the plain sentence of what happened under it. A waiting run says it
 * waits for an Approver. A finished one says what it did, and the page puts what a read found in that sentence (see `withFound`).
 */
export function statusWordsOf(facts: StageFacts, nameOf: NameOf): StatusWords {
  const words = statusLines(facts, nameOf)
  return words.line === words.heading ? { ...words, line: '' } : words
}

function statusLines(facts: StageFacts, nameOf: NameOf): StatusWords {
  const { label, tone } = statusOf(facts, nameOf)
  switch (facts.state) {
    case 'awaiting_approval':
      return { heading: 'Waiting for an Approver', line: 'Nothing has been written yet.', tone }
    case 'pending':
    case 'working':
    case 'proposed':
      return { heading: label, line: workingLine(facts), tone }
    case 'acting':
      return { heading: label, line: stageWords(facts, nameOf), tone }
    case 'failed':
    case 'skipped':
    case 'lost':
      return { heading: label, line: stageWords(facts, nameOf), tone }
    case 'succeeded':
      return { heading: label, line: stageWords(facts, nameOf).replace(/\.?$/, '.'), tone }
    case 'rejected':
    case 'expired':
      return { heading: label, line: '', tone }
  }
}

/**
 * The approval page's status words. Where this person may decide, the box says so: "Needs your decision", and for two Approvers that
 * the second is a different person. For anyone else, and once the request is decided, it says what the run page says.
 */
export function approvalStatusWords(base: StatusWords, mayDecide: boolean, twoApprovers: boolean): StatusWords {
  if (!mayDecide) return base
  return { ...base, heading: 'Needs your decision', line: twoApprovers ? 'Nothing is written unless two different Approvers approve, one after the other.' : 'Nothing is written unless you approve.' }
}

/** The approval page's grey line: "Software watchlist · version 1 · asked by Alice · Tue 3 Nov, 10:14". */
export function askedLine(workflow: string, run: Pick<RunView, 'use_case_version' | 'started_at'>, askedBy: string | null, now: Date): string {
  return [workflow, `version ${String(run.use_case_version)}`, askedBy ? `asked by ${askedBy}` : '', cardTime(run.started_at, now)].filter((part) => part !== '').join(' · ')
}

/** A finished run that read puts the main sentence of what it found in the box, in place of the line the box would say. */
export function withFound(words: StatusWords, found: string | null): StatusWords {
  return found === null || found === '' ? words : { ...words, line: found }
}

/**
 * A stop's status box says what happened in the AI troubleshooter's own sentence as its heading, and the platform's note on the stop under
 * it. The events carry neither, so until the troubleshooter answers the box keeps the pill's word.
 */
export function stoppedWords(base: StatusWords, happened: string | undefined, message: string): StatusWords {
  if (happened === undefined || happened.trim() === '') return base
  const note = failureText(message)
  return { ...base, heading: withCurrentNames(happened.trim()), line: note === withCurrentNames(happened.trim()) ? '' : note }
}
