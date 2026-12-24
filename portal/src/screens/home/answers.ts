import type { CantRowView, CapabilitiesView, CapabilityView, Day, OfflineReply, PartView, PauseReply, PlannerReply, QuestionReply, RemoveSoftwareReply, ResumeReply, RowKind, ScheduleView, UnderstoodRowView, UseCaseView, WatchlistView } from '../../api/types'
import { DEPLOY_TO_LIVE_NOW, SEND_FOR_APPROVAL } from '../drafted/send'
import { andList, count, type NameOf } from '../run/words'
import { checksOnItsOwn, clockWords, everyWords, heldWords as heldScheduleWords, PAUSED_WORDS, repeatWords } from '../software/software'
import { scheduleZoneName } from '../workflows/times'
import { isRunning, lastRunLine, lifeWords, nextRunWords, NOT_RUNNING, RUN_NOW_ONLY, turnedOffWhy, type Row } from '../workflows/workflow'
import { bareHour, cardFrom, lowerFirst, suggestsReleaseTicket, openPartsFor, readWhen, scheduleOf, setUpWords, type PlanView, type RepoChoice } from './card'
import { cantOnCard, crossWords, quote, watchlistRuns } from './parts'

/** The words for each part of a request. They match the names the removed New workflow screen used. */
export const ROW_LABEL: Readonly<Record<RowKind, string>> = {
  schedule: 'When',
  look_for: 'Looks for',
  do: 'Does',
  where: 'Where it goes',
}

export const TAG_FILLED = 'Filled in by me'
export const TAG_CHOICE = 'Needs a choice'
export const TAG_CANT = 'Can’t do this yet'

/** What a part with nothing in it says, so a chip is never blank. A time is never guessed. */
const NOT_SAID: Readonly<Record<RowKind, string>> = {
  schedule: 'No time chosen yet',
  look_for: 'Not said yet',
  do: 'Not said yet',
  where: 'Not said yet',
}

export interface CardLine {
  readonly kind: RowKind
  readonly label: string
  readonly text: string
  readonly tag: string | null
  /** What the person said and how the Planner read it, or why it can’t be done. */
  readonly note: string | null
}

/** A part the platform can’t do may come with no text of its own. Its note then stands in, so the line is never empty. */
export function lineText(row: Pick<UnderstoodRowView, 'kind' | 'text' | 'note'>): string {
  if (row.text.trim() !== '') return row.text
  if (row.note !== null && row.note.trim() !== '') return row.note
  return NOT_SAID[row.kind]
}

export function cardLines(rows: readonly UnderstoodRowView[]): CardLine[] {
  return rows.map((row) => {
    const tag = row.state === 'changed' ? TAG_FILLED : row.state === 'missing' ? TAG_CHOICE : row.state === 'cant_do' ? TAG_CANT : null
    const text = lineText(row)
    const note = row.note !== null && row.note.trim() !== '' && row.note !== text ? row.note : null
    return { kind: row.kind, label: ROW_LABEL[row.kind], text, tag, note }
  })
}

const CANT_FALLBACK = 'The platform can’t do this yet.'

export interface CantLine {
  readonly text: string
  readonly note: string
}

/** A can’t-do row with no text still shows its note, and a row with neither says so plainly. */
export function cantLine(row: Pick<CantRowView, 'text' | 'note'>): CantLine {
  const text = row.text.trim()
  const note = row.note.trim()
  if (text === '') return { text: note === '' ? CANT_FALLBACK : note, note: '' }
  return { text, note: note === text ? '' : note }
}

export const cantLines = (rows: readonly CantRowView[]): CantLine[] => rows.map(cantLine)

export const SAY = {
  setup_card: 'Here’s what I understood.',
  setupCrossed: 'Here’s what I understood.',
  alreadyHave: 'You already have this one.',
  part: 'Here’s what I understood.',
  cant: 'I can’t do that yet.',
  cantWithAlternative: 'I can’t do all of that, but I can set up something close.',
  which_software: 'Which software should I watch?',
  refused: 'I can’t do that part.',
  nothingNeeds: 'Nothing needs you right now.',
} as const

