import { useContext, useState, type ReactNode } from 'react'
import { Link } from '../../ui/Link'
import type { AbilitiesReply, CantReply, CantRowView, CapabilitiesView, FreeReply, OfflineReply, PartReply, PartView, PauseReply, PlannerReply, QuestionReply, ResumeReply, SetupCardReply, SwitchChoice, WatchlistReply, WatchlistView, WatchPart } from '../../api/types'
import { useErrorWords } from '../../api/context'
import { useCapabilities } from '../../api/plannerQueries'
import { useMoveWorkflow } from '../../api/workflowQueries'
import { Button, ButtonLink, buttonClassName } from '../../ui/Button'
import { cx } from '../../ui/cx'
import { Pill } from '../../ui/Pill'
import { Card, CardFold } from '../../ui/Card'
import { OpenButton } from '../../ui/OpenItem'
import { useMe, useWatchlist } from '../../api/queries'
import { canChangeSettings, isApprover, isOperator } from '../../api/me'
import { useHome } from '../../api/homeQueries'
import { useStartTour } from '../../tour/TourProvider'
import { approvalNeedsOf, openPathOf } from './home'
import { sentenceFor, softwarePath, stateOf, upgradeTicketWords } from '../software/software'
import { AskTheTeam } from './AskTheTeam'
import { useAsker } from './asker'
import { cantLines, capabilityCard, cardWords, notCheckingWords, offerLabel, oneLine, ownTimeOffer, questionActions, refusalNext, SAY_ANOTHER_WAY, START_LEAD, startingPoints, startSteps, stateWords, switchedSay, unwatchedSay, watchChoice, watchlistRunsWords, watchlistSwitchNote, type Asker, type WatchChoice } from './answers'
import { cardFrom, removeStep, upperFirst } from './card'
import { asksOnCard, cantOnCard, crossesInstead, crossesOnCard, followedNothing, isOwnTime, onlyOwnTime, ownTimeOnCard } from './parts'
import { PartsList, type Part } from './PartsList'
import { SetupCard, type CardStart } from './SetupCard'
import { AskPlanner, CardLive, NewestAnswer, useMainButton } from './primary'
import { TicketCard } from './TicketCard'
import { AddToWatchlist, WhichSoftware } from './WatchlistCard'
import { SoftwareActions } from './WatchlistActions'
import { ExplainAnswer } from '../explain/ExplainAnswer'
import { RemoveSoftwareAnswer } from './RemoveSoftware'
import { AnyBlockLink } from '../drafted/AnyBlockLink'
import { workflowPath } from '../workflows/workflow'
import { usePlanner } from './ChatProvider'
import { PlanQuestion } from './PlanView'
import { HandsOver } from './handOver'
import { readFailed, type ReadRetry } from './threadState'
import { DraftedCard } from '../drafted/DraftedCard'
import { BookingEdit } from '../drafted/DraftParts'
import partsStyles from './PartsList.module.css'
import styles from './Planner.module.css'

/** What a card can ask the page to do. Both go through the Planner or the box, so nothing here reaches a set-up on its own. */
export interface Page {
  /** Sends words to the Planner as a new question. */
  readonly ask: (text: string, retryRead?: ReadRetry) => void
  /** Puts words back in the box for the person to change. */
  readonly edit: (text: string) => void
  readonly restoreRequest?: (draftedId: string) => void
  /** Puts focus back in the box, as when they back out of a card. */
  readonly box: () => void
}


/** The parts of a reply, with each can’t row of a part answer kept as a cross even if no part names it, so none is dropped. */
function partsOf(reply: SetupCardReply | PartReply): readonly PartView[] {
  if (reply.answer !== 'part' || reply.parts.some((part) => part.reason === 'cant_do')) return reply.parts
  const crosses = cantLines(reply.cant).map((line): PartView => ({ text: line.text, mark: 'cant', reason: 'cant_do', note: line.note || null, choices: [] }))
  return [...reply.parts, ...crosses]
}

/** An answer inside another keeps the whole request’s crosses that `keep` picks, so its card still marks them and keeps them as left out. */
const withCrosses = <T extends PlannerReply>(inner: T, outer: PlannerReply, keep: (part: PartView) => boolean): T => ({ ...inner, parts: outer.parts.filter(keep) })

