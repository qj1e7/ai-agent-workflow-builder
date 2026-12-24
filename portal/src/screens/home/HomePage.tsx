import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { flushSync } from 'react-dom'
import { useSearchParams } from 'react-router'
import { useCacheScope } from '../../api/context'
import { useDrafted } from '../../api/draftedQueries'
import { useHome, type Pager } from '../../api/homeQueries'
import { canChangeSettings, isOperator } from '../../api/me'
import { useCapabilities, useDrafts } from '../../api/plannerQueries'
import { useSweepOnFocus } from '../../api/workflowQueries'
import { useMe, useModelSettings, useUseCase, useWatchlist } from '../../api/queries'
import type { HomeOut, Me, PlannerReply } from '../../api/types'
import { PageHead } from '../../shell/PageHead'
import { tourMark } from '../../tour/mark'
import { Button, ButtonLink } from '../../ui/Button'
import { hasMovedOn } from '../../ui/focus'
import { useMediaQuery } from '../../ui/media'
import { motionAllowed } from '../../ui/motion'
import { Toast } from '../../ui/Toast'
import { PlannerBot, type BotState } from '../../ui/PlannerBot'
import { HeroArt } from './HeroArt'
import { RecentSection } from './RecentSection'
import { whatItCanDoPath } from '../agents/agents'
import { ExamplesDialog } from './ExamplesDialog'
import { restoreDraft } from './card'
import { changeReply } from './edit'
import { NEEDS_YOU_ANCHOR, type Page } from './AnswerCards'
import { CapabilityLists } from './CapabilityLists'
import { approverHeading, approverLine, examplesListOf, needsOf, type Needs, type Suggestion } from './home'
import { NeedsMore } from './panels/NeedsMore'
import { usePagedNeeds } from './usePagedNeeds'
import { NeedsSection, useArrival } from './NeedsSection'
import { NeedsBlock } from './NeedsBlock'
import { SavedDrafts } from './SavedDrafts'
import { ChatView, NEWEST } from './ChatView'
import { foldSender, type Transition } from './fold'
import { useChat } from './ChatProvider'
import { BOX_WORDS, PlannerBox } from './PlannerBox'
import { editPrompt, PlanTools, replyHint } from './PlanTools'
import { PlanStatus } from './PlanView'
import { draftedIn } from './threadState'
import { DRAFT_GONE, DRAFT_UNREAD, draftIsGone, draftedStep, draftVisit, type DraftVisit } from './reopen'
import homeStyles from './Home.module.css'
import styles from './Planner.module.css'

interface HomePageProps {
  /** "Good afternoon, Alice": the small line above Home's question, and the heading while Home can't load. */
  readonly greeting: string
  readonly today: string
  readonly now: Date
}

export function HomePage({ greeting, today, now }: HomePageProps) {
  const home = useHome()
  const loaded = home.data
  return (
    <div className={homeStyles['home']}>
      {loaded && home.isError ? (
        <p className="muted" role="status">
          Could not refresh. Trying again in a moment.
        </p>
      ) : null}
      {loaded ? (
        <HomeBody greeting={greeting} home={loaded} now={now} />
      ) : home.isError ? (
        <>
          <PageHead heading={greeting} lead={today} />
          <p role="alert">Home could not be loaded.</p>
          <Button onClick={() => void home.refetch()}>Try again</Button>
        </>
      ) : (
        <p className="muted" role="status">
          Loading what needs you
        </p>
      )}
    </div>
  )
}

/**
 * One heading for the whole visit, so the shell's focus stays on it. Home draws no heading while it loads, and the shell moves focus to the first one drawn.
 * Each person gets their own Home, so nothing one person had on a card is ever drawn, or saved, for the next.
 */
export function HomeBody({ greeting, home, now }: { greeting: string; home: HomeOut; now: Date }) {
  const me = useMe().data
  const person = useCacheScope()
  return <PlannerHome key={person} greeting={greeting} home={home} now={now} operator={isOperator(me)} admin={canChangeSettings(me)} roles={me?.roles ?? []} />
}