/** Who is asking: an Operator sets up and changes workflows, and anyone else asks questions only (ADR 0043). */
export type Asker = 'operator' | 'approver'

/** The software a question answer offers actions on, which only an Operator gets. With some, the answer leads a card. */
export const questionActions = (reply: QuestionReply, asker: Asker): readonly string[] => (asker === 'operator' ? (reply.about_software ?? []) : [])

/**
 * Answers that are only words, drawn as a message with the Planner's name on it (the sketch's `.mb`). Every other answer leads its
 * cards with its sentence and no name (`.mcard`), a question answer with actions included.
 */
export function wordsOnly(reply: PlannerReply, asker: Asker): boolean {
  if (reply.answer === 'discovery' || reply.answer === 'discovery_created') return true
  if (reply.answer === 'question') return questionActions(reply, asker).length === 0
  if (reply.answer === 'pause' || reply.answer === 'resume') return reply.choices.length === 0
  if (reply.answer === 'n8n') return true
  // A draft with its card leads the card. Only a refusal is words.
  if (reply.answer === 'draft_started') return reply.drafted_id === null
  if (reply.answer === 'remove_software') return reply.matches.length === 0
  // A free reply is the Planner's own words, with its chips or button under them inside the same message.
  return reply.answer === 'reply' || reply.answer === 'operators' || (reply.answer === 'offline' && asker === 'approver')
}

/** Who fronts an answer: the AI troubleshooter owns the run card, and the Planner every other answer. */
export const whoOf = (reply: PlannerReply): 'planner' | 'troubleshooter' => (reply.answer === 'why_stopped' ? 'troubleshooter' : 'planner')

/**
 * The offline answer to someone who isn’t an Operator: one line, with no place to start and nothing only an Operator can do. Only an
 * Admin changes Settings (ADR 0069), so it names an Admin. While the provider fails the model’s calls, the platform words it for
 * whoever asked, in what Settings, AI model says (#476).
 */
const APPROVER_OFFLINE: Readonly<Record<Exclude<OfflineReply['why'], 'model_failing'>, string>> = {
  no_model: 'I can’t answer questions until an AI model is connected. An Admin can connect one in Settings.',
  model_refused: 'The AI model refused the call, so I can’t answer questions just now. An Admin can check it in Settings.',
  too_slow: 'The Planner took too long to read your question. Try again in a moment.',
  trouble: 'The Planner couldn’t read your question just now. Try again in a moment.',
}

/**
 * An Operator’s second failed read in a row of the same words (C16). Only the chat knows it is the second, so these words are the
 * Portal’s. They point at Change it first, which leads then, and still offer Try again. Like the platform’s line for the first, they
 * say only what holds for every offline answer: nothing was saved, started or sent.
 */
export const OFFLINE_AGAIN: Readonly<Record<'too_slow' | 'trouble', string>> = {
  too_slow: 'The Planner took too long again. Nothing was saved, started or sent. You can change your words first, or try them again.',
  trouble: 'The Planner couldn’t read your task again. Nothing was saved, started or sent. You can change your words first, or try them again.',
}

/** A pause or a resume the platform carried out, or that found the workflow already that way. */
export const switchedSay = (answer: 'pause' | 'resume', name: string, already: boolean): string => {
  if (answer === 'pause') return already ? `${name} is already paused.` : `Paused ${name}. It won’t start a new run until you resume it.`
  return already ? `${name} is already on.` : `${name} is on again.`
}

/** What pausing or resuming the Software watchlist does, beside its chip: it holds every software’s check. */
export const watchlistSwitchNote = (answer: 'pause' | 'resume'): string =>
  answer === 'pause' ? 'Pausing the Software watchlist stops the checks of every software on it.' : 'Turning the Software watchlist back on checks every software on it again.'