/** A set-up card from the Planner’s rows and parts. The person’s own words go with it, so a saved draft keeps them. */
export function startOf(reply: SetupCardReply | PartReply, typed: string, offered = false): CardStart {
  const read = cardFrom(reply.name, reply.rows, reply.request ?? typed, partsOf(reply))
  const form = reply.constraints?.length ? { ...read, constraints: reply.constraints } : read
  return { form: reply.ask_before_writes === false ? removeStep(form, true, true) : form, plan: null, draftId: null, similar: reply.similar, offered }
}

/** A set-up card, and a part answer as one: what it can’t do is a cross on the card itself, with Ask the team. */
export function SetupCardAnswer({ reply, typed, anyBlock }: { reply: SetupCardReply | PartReply; typed: string; anyBlock?: ReactNode }) {
  const ask = useContext(AskPlanner)
  const planner = usePlanner()
  if (planner) return <AnyBlockLink words={reply.draft_words ?? reply.request ?? typed} />
  if (reply.answer === 'setup_card' && reply.ticket && !reply.also) return <TicketCard reply={reply} />
  const canCorrect = reply.answer === 'setup_card' && (reply.chat_editable ?? !!reply.request) && !reply.also
  return <SetupCard start={startOf(reply, typed)} anyBlock={anyBlock} correctPlan={canCorrect ? ask : null} />
}

/**
 * A can’t the registry says in one line: the line as the head, what they have instead under it, and Ask the team. Even what the
 * platform won’t do gets Ask the team, so no can’t is ever bare (ADR 0047): the team can still hear that someone needs it.
 */
function OneLineCant({ row, typed }: { row: CantRowView; typed: string }) {
  const why = row.unsupported ? 'It won’t do this' : 'It can’t do this yet'
  return (
    <Card title={row.note.replace(/\.$/, '')} foot={<AskTheTeam capability={row.system ?? row.text} starter={`I asked the Planner for: ${typed}\n\n${why}: ${row.text}`} />}>
      <p className="muted">{row.instead}</p>
    </Card>
  )
}

/**
 * A can’t answer names only a place the platform can’t send to. Anything else it can’t do, or a clause it didn’t follow, is a
 * cross on the card that sets up the part it can (spec 6.3 and 6.5). A can’t the registry says in one line gets a card of its own.
 */
export function CantAnswer({ reply, typed }: { reply: CantReply; typed: string }) {
  const alternative = reply.alternative
  const planner = usePlanner()
  if (!planner && cantOnCard(reply) && alternative?.answer === 'setup_card') return <SetupCard start={startOf(withCrosses(alternative, reply, crossesOnCard), typed)} />
  // A time of its own is said on the watched software's card, or above software not watched yet, so never on this card too.
  const named = reply.cant.filter((row) => row.needs !== null && !isOwnTime(reply, row))
  const missing = named.filter((row) => !oneLine(row))
  const rows = cantLines(missing)
  const system = missing.find((row) => row.system)?.system
  const card = alternative?.answer === 'setup_card' ? <SetupCard start={startOf(withCrosses(alternative, reply, crossesInstead), typed, true)} /> : null
  const watch = alternative?.answer === 'watchlist' ? <WatchlistAnswer reply={withCrosses(alternative, reply, asksOnCard)} typed={typed} ownTime={ownTimeOnCard(reply)} /> : null
  // With no can’t of its own, the card would be empty: the clauses it didn’t follow are drawn above it.
  if (named.length === 0) return card ?? watch
  return (
    <>
      {named.filter(oneLine).map((row) => (
        <OneLineCant key={row.text} row={row} typed={typed} />
      ))}
      {rows.length > 0 ? (
        <Card
          title="What I can’t do yet"
          foot={
            <AskTheTeam
              capability={system ?? rows[0]?.text ?? 'something new'}
              label={system ? 'Ask the team' : featureLabel(rows.map((row) => row.note).join(' '))}
              starter={`I asked the Planner for: ${typed}\n\nIt can’t do this yet: ${rows.map((line) => line.text).join('; ')}`}
              secondary={alternative !== null}
            />
          }
        >
          <ul className={styles['lines']}>
            {rows.map((line) => (
              <li key={line.text}>
                <b>{line.text}</b>
                {line.note ? <span className={styles['note']}>{line.note}</span> : null}
              </li>
            ))}
          </ul>
        </Card>
      ) : null}
      {card ? (
        <>
          <h3 className={styles['altHeading']}>What I can do instead</h3>
          {card}
        </>
      ) : null}
      {watch}
    </>
  )
}