const PHONE = '(max-width: 600px)'

const CHANGE_UNREAD = 'I couldn’t open that workflow just now. Try Change again from its page.'
/** Answers that are a card to work on. Focus goes to the card's heading; any other answer hands it back to the box. */
const CARD_ANSWERS: ReadonlySet<PlannerReply['answer']> = new Set(['setup_card', 'part', 'watchlist', 'edit'])
/** Answers that ask them to type one thing in a field of their own. Focus goes to the field. */
const FIELD_ANSWERS: ReadonlySet<PlannerReply['answer']> = new Set(['which_software'])
/** An Operator's question on Home, day one included (the sketch's heading). */
export const OPERATOR_HEADING = 'What can I help you with today?'
const OFFLINE_HEADING = 'I can’t read new requests until an AI model is connected'
const OFFLINE_LEAD =
  'Without an AI model, the Planner can’t answer questions. The Software watchlist keeps checking for new releases.'
const APPROVER_OFFLINE_HEADING = 'I can’t answer questions until an AI model is connected'
/** Only an Admin changes Settings (ADR 0069), so anyone else is told who connects a model. */
export const ADMIN_CONNECTS = 'An Admin can connect one in Settings.'
const ADMIN_OFFLINE_LEAD = 'You can connect one in Settings.'

/** The note under an offline Home for someone who isn't an Operator, naming the roles they really hold. `admin` is canChangeSettings. */
export function roleNote(roles: Me['roles'], admin: boolean): string | null {
  const approver = roles.includes('approver')
  if (approver && admin) return 'You’re an Approver and an Admin, so you decide on requests and change Settings. Operators set up workflows.'
  if (approver) return 'You’re an Approver, so you decide on requests. Operators set up workflows.'
  if (admin) return 'You’re an Admin, so you change Settings. Operators set up workflows.'
  return null
}

function ConnectModel({ primary }: { primary: boolean }) {
  return (
    <div className={styles['buttons']}>
      <ButtonLink variant={primary ? 'primary' : 'secondary'} to="/settings?tab=model">
        Connect a model
      </ButtonLink>
    </div>
  )
}

/** The fold's view transition: the box glides to the bottom. None when motion is reduced or the browser has none. */
function viewTransition(): Transition | null {
  if (typeof document.startViewTransition !== 'function' || !motionAllowed()) return null
  return (update) => void document.startViewTransition(() => flushSync(update))
}

/**
 * Home, the chat with the Planner (spec 5). An Operator asks for anything. Someone who isn’t an Operator gets the same calm Home with
 * the box for questions only, their three questions under Examples and Needs you in full (spec 5.3). The server refuses them every
 * change, so the Portal only draws no control that changes anything.
 */