const withoutArticle = (words: string): string => words.replace(/^(?:the|my|our|that|this)\s+/i, '')

function switchSay(reply: PauseReply | ResumeReply): string {
  if (reply.use_case_id !== null && reply.name !== null) return switchedSay(reply.answer, reply.name, reply.already)
  if (reply.missing !== null) return `You don’t have a workflow called “${withoutArticle(reply.missing)}”.`
  return reply.choices.length > 0 ? 'Which workflow?' : 'You have no workflows yet.'
}

/** A can’t its registry entry says in one line, drawn as its own card. Any other can’t is a row on the What I can’t do yet card. */
export const oneLine = (row: CantRowView): boolean => row.needs !== null && (row.instead ?? null) !== null

export const watchlistSay = (software: string | null, listed: boolean): string => {
  if (software === null) return 'That belongs on the Software watchlist, which checks the software on it for new releases.'
  return listed
    ? `${software} is already on the Software watchlist.`
    : `${software} is software, so it belongs on the Software watchlist, which checks the software on it for new releases.`
}

/** When the Software watchlist checks, as its page says it: "every Monday at 9:00", with the zone when it is not the team's. */
export const watchlistRunsWords = (schedule: Pick<ScheduleView, 'day' | 'at' | 'time_zone'>): string => {
  const zone = scheduleZoneName(schedule.time_zone)
  return `${repeatWords(schedule)}${zone ? ` ${zone}` : ''}`
}

/** A time of their own in the schedule words ("every day at 9:00"), or in their own words when they don't name both how often and when. */
export function askedRunsWords(said: string): string {
  const when = readWhen(said)
  const schedule = when.often !== '' && when.at !== '' ? scheduleOf(when) : null
  return schedule ? repeatWords(schedule) : lowerFirst(said.trim())
}

/** A watched software's card beside a time of its own: the Software watchlist checks every software it holds on its one schedule. */
export const ownTimeSay = (count: number, runs: string): string => `The watchlist checks all ${count} software ${runs}, not each one on its own.`

/** The main button beside it, which asks the Planner to move the whole watchlist to the time they asked. */
export const moveAllLabel = (count: number, asked: string): string => `Check all ${count} ${asked}`

/** Why the Software watchlist starts no check now, in its page's words: paused, or its schedule held. Null while it checks on its own or has no schedule. */
export function notCheckingWords(view: Pick<WatchlistView, 'state' | 'schedule'>): string | null {
  if (view.state === 'paused') return PAUSED_WORDS
  return view.schedule ? heldScheduleWords(view.schedule) : null
}

export interface OwnTimeOffer {
  /** What the card says of the watchlist's one schedule, then why it starts no check now, when it doesn't. */
  readonly says: readonly string[]
  readonly label: string
  /** The old offer's request, which the Planner answers with the change card, so nothing changes until they save it. */
  readonly request: string
  /** Not while the watchlist is paused or held, when moving its time alone starts no check. */
  readonly main: boolean
}

/**
 * A watched software's card beside a time of its own. While the watchlist checks on its own and holds more than one software, the
 * approved words name its schedule and the move. Otherwise the cross's own words stay, naming the schedule only while it runs.
 */
export function ownTimeOffer(ownTime: PartView, view: WatchlistView | null | undefined): OwnTimeOffer {
  const request = watchlistRuns(ownTime.text)
  const runs = checksOnItsOwn(view) ? (view?.schedule ?? null) : null
  const total = view?.software.length ?? 0
  if (runs && total > 1) return { says: [ownTimeSay(total, watchlistRunsWords(runs))], label: moveAllLabel(total, askedRunsWords(ownTime.text)), request, main: true }
  const stopped = view ? notCheckingWords(view) : null
  const line = crossWords(ownTime, { watchlist: runs })
  return { says: stopped === null ? [line] : [line, stopped], label: request, request, main: stopped === null }
}