/**
 * The sketch's software card: a watched software's name, its pill and where it stands, in the watchlist's own words, or that it
 * isn't on the watchlist yet, with Watch it. Asked about its version, it also says the version they run isn't known. Watch it adds
 * it to the Software watchlist, which is where watched software lives here, after finding its GitHub project.
 *
 * The card ticks each part of the request the watchlist does itself, for software not watched yet too, where Watch it brings
 * them. Beside a time of its own, a watched software's card says the watchlist's one schedule, and its button asks the Planner to
 * move the whole watchlist: the Planner answers with the edit card, so nothing changes until they save it.
 */
function SoftwareCard({ name, listed, word, covers, ownTime }: { name: string; listed: WatchlistReply['already_listed']; word: string; covers: readonly WatchPart[]; ownTime: PartView | null }) {
  const main = useMainButton()
  const operator = useAsker() === 'operator'
  const ask = useContext(AskPlanner)
  const watchlist = useWatchlist({ enabled: listed !== null || covers.length > 0 })
  const [watching, setWatching] = useState(false)
  const view = watchlist.data
  const row = listed ? view?.software.find((software) => software.id === listed.software_id) : undefined
  const state = row ? stateOf(row) : null
  const parts = <PartsList parts={coveredParts(covers, view)} short />
  if (listed) {
    const offer = ownTime ? ownTimeOffer(ownTime, view) : null
    const move = offer && operator && ask ? { ...offer, send: () => ask(offer.request) } : null
    return (
      <Card
        title={row?.name ?? listed.name}
        pill={
          state ? (
            <Pill tone={state.tone}>{state.words}</Pill>
          ) : undefined
        }
        actions={
          <>
            {move ? (
              <button type="button" className={cx(buttonClassName(move.main ? main : 'secondary'), partsStyles['offer'])} onClick={move.send}>
                {move.label}
              </button>
            ) : null}
            <OpenButton variant={move?.main ? 'secondary' : main} item={{ kind: 'software', id: listed.software_id }} to={softwarePath(listed.software_id)}>
              Open it
            </OpenButton>
          </>
        }
      >
        <p>{row ? sentenceFor(row) : `${listed.name} is on the Software watchlist.`}</p>
        {parts}
        {offer?.says.map((said) => <p key={said}>{said}</p>)}
      </Card>
    )
  }
  const choice = ownTime ? watchChoice(name, ownTime.text, view) : null
  if (choice) return <WatchCard name={name} choice={choice} parts={parts} operator={operator} />
  // While the watchlist doesn't check on its own, a time of its own keeps its cross's words and the offer to move the whole watchlist.
  const offer = ownTime ? ownTimeOffer(ownTime, view) : null
  const move = offer && operator && ask ? { ...offer, send: () => ask(offer.request) } : null
  return (
    <Card
      title={name}
      actions={
        operator && (move || !watching) ? (
          <>
            {move ? (
              <button type="button" className={cx(buttonClassName('secondary'), partsStyles['offer'])} onClick={move.send}>
                {move.label}
              </button>
            ) : null}
            {watching ? null : (
              <Button variant={main} onClick={() => setWatching(true)}>
                Watch it
              </Button>
            )}
          </>
        ) : undefined
      }
    >
      <p className="muted">{unwatchedSay(word)}</p>
      {parts}
      {offer?.says.map((said) => <p key={said}>{said}</p>)}
      {watching ? <AddToWatchlist name={name} /> : null}
    </Card>
  )
}

/**
 * The sketch's watch card (ADR 0053): software not watched yet, beside a time of its own. It asks how to add it: move the whole
 * watchlist to the time asked, or keep its schedule. Either way Add finds its GitHub project first, and nothing changes until Add.
 */
function WatchCard({ name, choice, parts, operator }: { name: string; choice: WatchChoice; parts: ReactNode; operator: boolean }) {
  const main = useMainButton()
  const [picked, setPicked] = useState<'move' | 'keep' | null>(null)
  const questionId = `watch-${name.replace(/\W+/g, '-')}`
  return (
    <Card title={name}>
      <p>{choice.lead}</p>
      {parts}
      {operator && picked === null ? (
        <>
          <p id={questionId}>{choice.question}</p>
          <div className={styles['buttons']} role="group" aria-labelledby={questionId}>
            <Button variant={main} onClick={() => setPicked('move')}>
              {choice.move.label}
            </Button>
            <Button variant="secondary" onClick={() => setPicked('keep')}>
              {choice.keep}
            </Button>
          </div>
        </>
      ) : null}
      {picked ? <AddToWatchlist name={name} then={picked === 'move' ? choice.move.schedule : null} /> : null}
    </Card>
  )
}