function PlannerHome({ greeting, home, now, operator, admin, roles }: { greeting: string; home: HomeOut; now: Date; operator: boolean; admin: boolean; roles: Me['roles'] }) {
  const model = useModelSettings()
  const capabilities = useCapabilities({ enabled: operator })
  const chat = useChat()
  const { thread, text, problem } = chat
  const [folding, setFolding] = useState(false)
  const [sendOne] = useState(() => foldSender(setFolding))
  const [keys, setKeys] = useState(0)
  const boxRef = useRef<HTMLTextAreaElement>(null)
  const focusOn = useRef<number | null>(null)
  const phone = useMediaQuery(PHONE)
  const [params, setParams] = useSearchParams()
  const wanted = operator ? params.get('draft') : null
  const drafts = useDrafts(wanted !== null)
  const reopened = useRef<string | null>(null)
  // Change on a workflow's page lands here with its id in the address, and its edit card joins the chat, made from the workflow itself.
  const changeId = operator ? params.get('change') : null
  const changing = useUseCase(changeId ?? '', changeId !== null)
  const changed = useRef<string | null>(null)
  // A drafted workflow's row on Workflows, and its Sticky Note in n8n, land here with its id, and its newest card joins the chat.
  const draftedId = operator ? params.get('drafted') || null : null
  const reopening = useDrafted(draftedId ?? '')
  const [previousVisit, setPreviousVisit] = useState<DraftVisit | null>(null)
  const addedDrafted = useRef<string | null>(null)
  const writingDrafted = useRef<{ id: string | null } | null>(null)
  /** The draft id the newest card wrote in the address, as opposed to one Resume brought here. */
  const written = useRef<string | null>(null)
  const offline = model.data !== undefined && model.data.active === null
  const empty = thread.messages.length === 0
  const { needs: paged, pager } = usePagedNeeds(home)
  const needs = useMemo(() => paged ?? needsOf(home), [home, paged])
  const arrival = useArrival(needs.shown.map((need) => need.key))
  const watchlist = useWatchlist({ enabled: operator })
  // The platform answers null until the first software is added, which is none watched, not still loading.
  const watching = watchlist.data === undefined ? undefined : (watchlist.data?.software.length ?? 0)
  const examples = useMemo(() => examplesListOf(operator, watching, capabilities.data), [operator, watching, capabilities.data])
  const [showExamples, setShowExamples] = useState(false)
  const { resume, type, setProblem } = chat

  useSweepOnFocus(operator)

  // A row under Saved drafts lands here with the draft's id in the address, and the draft opens as the card it was, after any
  // conversation. The newest card writes its own draft's id there too, and that card is already shown.
  const newest = thread.messages.at(-1)
  const newestDraft = newest ? chat.cardMemory(newest.id).kept()?.draft : undefined
  useEffect(() => {
    if (wanted === null) {
      reopened.current = null
      written.current = null
      return
    }
    if (newestDraft === wanted) {
      written.current = wanted
      return
    }
    if (reopened.current === wanted) return
    // The card that wrote it is still shown above, now that a newer answer came, so the address goes back to the chat.
    if (written.current === wanted) {
      written.current = null
      setParams({}, { replace: true })
      return
    }
    if (!drafts.data || (drafts.isStale && !drafts.isFetchedAfterMount)) return
    reopened.current = wanted
    setParams({}, { replace: true })
    const found = drafts.data.find((saved) => saved.draft_id === wanted)
    const { form, plan } = found ? restoreDraft(found) : { form: null, plan: null }
    if (form !== null && form.rows.length > 0) {
      focusOn.current = thread.last + 1
      resume({ form, plan, draftId: wanted, similar: null, ...(found ? { resumed: found } : {}) })
      return
    }
    setTimeout(() => {
      if (form === null) setProblem(DRAFT_GONE)
      else type(form.text)
      if (!hasMovedOn('page')) boxRef.current?.focus()
    }, 0)
  }, [wanted, newestDraft, drafts.data, drafts.isStale, drafts.isFetchedAfterMount, thread.last, setParams, resume, type, setProblem])

  const { arriveRevision } = chat
  const newestDrafted = newest ? draftedIn(newest) : null
  const otherInAddress = wanted !== null || changeId !== null
  const visit = draftVisit(previousVisit, draftedId, newestDrafted, otherInAddress)
  if (visit !== previousVisit) setPreviousVisit(visit)
  const openingLink = draftedId !== null && visit === null
  useEffect(() => {
    if (addedDrafted.current !== draftedId) addedDrafted.current = null
    if (writingDrafted.current?.id === draftedId || otherInAddress) writingDrafted.current = null
    const step = draftedStep({
      address: draftedId,
      newest: newestDrafted,
      shown: visit?.arrived === true,
      loaded: reopening.data !== undefined,
      error: reopening.error,
      otherInAddress,
    })
    switch (step.do) {
      case 'write':
        if (writingDrafted.current?.id === step.id) return
        writingDrafted.current = { id: step.id }
        setParams({ drafted: step.id }, { replace: true })
        return
      case 'clear':
      case 'gone':
        if (writingDrafted.current?.id === null) return
        writingDrafted.current = { id: null }
        setParams({}, { replace: true })
        if (step.do === 'gone') setProblem(DRAFT_GONE)
        return
      case 'open':
        if (addedDrafted.current === step.id || !reopening.data) return
        addedDrafted.current = step.id
        arriveRevision(step.id, reopening.data.card_revision)
        return
      case 'nothing':
        return
    }
  }, [draftedId, reopening.data, reopening.error, newestDrafted, visit, otherInAddress, setParams, setProblem, arriveRevision])
  // A saved draft or a drafted workflow the platform didn't answer for is still saved: the address keeps it, and Try again reads it again.
  const unread =
    (openingLink && reopening.data === undefined && reopening.isError && !draftIsGone(reopening.error)) ||
    (wanted !== null && drafts.data === undefined && drafts.isError)
  // The query can finish one render before the linked card joins the thread. Keep the
  // first question with that card, including on a cache hit and while reopening a saved form.
  const openingDraft =
    (openingLink && (reopening.isPending || reopening.data !== undefined)) ||
    (wanted !== null && newestDraft !== wanted && (drafts.isPending || drafts.data !== undefined))
  const busy = chat.busy || folding || openingDraft || unread
  const draftNote = openingDraft ? (
    <p role="status">Opening your draft…</p>
  ) : unread ? (
    <div role="alert" className={styles['unread']}>
      <p>{DRAFT_UNREAD}</p>
      <Button onClick={() => void (draftedId !== null ? reopening.refetch() : drafts.refetch())}>Try again</Button>
      <Button onClick={() => setParams({}, { replace: true })}>Continue without this draft</Button>
    </div>
  ) : null

  const { arriveEdit } = chat
  useEffect(() => {
    if (changeId === null) {
      changed.current = null
      return
    }
    if (changed.current === changeId) return
    if (changing.isError) {
      changed.current = changeId
      setParams({}, { replace: true })
      setProblem(CHANGE_UNREAD)
      return
    }
    if (!changing.data || !changing.isFetchedAfterMount) return
    changed.current = changeId
    setParams({}, { replace: true })
    focusOn.current = thread.last + 1
    arriveEdit(changeReply(changing.data))
  }, [changeId, changing.data, changing.isError, changing.isFetchedAfterMount, thread.last, setParams, setProblem, arriveEdit])

  // The fold draws the box anew at the bottom of the chat, and a failed first message draws it back on the hero, so focus goes with it.
  const wasEmpty = useRef(empty)
  useLayoutEffect(() => {
    if (wasEmpty.current !== empty && !hasMovedOn('page')) boxRef.current?.focus({ preventScroll: true })
    wasEmpty.current = empty
  }, [empty])

  // The box stays focused, read-only, while the Planner answers. A card then takes focus at its heading, an answer that asks for one
  // thing in its own field takes it in the field, and any other answer, or a send that failed, leaves it in the box. Someone who went
  // elsewhere meanwhile, such as the person menu, stays there: the thread's status line still reads the answer out.
  useEffect(() => {
    if (newest === undefined) return
    if (newest.kind === 'thinking') {
      focusOn.current = newest.id
      return
    }
    if (focusOn.current === null) return
    const arrived = newest.id === focusOn.current
    focusOn.current = null
    if (hasMovedOn('page')) return
    const card = arrived && (newest.kind === 'card' || (newest.kind === 'reply' && CARD_ANSWERS.has(newest.reply.answer)))
    const asks = arrived && newest.kind === 'reply' && FIELD_ANSWERS.has(newest.reply.answer)
    const field = asks ? document.querySelector<HTMLElement>(`${NEWEST} section input`) : null
    const heading = card ? document.querySelector<HTMLElement>(`${NEWEST} section h3`) : null
    if (field) field.focus({ preventScroll: true })
    else if (heading) {
      heading.tabIndex = -1
      heading.focus({ preventScroll: true })
    } else boxRef.current?.focus()
  }, [newest])

  const focusBox = () => setTimeout(() => boxRef.current?.focus(), 0)
  const page: Page = {
    ask: chat.sendWords,
    edit: (words) => {
      chat.type(words)
      focusBox()
    },
    box: focusBox,
    ...(operator && !busy && !chat.changing && !text && chat.panel?.item.kind !== 'draft' ? {
      restoreRequest: (draftedId: string) => {
        chat.restoreRequest(draftedId)
        focusBox()
      },
    } : {}),
  }

  const hero: BotState = offline ? 'sorry' : busy ? 'thinking' : text.trim() !== '' ? 'listening' : 'idle'
  const look = ((text.length % 24) - 12) / 12
  const toast = <Toast inline message={chat.note} onDismiss={chat.readNote} focusAfter={() => boxRef.current ?? document.querySelector<HTMLElement>('main h1')} />

  if (offline && !operator) {
    const note = roleNote(roles, admin)
    return (
      <div className={styles['planner']} {...tourMark('home')}>
        <div className={`${styles['welcome']} ${styles['offline']}`}>
          <PlannerBot state="sorry" size={phone ? 96 : 128} />
          <h1 tabIndex={-1}>{APPROVER_OFFLINE_HEADING}</h1>
          <p className={styles['lead']}>
            {admin ? ADMIN_OFFLINE_LEAD : ADMIN_CONNECTS} {approverLine(home)}
          </p>
          {/* A decision on Needs you stays the one main button, so an Admin's Connect a model is secondary here. */}
          {admin ? <ConnectModel primary={false} /> : null}
        </div>
        {needs.shown.length > 0 ? <NeedsHere needs={needs} now={now} arrival={arrival} pager={pager} connectAbove={admin} /> : null}
        {note ? <p className={`muted ${styles['centred']}`}>{note}</p> : null}
      </div>
    )
  }

  if (offline) {
    return (
      <div className={styles['planner']} {...tourMark('home')}>
        <div className={`${styles['welcome']} ${styles['offline']}`}>
          <PlannerBot state="sorry" size={phone ? 96 : 128} />
          <h1 tabIndex={-1}>{OFFLINE_HEADING}</h1>
          <p className={styles['lead']}>{admin ? OFFLINE_LEAD : `${OFFLINE_LEAD} ${ADMIN_CONNECTS}`}</p>
          {admin ? <ConnectModel primary /> : null}
        </div>
        {needs.shown.length > 0 ? <NeedsHere needs={needs} now={now} arrival={arrival} pager={pager} quiet connectAbove={admin} /> : null}
        {capabilities.data ? <CapabilityLists view={capabilities.data} /> : null}
      </div>
    )
  }

  const send = (go: () => void) => sendOne(go, empty ? viewTransition() : null)
  const { planner } = chat
  const plan = planner?.plan
  const review = planner?.review
  const locked = !!review && review.kind !== 'editing'
  const newChat = () => {
    chat.newChat()
    if (wanted !== null || draftedId !== null) setParams({}, { replace: true })
    setTimeout(() => boxRef.current?.focus(), 0)
  }
  const recovery = empty && planner && locked ? (
    <div className={styles['returnToPlan']}>
      <PlanStatus planner={planner} busy={busy} />
      {!busy ? <button type="button" className={styles['linkButton']} onClick={newChat}>New chat</button> : null}
    </div>
  ) : null
  const box = (bot?: ReactNode) => (
    <>
      {!empty && planner && locked && chat.panel?.item.kind !== 'plan' ? <PlanStatus planner={planner} busy={busy} /> : null}
      {planner && review?.kind === 'editing' ? (
        <p className={styles['changing']} role="status">
          <span>{editPrompt(review.field, review.label)}</span>
          <button type="button" className={styles['linkButton']} onClick={() => { planner.edit(null); boxRef.current?.focus() }}>Cancel change</button>
        </p>
      ) : null}
      <PlannerBox
        text={text}
        busy={busy || locked}
        keepTyping={!!planner && !locked && !chat.changing && !openingDraft && !unread && !chat.savingDrafts}
        hint={plan ? replyHint(plan) : BOX_WORDS}
        tools={plan && planner ? <PlanTools key={`${plan.plan_id}:${plan.revision}`} planner={planner} plan={plan} box={boxRef} busy={busy || locked} /> : null}
        empty={empty}
        problem={problem}
        boxRef={boxRef}
        onChange={(value) => {
          chat.type(value)
          setKeys((count) => count + 1)
        }}
        onSend={() => send(chat.sendText)}
        bot={bot}
        changing={chat.changing ? { name: chat.changing.name, revision: chat.changing.revision, onCancel: () => { chat.cancelChange(); boxRef.current?.focus() } } : null}
        onExamples={chat.changing || examples.length === 0 ? null : () => setShowExamples(true)}
        canDoPath={operator ? whatItCanDoPath({ show: 'can' }) : null}
      />
    </>
  )
  /** An example from the box's list: sent to the Planner at once, or answered from the watchlist. */
  const pick = (suggestion: Suggestion) => {
    if (busy) return
    send(() => (suggestion.local === 'behind' ? chat.askBehind(suggestion.label) : chat.send(suggestion.ask, suggestion.label, null)))
    boxRef.current?.focus()
  }
  // The pick shuts the list here, not by the dialog's close event: the first message swaps Home for the chat, which would draw the
  // list again, open, before that event came.
  const examplesList = showExamples ? (
    <ExamplesDialog
      examples={examples}
      onPick={(example) => {
        setShowExamples(false)
        pick(example)
      }}
      onClose={() => setShowExamples(false)}
    />
  ) : null

  if (!empty) {
    return (
      <>
        <ChatView
          home={home}
          now={now}
          page={page}
          box={
            <>
              {draftNote}
              {box()}
              {examplesList}
            </>
          }
          toast={toast}
          onNewChat={newChat}
        />
      </>
    )
  }

  return (
    <div className={styles['hero']} data-hero {...tourMark('home')}>
      <div className={styles['intro']}>
        <HeroArt state={hero} keys={keys} look={look} />
        <p className={styles['hi']}>{greeting}</p>
        <h1 tabIndex={-1}>{operator ? OPERATOR_HEADING : approverHeading(home)}</h1>
        <div className={styles['dock']}>
          {toast}
          {draftNote}
          {recovery}
          {!recovery || text ? box() : problem ? <p role="alert">{problem}</p> : null}
          {examplesList}
        </div>
        {operator ? <SavedDrafts now={now} /> : null}
      </div>
      <NeedsBlock needs={needs.shown} total={needs.total} more={<More needs={needs} pager={pager} />} now={now} operator={operator} />
      <RecentSection now={now} />
    </div>
  )
}

/** What Needs you has past its rows on Home: Show more for the next page. Workflows no longer lists Needs you (ADR 0066, point 5). */
function More({ needs, pager }: { needs: Needs; pager: Pager }) {
  return <NeedsMore needs={needs} pager={pager} />
}

/**
 * `quiet`: the page has its own main button, so Needs you has none.
 */
function NeedsHere({ needs, now, arrival, pager, quiet = false, connectAbove = false }: { needs: Needs; now: Date; arrival: ReturnType<typeof useArrival>; pager: Pager; quiet?: boolean; connectAbove?: boolean }) {
  return (
    <NeedsSection
      needs={needs}
      now={now}
      arrival={arrival}
      quiet={quiet}
      connectAbove={connectAbove}
      anchor={NEEDS_YOU_ANCHOR}
      more={<More needs={needs} pager={pager} />}
      whenNone={null}
    />
  )
}