/** The sketch's watch card, for software not watched yet beside a time of its own (ADR 0053): how to add it, in the sketch's words. */
export interface WatchChoice {
  readonly lead: string
  readonly question: string
  /** Add it and move the whole watchlist to the time asked, keeping its time when the words name none. */
  readonly move: { readonly label: string; readonly schedule: { readonly day: ScheduleView['day']; readonly at: string } }
  readonly keep: string
}

const WEEKDAY_NAMES: Partial<Record<ScheduleView['day'], string>> = {
  monday: 'Monday',
  tuesday: 'Tuesday',
  wednesday: 'Wednesday',
  thursday: 'Thursday',
  friday: 'Friday',
  saturday: 'Saturday',
  sunday: 'Sunday',
}

/** Times of day the schedule can't hold as one time, which `readWhen` doesn't read. */
const UNREAD_TIMES = /\b(?:morning|evening|afternoon|night|tonight)s?\b/i

/** The watch card's words and choices while the watchlist checks on its own. Null otherwise, and the card stays as it was. */
export function watchChoice(name: string, said: string, view: WatchlistView | null | undefined): WatchChoice | null {
  const runs = checksOnItsOwn(view) ? (view?.schedule ?? null) : null
  if (!view || !runs) return null
  // A bare hour, as "at 9", or a time of day it can't read, as "every evening", could be any time: the old offer's edit card
  // asks, never a guess here.
  if (bareHour(said) !== null || UNREAD_TIMES.test(said)) return null
  const when = readWhen(said)
  // The watchlist checks on its one schedule, so words for no schedule leave the card as it was.
  if (when.often === 'manual' || (when.often === '' && when.at === '')) return null
  // The day read, or the watchlist's own for a time alone, as "at 5pm". Its time stays only when the words name none.
  const read = when.often === '' ? null : (scheduleOf(when)?.day ?? null)
  const day = read ?? runs.day
  const clock = when.at === '' ? null : clockWords(when.at)
  const slot = (named: Day | null) => [named === null ? null : everyWords(named), clock].filter((part) => part !== null).join(' at ')
  const total = view.software.length
  const move = { label: `Add it, and check all ${String(total + 1)} ${slot(day)}`, schedule: { day, at: when.at === '' ? runs.at : when.at } }
  const weekly = WEEKDAY_NAMES[runs.day]
  return {
    lead: `${name} isn’t on your Software watchlist yet. The watchlist is a workflow that checks ${String(total)} software, ${watchlistRunsWords(runs)}, and you asked for ${slot(read)}.`,
    question: `How should I add ${name}?`,
    move,
    keep: weekly ? `Add it, keep ${weekly}s` : 'Add it, keep the same days',
  }
}

/** The line when the watch card's move can't be made, because Add didn't finish: the watchlist keeps its own schedule. */
export const stillChecksWords = (view: Pick<WatchlistView, 'schedule'>): string | null =>
  view.schedule ? `The watchlist still checks ${watchlistRunsWords(view.schedule)}.` : null

/** The sketch's line once the watch card's change is saved. */
export const watchSavedWords = (version: number, total: number, runs: string): string => `Saved as version ${String(version)}. The Software watchlist checks ${String(total)} software, ${runs}.`

/** The Planner's release words, as its `RELEASE_ROOTS`: a request with one asks about the version or the releases. */
const VERSION_WORD = /\b(?:versions?|releas(?:e|es|ed|ing)|upgrad(?:e|es|ed|ing)|patch(?:es|ed|ing)?)\b/i

/**
 * The software card's line for software the watchlist doesn't hold. Why the version they run isn't known fits only a question about
 * the version. Asked to add, watch or keep track of it, it isn't on the watchlist yet, and that is all.
 */
export const unwatchedSay = (word: string): string => (VERSION_WORD.test(word) ? 'It isn’t on the watchlist, so I don’t know which version you run.' : 'It isn’t on the watchlist yet.')