/**
 * The rows for the parts of a request the Software watchlist does itself, in the set-up card's words, once the watchlist is read:
 * Then names its project, and When is ticked only while it checks on its own. Paused or held, When says why it starts nothing.
 */
function coveredParts(covers: readonly WatchPart[], view: WatchlistView | null | undefined): Part[] {
  if (!view) return []
  return covers.flatMap((covered): Part[] => {
    if (covered === 'ticket') return [{ key: 'Then', mark: 'ok', label: 'Then', body: upperFirst(upgradeTicketWords(view.ticket_project, true)) }]
    if (!view.schedule) return []
    const stopped = notCheckingWords(view)
    return [{ key: 'When', mark: stopped === null ? 'ok' : 'no', label: 'When', body: stopped ?? upperFirst(watchlistRunsWords(view.schedule)) }]
  })
}

export function WatchlistAnswer({ reply, typed, ownTime = null }: { reply: WatchlistReply; typed: string; ownTime?: PartView | null }) {
  const listed = reply.already_listed
  const main = useMainButton()
  return (
    <>
      {listed || reply.software ? (
        <SoftwareCard name={listed?.name ?? reply.software ?? ''} listed={listed} word={reply.word} covers={reply.covers ?? []} ownTime={ownTime} />
      ) : (
        <Card title="The Software watchlist" actions={<ButtonLink variant={main} to="/software">Open the Software watchlist</ButtonLink>} />
      )}
      <RestOfRequest reply={reply} typed={typed} />
    </>
  )
}

/** The rest of a request that also asks for another workflow, drawn after the answer's own card as a card of its own. */
function RestOfRequest({ reply, typed }: { reply: WatchlistReply | SetupCardReply; typed: string }) {
  if (!reply.also) return null
  return (
    <>
      <p>The rest of your request:</p>
      <NewestAnswer.Provider value={false}>
        <Answer reply={withCrosses(reply.also, reply, asksOnCard)} typed={typed} page={NO_PAGE} />
      </NewestAnswer.Provider>
    </>
  )
}

const NO_PAGE: Page = { ask: () => undefined, edit: () => undefined, box: () => undefined }

function RefusedAnswer({ reply, typed, page }: { reply: Extract<PlannerReply, { answer: 'refused' }>; typed: string; page: Page }) {
  // Once one button is used the card keeps its words and loses both, as the watch card does after its choice.
  const [used, setUsed] = useState(false)
  return <RefusedCard reply={reply} typed={typed} page={page} used={used} onUse={() => setUsed(true)} />
}

export function RefusedCard({ reply, typed, page, used, onUse }: { reply: Extract<PlannerReply, { answer: 'refused' }>; typed: string; page: Page; used: boolean; onUse: () => void }) {
  // Someone who isn't an Operator sets nothing up, so the refusal offers them no set-up with a yes. Their main button is the request
  // to open, drawn under the card.
  const operator = useAsker() === 'operator'
  const { rest } = operator ? refusalNext(reply) : { rest: null }
  const newest = useMainButton()
  const main = operator ? newest : 'secondary'
  // The crossed part above says who changes the approval control and where, so no card says it again.
  if (reply.reason === 'approval_switch') return null
  return (
    <Card
      title="How approvals work"
      actions={
        used ? undefined : (
          <>
            {rest ? (
              <Button
                variant={main}
                onClick={() => {
                  onUse()
                  page.ask(rest)
                }}
              >
                Set up the rest
              </Button>
            ) : null}
            <Button
              variant={rest ? 'secondary' : main}
              onClick={() => {
                onUse()
                page.edit(typed)
              }}
            >
              Say it another way
            </Button>
          </>
        )
      }
    >
      <p>
        You can’t approve your own work. You wrote <q>{reply.said}</q>.
      </p>
      <CardFold summary="Details">
        <p className="muted">{SAY_ANOTHER_WAY}</p>
      </CardFold>
    </Card>
  )
}

/** What someone who isn't an Operator can ask, each a question the Planner answers (ADR 0043). */
export const APPROVER_CAN = ['Show what needs your approval', 'Show exactly what a change will write', 'Show your past decisions'] as const

export const FOLLOWED_NOTHING: Readonly<Record<Asker, string>> = {
  operator: 'I can watch software releases, fix stopped runs and change your workflows.',
  approver: 'I can show what needs your approval, and your past decisions.',
}