/** The most names a sentence lists before it counts the rest. */
const NAMED = 8

/** What the Watchlist holds, for a name it doesn’t hold. */
function heldWords(names: readonly string[]): string {
  if (names.length === 0) return 'Your Watchlist is empty.'
  if (names.length <= NAMED) return `It holds ${andList(names)}.`
  return `It holds ${names.slice(0, NAMED).join(', ')} and ${names.length - NAMED} more.`
}

/** Software to take off the Watchlist: the one match, a choice of several, or what it holds when the name isn’t on it. */
export function removeSay(reply: RemoveSoftwareReply): string {
  const [only, ...others] = reply.matches
  if (only === undefined) return `${reply.software} isn’t on your Watchlist. ${heldWords(reply.watched)}`
  if (others.length > 0) return `More than one software on your Watchlist could be ${reply.software}. Which one should I remove?`
  return `Remove ${only.name} from the Watchlist? It won’t be checked any more.`
}

/** “Set up another workflow”: the sentence counts the places to start it shows, so the words and the chips never disagree. */
export const ideasSay = (places: number): string =>
  places === 0 ? 'I have no places to start to suggest right now. Tell me what you would like.' : places === 1 ? 'Here is a place to start. Pick it, or tell me something else.' : `Here are ${places} places to start. Pick one, or tell me something else.`

export const needsSay = (total: number): string => (total === 0 ? SAY.nothingNeeds : `${count(total, 'thing')} ${total === 1 ? 'needs' : 'need'} you.`)

/**
 * What the card knows that the reply alone does not: its plan and the finder's answer, or the count the card itself works out as it
 * changes. The lead above the card and the card's footer count with the same function.
 */
export interface CardState {
  readonly plan: PlanView | null
  readonly matches: readonly RepoChoice[]
  readonly open?: number
}

/** The lead above a set-up card says how many parts are still open, as the card's footer counts them (25 Nov). */
function leadWords(lead: string, reply: { readonly name: string; readonly rows: readonly UnderstoodRowView[]; readonly parts: readonly PartView[] }, card?: CardState): string {
  const open = card?.open ?? openPartsFor(cardFrom(reply.name, reply.rows, '', reply.parts), card?.plan ?? null, card?.matches ?? [])
  return open === 0 ? lead : open === 1 ? `${lead} Pick the missing part.` : `${lead} Pick the ${String(open)} missing parts.`
}

/**
 * The sentence for an answer the Planner reply alone decides. The state answers, the person’s decisions, the requests to decide,
 * who makes changes and the edit card are filled in from the platform as it is now. `again` marks a second failed read in a row of the
 * same words (failedAgain in threadState).
 */
export function sayOf(reply: PlannerReply, asker: Asker = 'operator', card?: CardState, again = false, update: string | null = null): string | null {
  switch (reply.answer) {
    case 'discovery':
      return reply.message || null
    case 'discovery_created':
      return `I created the draft “${reply.name}”. It’s off. Nothing has run.`
    case 'setup_card':
      if (reply.ticket && !reply.also) {
        if (update) return update
        return reply.ticket.reminder
          ? 'The plan is for one reminder ticket.'
          : 'Should this be a reminder or a summary of existing tickets?'
      }
      // Once Set up another draws the set-up card, the lead follows the card.
      if (reply.similar && card === undefined) return SAY.alreadyHave
      if (!card && suggestsReleaseTicket(reply.rows)) return 'A separate release check includes a Jira ticket.'
      if (reply.parts.some((part) => part.mark === 'cant')) return leadWords(SAY.setupCrossed, reply, card)
      return update ?? leadWords(SAY.setup_card, reply, card)
    case 'part':
      return leadWords(SAY.part, reply, card)
    case 'cant':
      if (cantOnCard(reply)) return SAY.setupCrossed
      // “Something close” only leads a card that sets something up. A watch offer leads with its own sentence.
      if (reply.alternative && (reply.alternative.answer === 'watchlist' || reply.cant.every((row) => row.needs === null))) return sayOf(reply.alternative)
      if (reply.alternative) return SAY.cantWithAlternative
      return reply.cant.filter((row) => row.needs !== null).every(oneLine) ? null : SAY.cant
    case 'watchlist':
      return watchlistSay(reply.software, reply.already_listed !== null)
    case 'which_software':
      return SAY.which_software
    case 'refused':
      return reply.reason === 'approval_switch' ? null : SAY.refused
    case 'pause':
    case 'resume':
      return switchSay(reply)
    case 'remove_software':
      return removeSay(reply)
    case 'explain':
    case 'abilities':
    case 'ideas':
    case 'didnt_follow':
      return null
    case 'offline':
      if (asker !== 'operator') return reply.why === 'model_failing' ? reply.message : APPROVER_OFFLINE[reply.why]
      return again && (reply.why === 'too_slow' || reply.why === 'trouble') ? OFFLINE_AGAIN[reply.why] : reply.message
    case 'question':
    case 'reply':
      return reply.text
    case 'n8n':
      return reply.said
    case 'draft_started':
      return reply.drafted_id === null ? (reply.refused ?? 'I couldn’t start that draft.') : null
    case 'edit':
    case 'check_workflows':
    case 'why_stopped':
    case 'needs_me':
    case 'operators':
    case 'decided':
    case 'decide':
      return null
  }
}

/**
 * What the status region reads for an answer: its sentence, or for an ask to turn approval off the crossed part's note, which is all that
 * answer says. Without it the region would keep the sentence of the answer before.
 */
export function readOut(reply: PlannerReply, sentence: string | null): string | null {
  if (reply.answer === 'discovery') return [sentence, reply.question, reply.review_id ? 'Review your plan before creating a draft.' : null].filter(Boolean).join(' ')
  if (sentence !== null || reply.answer !== 'refused') return sentence
  return reply.parts.find((part) => part.mark === 'cant')?.note ?? null
}

/** The button that sends a free reply’s offer. It says the request itself, so what they tap is exactly what is sent. */
export const offerLabel = (request: string): string => `Try ${quote(request.trim())}`

/** The server has already refused self-approval. A standalone permission question needs
 * the rule in plain words. Never hide another clause or a recovery action for a mixed task. */
export function ownWorkQuestion(reply: PlannerReply, typed: string): string | null {
  if (reply.answer !== 'refused' || reply.reason !== 'own_work' || reply.rest || !reply.said) return null
  if (reply.parts.length !== 1 || reply.parts[0]?.reason !== 'own_work' || reply.parts[0].mark !== 'cant') return null
  const question = typed.trim().replace(/[?!.]+$/, '').trimEnd()
  if (!question.endsWith(reply.said)) return null
  const lead = question.slice(0, -reply.said.length).trim()
  if (!/^(?:(?:can|may|could|should) (?:I|we)|(?:would|will) (?:I|we) be (?:allowed|able) to|(?:am I|are we) allowed to)$/i.test(lead)) return null
  return 'No. You can’t approve your own work. If approval is needed, another Approver must review it.'
}

/** What a refusal can do next. The words after the unsafe part go back to the Planner, never straight to a set-up (they can ask for more). */
export interface RefusalNext {
  readonly rest: string | null
}

export function refusalNext(reply: { readonly rest: string }): RefusalNext {
  const rest = reply.rest.trim()
  return { rest: rest === '' ? null : rest }
}

export const SAY_ANOTHER_WAY = 'If you meant something else, say it another way.'