function WhatICanDo({ lines, notYet = [] }: { lines: readonly { key: string; text: string; state: string | null }[]; notYet?: readonly string[] }) {
  return (
    <Card title="What I can do">
      <ul className={styles['caps']}>
        {lines.map((line) => (
          <li key={line.key}>
            {line.text}
            {line.state ? <span className={styles['note']}>{line.state}</span> : null}
          </li>
        ))}
      </ul>
      {notYet.length > 0 ? <p className={styles['note']}>Not yet: {notYet.join(', ')}.</p> : null}
    </Card>
  )
}

export function SayItAnotherWay({ typed, page, variant }: { typed: string; page: Page; variant: 'primary' | 'secondary' }) {
  return (
    <Button variant={variant} onClick={() => page.edit(typed)}>
      Say it another way
    </Button>
  )
}

/** The sketch’s I didn’t follow that card: what the role can ask, and the way back to the box to say it another way. Never a bare cross. */
export function DidntFollowCard({ typed, page }: { typed: string; page: Page }) {
  const asker = useAsker()
  const main = useMainButton()
  return (
    <Card
      title="I didn’t follow that"
      actions={<SayItAnotherWay typed={typed} page={page} variant={main} />}
    >
      <p className="muted">{FOLLOWED_NOTHING[asker]}</p>
    </Card>
  )
}