/** Check my workflows: one sentence from the same rows the Workflows list draws. Someone who isn’t an Operator reads the team’s. */
export function workflowsSay(rows: readonly Row[], asker: Asker = 'operator', typed = ''): string {
  if (rows.length === 0) return asker === 'operator' ? 'You have no workflows yet.' : 'There are no workflows yet. Operators set them up.'
  const stopped = rows.filter((row) => row.useCase.last_run?.state === 'failed').length
  const waiting = rows.filter((row) => row.useCase.last_run?.state === 'awaiting_approval').length
  const paused = rows.filter((row) => row.useCase.state === 'paused').length
  const off = rows.filter((row) => row.useCase.state === 'changed_outside').length
  // Counted from the same fact the row's Running pill reads, so the sentence never says more than the rows show.
  const running = rows.filter((row) => isRunning(row.useCase.last_run)).length
  const parts = [
    stopped > 0 ? `${stopped} stopped` : null,
    waiting > 0 ? `${waiting} ${waiting === 1 ? 'is' : 'are'} waiting for approval` : null,
    paused > 0 ? `${paused} ${paused === 1 ? 'is' : 'are'} paused` : null,
    off > 0 ? `${off} ${off === 1 ? 'was' : 'were'} turned off` : null,
    running > 0 ? `${running} ${running === 1 ? 'is' : 'are'} running` : null,
  ].filter((part) => part !== null)
  const choose = rows.length > 1 && /\b(?:workflow|is it)\b/i.test(typed)
  const status = parts.length > 0 ? parts.join(', ') + '.' : choose ? '' : 'None needs you.'
  const total = `${asker === 'operator' ? 'You have' : 'The team has'} ${count(rows.length, 'workflow')}.`
  return [total, status, choose ? 'Select a workflow below to check its run status.' : ''].filter(Boolean).join(' ')
}

// A test run says nothing about whether the live version is running.
function currentRun({ last_run: last, state }: UseCaseView): string | null {
  if (!last) return null
  if (isRunning(last)) {
    if (last.test) return 'A test run is in progress.'
    return state === 'on' ? 'It’s running now.' : 'A run that started earlier is still in progress.'
  }
  if (last.state === 'awaiting_approval') {
    if (last.test) return 'A test run is waiting for approval.'
    return state === 'on' ? 'It’s waiting for approval.' : 'An earlier run is waiting for approval.'
  }
  return null
}

/** The latest run and the next trigger are separate. Pausing a workflow doesn’t stop a run already in progress.
 * The name stays in the workflow row, separate from the Planner’s words. */
export function oneWorkflowSay(useCase: UseCaseView, now: Date, nameOf: NameOf, asker: Asker = 'operator', step: string | null = null): string {
  const current = currentRun(useCase)
  const last = lastRunLine(useCase, now, nameOf)
  const ran = useCase.last_run ? `${last.charAt(0).toUpperCase()}${last.slice(1).replace(/[.!?]+$/, '')}.` : 'It hasn’t run yet.'
  if (useCase.state !== 'on') {
    const life = useCase.state === 'draft' ? 'a draft' : lifeWords(useCase.state).toLowerCase()
    const why = useCase.state === 'changed_outside' ? ` ${turnedOffWhy(useCase, asker === 'operator', step)}` : ''
    return `This workflow is ${life}.${why} ${current ?? ran}`
  }

  const at = useCase.next_run_at
  const next = at && Date.parse(at) > now.getTime() ? at : null
  const said = nextRunWords({ ...useCase, next_run_at: next }, now)
  if (said === NOT_RUNNING) return `${current ?? ran} The next run is blocked. Open the workflow below to see why.`
  if (current) return current

  const lead = !useCase.last_run
    ? 'It’s switched on, but it hasn’t run yet.'
    : useCase.last_run.test || useCase.last_run.state === 'skipped'
      ? `It’s switched on. ${ran}`
      : `It’s switched on, but it isn’t running right now. ${ran}`
  if (said === RUN_NOW_ONLY) {
    const manual = asker === 'operator' ? 'It only runs when you press Run now.' : 'It runs only when an Operator presses Run now.'
    return `${lead} ${manual}`
  }
  if (next) return `${lead} Next run: ${said}.`
  if (useCase.schedule) return `${lead} It’s set for ${watchlistRunsWords(useCase.schedule)}. I can’t confirm the next run.`
  return `${lead} I can’t confirm when it will start. Open the workflow below to check.`
}

export interface CapabilityGroups {
  readonly can: readonly CapabilityView[]
  readonly setup: readonly CapabilityView[]
}

/**
 * The lists Home shows without being asked, split by the state the platform gave each entry. They hold what the platform can do
 * (the registry's `focus` mark): the reads and the write our blocks make, the yes in Teams and the drafter, which builds the rest.
 */
export function capabilityGroups(view: CapabilitiesView): CapabilityGroups {
  const all = view.capabilities.filter((entry) => entry.focus)
  return {
    can: all.filter((entry) => entry.state === 'ready'),
    setup: all.filter((entry) => entry.state === 'needs_setup' || entry.state === 'down'),
  }
}

export interface CapabilityCard {
  readonly can: readonly CapabilityView[]
  readonly notYet: readonly string[]
}

/**
 * The chat’s What I can do card: the registry’s `focus` lines, the ones Home’s lists and How it works show, each with the platform’s
 * state, and the short names of what isn’t built yet. One a draft does with our own blocks, as a post in Teams, is built that way, so
 * it is never Not yet (the registry’s `drafter_does`, walk 12 Dec).
 */
export function capabilityCard(view: CapabilitiesView): CapabilityCard {
  const built = (entry: CapabilityView) => entry.state !== 'planned' && entry.state !== 'unsupported'
  return {
    can: view.capabilities.filter((entry) => entry.focus && built(entry)),
    notYet: view.capabilities.flatMap((entry) => (!built(entry) && !entry.drafter_does && entry.short !== null ? [entry.short] : [])),
  }
}

/** A line of the card, in the registry’s short words where it has them. */
export const cardWords = (entry: CapabilityView): string => entry.short ?? entry.plain

export function stateWords(entry: Pick<CapabilityView, 'state'>): string | null {
  switch (entry.state) {
    case 'ready':
      return null
    case 'needs_setup':
      return 'Needs setup'
    case 'down':
      return 'Not answering right now'
    case 'planned':
      return 'Planned'
    case 'unsupported':
      return 'Not on the team’s plan'
  }
}

/** Why an entry is not ready, in the platform’s words. */
export function whyNot(entry: Pick<CapabilityView, 'cant' | 'why' | 'fix'>): string {
  return [entry.why, entry.fix].filter((part): part is string => part !== null && part.trim() !== '').join(' ')
}

/** The starting points “Set up another workflow” offers: the platform’s examples that set something up, which it already vouches for. */
export function startingPoints(view: CapabilitiesView): readonly string[] {
  return view.examples.filter((example) => example.kind !== 'learn').map((example) => example.text)
}

/** How to start uses the same button labels as the two cards. The evaluation mirrors this
 * presentation in evals/anything.py. */
export const START_LEAD = 'I can help you turn a task you repeat into a workflow. You’ll see a draft before it goes live.'

export function startSteps(view: CapabilitiesView): readonly string[] {
  const example = startingPoints(view)[0]
  const teams = view.capabilities.some((entry) => entry.id === 'teams.ask' && entry.state === 'ready')
  const notice = teams ? ' Approvers get a notice in Teams and decide in the Portal.' : ''
  return [
    example === undefined ? 'Describe the task in your own words.' : `Describe the task in your own words, like “${example}”.`,
    `Check the plan and tell me what to change. Choose ${setUpWords()} to save a draft.`,
    `Look for Ask an Approver. This step can pause every run or only runs above a record limit. Without it, runs don’t wait for approval.${notice}`,
    `When you’re ready, choose ${SEND_FOR_APPROVAL}. If approval isn’t required, the button says ${DEPLOY_TO_LIVE_NOW}.`,
  ]
}