/** How to start: what the app is for, the steps from their words to the yes, then the registry’s examples as chips that ask the Planner for them. */
function HowToStart({ view, page }: { view: CapabilitiesView; page: Page }) {
  const examples = startingPoints(view)
  return (
    <Card title="How to start">
      <p>{START_LEAD}</p>
      <ol className={styles['steps']}>
        {startSteps(view).map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
      {examples.length > 0 ? (
        <div className={styles['chips']} role="group" aria-label="Try one">
          {examples.map((text) => (
            <button key={text} type="button" className={styles['chip']} onClick={() => page.ask(text)}>
              {text}
            </button>
          ))}
        </div>
      ) : null}
    </Card>
  )
}

interface NotLoadedProps {
  readonly list: { readonly isError: boolean; readonly isFetching: boolean; readonly refetch: () => Promise<unknown> }
  readonly failed: string
  readonly loading: string
}

function NotLoaded({ list, failed, loading }: NotLoadedProps) {
  if (!list.isError) {
    return (
      <p className="muted" role="status">
        {loading}
      </p>
    )
  }
  return (
    <>
      <p className="muted" role="status">
        {failed}
      </p>
      <div className={styles['buttons']}>
        <Button loading={list.isFetching} onClick={() => void list.refetch()}>
          Try again
        </Button>
      </div>
    </>
  )
}

/** What I can do, the lines How it works lists with the platform’s state of each, or how to start when that was asked, or that it followed none of the request. */
function AbilitiesAnswer({ reply, typed, page }: { reply: AbilitiesReply; typed: string; page: Page }) {
  const asker = useAsker()
  const nothing = followedNothing(reply)
  const capabilities = useCapabilities({ enabled: asker === 'operator' && !nothing })
  if (nothing) return <DidntFollowCard typed={typed} page={page} />
  if (asker === 'approver') return <WhatICanDo lines={APPROVER_CAN.map((text) => ({ key: text, text, state: null }))} />
  if (!capabilities.data) return <NotLoaded list={capabilities} failed="I couldn’t load what I can do just now." loading="Loading what I can do" />
  if (reply.how_to_start) return <HowToStart view={capabilities.data} page={page} />
  const { can, notYet } = capabilityCard(capabilities.data)
  return <WhatICanDo lines={can.map((entry) => ({ key: entry.id, text: cardWords(entry), state: stateWords(entry) }))} notYet={notYet} />
}

const MOST_CHOICES = 5

/**
 * Which workflow a pause or a resume means, when the words fit several, none, or a watched software’s check, which is the whole
 * Software watchlist. Nothing changed yet: the one they pick is paused or resumed through its own route, and the line says so.
 */
function SwitchChoices({ reply }: { reply: PauseReply | ResumeReply }) {
  const move = useMoveWorkflow()
  const errorWords = useErrorWords()
  const [picked, setPicked] = useState<SwitchChoice | null>(null)
  if (reply.choices.length === 0) return null
  const title = reply.answer === 'pause' ? 'Pause a workflow' : 'Turn a workflow back on'
  if (picked && move.isSuccess) {
    const wanted = reply.answer === 'pause' ? 'paused' : 'on'
    return (
      <Card title={title}>
        <p role="status">{switchedSay(reply.answer, picked.name, picked.state === wanted)}</p>
      </Card>
    )
  }
  const pick = (choice: SwitchChoice) => {
    setPicked(choice)
    move.mutate({ move: reply.answer, useCaseId: choice.use_case_id })
  }
  const shown = reply.choices.slice(0, MOST_CHOICES)
  const more = reply.choices.length - shown.length
  // The sketch's 36 px chips, one per workflow, as on Home.
  return (
    <Card title={title}>
      <div className={styles['chips']}>
        {shown.map((choice) => (
          <button key={choice.use_case_id} type="button" className={styles['chip']} aria-disabled={move.isPending || undefined} onClick={() => !move.isPending && pick(choice)}>
            {choice.name}
          </button>
        ))}
        {more > 0 ? (
          <Link to="/workflows" className={styles['moreChoices']}>
            and {more} more
          </Link>
        ) : null}
      </div>
      {reply.choices.some((choice) => choice.watchlist) ? <p className={styles['note']}>{watchlistSwitchNote(reply.answer)}</p> : null}
      {move.isError ? (
        <p className={styles['problem']} role="alert">
          {errorWords(move.error)}
        </p>
      ) : null}
    </Card>
  )
}

function IdeasAnswer({ page }: { page: Page }) {
  const capabilities = useCapabilities()
  if (!capabilities.data) return <NotLoaded list={capabilities} failed="I couldn’t load the ideas just now." loading="Loading ideas" />
  return (
    <ul className={styles['starters']}>
      {startingPoints(capabilities.data).map((text) => (
        <li key={text} className={styles['starter']}>
          <div>
            <b>{text}</b>
          </div>
          <Button onClick={() => page.ask(text)}>Use this</Button>
        </li>
      ))}
    </ul>
  )
}

/** The page each fallback starter opens. A starter always opens one, so none is drawn without its button (walk, 12 Dec 2026). */
const STARTER_PAGES: Readonly<Record<OfflineReply['starters'][number]['opens'], { readonly to: string; readonly label: string }>> = {
  software_watchlist: { to: '/software', label: 'Open the Software watchlist' },
}

/**
 * The one button to Settings, AI model: Connect a model only while none is, and a check of the one that refuses its calls or whose calls
 * the provider fails (#476). A slow or a failed answer needs nothing there. Only an Admin changes Settings (ADR 0069), so nobody else
 * gets a button they can't use (principle 9): the platform's words tell them to ask an Admin.
 */
const MODEL_BUTTON: Partial<Record<OfflineReply['why'], string>> = { no_model: 'Connect a model', model_refused: 'Check the AI model', model_failing: 'Check the AI model' }

export const TRY_AGAIN = 'Try again'
export const EDIT_FIRST = 'Change it first'

/**
 * The Planner's fallback. When it was slow or failed, Try again sends their exact words again, Change it first puts them back in the
 * box, and the drafter can take the same words, so a timeout never leaves them retyping a long request (review F30). The platform
 * offers no starter then, as nothing ties one to their task (C16). When the same words failed just before, Change it first leads.
 */
export function OfflineAnswer({ reply, typed = '', page = null, again = false, retryRead = null }: { reply: OfflineReply; typed?: string; page?: Page | null; again?: boolean; retryRead?: ReadRetry | null }) {
  const main = useMainButton()
  const admin = canChangeSettings(useMe().data)
  const button = admin ? MODEL_BUTTON[reply.why] : undefined
  const retry = page !== null && typed.trim() !== '' && readFailed(reply)
  return (
    <>
      {retry ? (
        <>
          {retryRead && 'planId' in retryRead ? <p>I kept “{retryRead.name}” in this chat. Try again to ask about that plan.</p> : null}
          {retryRead && 'draftedId' in retryRead ? <p>Try again checks the same draft. It won’t make a change.</p> : null}
          {retryRead && 'answering' in retryRead ? <p>Try again sends your reply to the same booking question.</p> : null}
          <div className={styles['buttons']}>
            {again ? (
              <>
                <Button variant={main} onClick={() => page.edit(typed)}>
                  {EDIT_FIRST}
                </Button>
                <Button onClick={() => page.ask(typed, retryRead ?? undefined)}>{TRY_AGAIN}</Button>
              </>
            ) : (
              <>
                <Button variant={main} onClick={() => page.ask(typed, retryRead ?? undefined)}>
                  {TRY_AGAIN}
                </Button>
                <Button onClick={() => page.edit(typed)}>{EDIT_FIRST}</Button>
              </>
            )}
          </div>
          {retryRead ? null : <AnyBlockLink words={typed} />}
        </>
      ) : null}
      {reply.starters.length > 0 ? (
        <ul className={styles['starters']}>
          {reply.starters.map((starter) => (
            <li key={starter.name} className={styles['starter']}>
              <div>
                <b>{starter.name}</b>
                <span className={styles['note']}>{starter.what}</span>
              </div>
              <ButtonLink to={STARTER_PAGES[starter.opens].to}>{STARTER_PAGES[starter.opens].label}</ButtonLink>
            </li>
          ))}
        </ul>
      ) : null}
      {button ? (
        <div className={styles['buttons']}>
          <ButtonLink variant={main} to="/settings?tab=model">
            {button}
          </ButtonLink>
        </div>
      ) : null}
    </>
  )
}

/** Where each section of a question answer lives. */
const LOOKED_AT = {
  watchlist: { label: 'Software', to: '/software' },
  workflows: { label: 'Workflows', to: '/workflows' },
  // The Workflows page leads with Needs you, the same place the Home tab count leads.
  needs_you: { label: 'Needs you', to: '/workflows' },
} as const

export const NEEDS_YOU_ANCHOR = 'needs-you'

/** The sections a question answer used, each a link to the screen it was read from. */
export function LookedAt({ sections }: { sections: QuestionReply['looked_at'] }) {
  if (sections.length === 0) return null
  return (
    <p className={styles['lookedAt']}>
      <span>Looked at</span>
      {sections.map((section) => (
        <Link key={section} to={LOOKED_AT[section].to}>
          {LOOKED_AT[section].label}
        </Link>
      ))}
    </p>
  )
}

/** A free reply’s choices as the sketch’s 36 px chips. Each is sent to the Planner as the person’s next message. */
export function ReplyChoices({ choices, ask }: { choices: readonly string[]; ask: (text: string) => void }) {
  return (
    <div className={styles['chips']}>
      {choices.map((choice) => (
        <button key={choice} type="button" className={styles['chip']} onClick={() => ask(choice)}>
          {choice}
        </button>
      ))}
    </div>
  )
}

const featureLabel = (text: string) => /\bask the team\b/i.test(text) ? 'Ask the team' : 'Request this feature'

/** The one button under a free reply that can’t: its offer, which says the request it sends, or Ask the team when nothing is close. */
export function ReplyCant({ reply, typed, ask, variant }: { reply: FreeReply; typed: string; ask: (text: string) => void; variant: 'primary' | 'secondary' }) {
  const offer = reply.offer
  if (offer) return <Button variant={variant} onClick={() => ask(offer.request)}>{offerLabel(offer.request)}</Button>
  // Only the server's checked request for this answer may add context to a follow-up.
  const task = reply.request?.trim() || typed
  const question = typed.trim()
  const starter = task !== question && question
    ? `I asked the Planner for “${task}”.\n\nI followed up with “${question}”`
    : `I asked the Planner for: ${task}`
  return <AskTheTeam capability={task} label={featureLabel(reply.text)} starter={starter} secondary={variant === 'secondary'} />
}

/** Only Home supplies a destination. A missing or partial list cannot pick a request. */
function ApproverHelp() {
  const me = useMe().data
  const main = useMainButton()
  const home = useHome()
  const tour = useStartTour()
  if (!isApprover(me) || isOperator(me)) return null
  if (home.isSuccess) {
    const total = home.data.approvals_total + home.data.deploy_approvals.length
    if (total === 0 && tour) return <Button variant={main} onClick={tour}>Take the tour</Button>
    if (total === 1) {
      const requests = approvalNeedsOf(home.data).shown.filter(need => need.kind === 'approval' || need.kind === 'deploy')
      const [one] = requests
      if (one && requests.length === 1) return <ButtonLink variant={main} to={openPathOf(one)}>Review request</ButtonLink>
    }
  }
  return <ButtonLink variant={main} to="/approvals">Open Approvals</ButtonLink>
}

/** What sits under a free reply’s words, one case for each form. The words themselves are drawn as the answer’s sentence, as plain text. */
function FreeReplyAnswer({ reply, typed, page }: { reply: FreeReply; typed: string; page: Page }) {
  const main = useMainButton()
  const live = useContext(CardLive)
  const looked = <LookedAt sections={reply.looked_at} />
  switch (reply.form) {
    case 'answer':
      return reply.approver_help ? <div className={styles['buttons']}><ApproverHelp /></div> : looked
    case 'clarify':
      return (
        <>
          {looked}
          {reply.context !== 'plan' || live ? <ReplyChoices choices={reply.choices} ask={page.ask} /> : null}
        </>
      )
    case 'cant':
      return (
        <>
          {looked}
          <div className={styles['buttons']}>
            <ReplyCant reply={reply} typed={typed} ask={page.ask} variant={main} />
          </div>
        </>
      )
    default:
      return reply.form satisfies never
  }
}

function Dismissable({ children }: { children: (never: () => void) => ReactNode }) {
  const [gone, setGone] = useState(false)
  return gone ? <p className="muted">All right, never mind.</p> : children(() => setGone(true))
}

interface AnswerProps {
  readonly reply: PlannerReply
  readonly typed: string
  readonly page: Page
  readonly focus?: string | null
  /** When the person sent what this answers, so a draft it started counts its time from the press. */
  readonly pressed?: number | null
  /** Whether it is a second failed read in a row of the same words (failedAgain in threadState). */
  readonly again?: boolean
  readonly retryRead?: ReadRetry | null
}

/** The body of one Planner answer, past its sentence. The state answers are in StateAnswers, and the edit card draws its own sentence. */
export function Answer({ reply, typed, page, focus = null, pressed = null, again = false, retryRead = null }: AnswerProps) {
  const asker = useAsker()
  const newest = useContext(NewestAnswer)
  switch (reply.answer) {
    case 'discovery':
      return <PlanQuestion plan={reply} active={newest} />
    case 'discovery_created':
      return <div><ButtonLink to={workflowPath(reply)}>Open draft</ButtonLink></div>
    case 'setup_card':
      return (
        <HandsOver>
          {/* A question the rest's card asks, as how many days, is never asked on this card too. */}
          <SetupCardAnswer reply={reply.also ? withCrosses(reply, reply, (part) => !asksOnCard(part)) : reply} typed={typed} anyBlock={<AnyBlockLink words={reply.draft_words} />} />
          <RestOfRequest reply={reply} typed={typed} />
        </HandsOver>
      )
    case 'part':
      return (
        <HandsOver>
          <SetupCardAnswer reply={reply} typed={typed} anyBlock={<AnyBlockLink words={reply.draft_words} />} />
        </HandsOver>
      )
    case 'cant':
      return (
        <HandsOver>
          <CantAnswer reply={reply} typed={typed} />
          {onlyOwnTime(reply) ? null : <AnyBlockLink words={reply.draft_words} />}
        </HandsOver>
      )
    case 'watchlist':
      return <WatchlistAnswer reply={reply} typed={typed} />
    case 'which_software':
      return <Dismissable>{(never) => <WhichSoftware onNever={never} />}</Dismissable>
    case 'refused':
      return <RefusedAnswer reply={reply} typed={typed} page={page} />
    case 'abilities':
      return <AbilitiesAnswer reply={reply} typed={typed} page={page} />
    case 'pause':
    case 'resume':
      return <SwitchChoices reply={reply} />
    case 'remove_software':
      return <RemoveSoftwareAnswer reply={reply} />
    case 'explain':
      return <ExplainAnswer reply={reply} focus={focus} page={page} />
    case 'ideas':
      return <IdeasAnswer page={page} />
    case 'offline':
      return asker === 'operator' ? <OfflineAnswer reply={reply} typed={typed} page={page} again={again} retryRead={retryRead} /> : null
    case 'question': {
      const names = questionActions(reply, asker)
      if (names.length === 0) return (
        <>
          <LookedAt sections={reply.looked_at} />
          {newest && asker === 'operator' && reply.draft_focus && page.restoreRequest
            ? <BookingEdit id={reply.draft_focus.drafted_id} revision={reply.draft_focus.revision} edit={page.restoreRequest} /> : null}
        </>
      )
      return (
        <Card title={names.length === 1 ? names[0] : 'On your watchlist'}>
          <LookedAt sections={reply.looked_at} />
          <SoftwareActions names={names} named={names.length > 1} />
        </Card>
      )
    }
    case 'reply':
      return <FreeReplyAnswer reply={reply} typed={typed} page={page} />
    case 'didnt_follow':
      return <DidntFollowCard typed={typed} page={page} />
    case 'n8n':
    case 'edit':
    case 'check_workflows':
    case 'why_stopped':
    case 'needs_me':
    case 'operators':
    case 'decided':
    case 'decide':
      return null
    case 'draft_started':
      return reply.drafted_id === null ? null : <DraftedCard draftedId={reply.drafted_id} revision={1} pressed={pressed} restoreRequest={page.restoreRequest} />
  }
}
