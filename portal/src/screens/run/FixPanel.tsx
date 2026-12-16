import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useErrorWords } from '../../api/context'
import { useAnswerFix, useDiscardFix, useFix, useStartedFix, useStartFix, useDeployFix } from '../../api/fixQueries'
import { pressOnce, useLatch } from '../../api/latch'
import { APPROVAL_OFF_WORDS, DEPLOY_TO_LIVE, needsWords } from '../drafted/drafted'
import { ChangeIt } from './ChangeIt'
import type { FixOffer, FixQuestionView, FixView } from '../../api/types'
import { Button, ButtonLink } from '../../ui/Button'
import { ConfirmLine } from '../../ui/ConfirmLine'
import { CheckLines } from '../drafted/ChecksBeforeDeploy'
import { FixCrew } from './FixCrew'
import { askFix, DISCARD_FIX, fixLeads, fixLine, fixStageOf, HANDED_BACK_HEAD, handedBackWords, KEEP_THE_FIX, NEXT_STEP, OPERATOR_ANSWERS, sureDiscardFix, YES_DISCARD_FIX, type Ask, type FixStage, type NextStep } from './fixCard'
import type { FixSpent, FixState } from './runModel'
import styles from './FixPanel.module.css'

const ASK_HINT = 'Drafts a change to the failed block, and proves it on practice copies. Nothing changes until it is deployed to live.'
const NO_ROUND = 'No round finished.'

/** What a fix spent on AI models, in one plain line. Calls the platform made for it count at the most they can cost, so the cost is about. */
export const spentLine = ({ calls, dollars }: FixSpent): string =>
  `This fix made ${calls} AI model call${calls === 1 ? '' : 's'}, costing ${dollars < 0.01 ? 'less than $0.01' : `about $${dollars.toFixed(2)}`}.`

/** Fix it for me, on a stopped run. The platform says at once if it can't start, and its words show here. */
function AskButton({ runId }: { runId: string }) {
  const start = useStartFix(runId)
  const latch = useLatch()
  const words = useErrorWords()
  const [problem, setProblem] = useState<string | null>(null)
  return (
    <>
      <p className={styles['hint']}>{ASK_HINT}</p>
      <div className={styles['buttons']}>
        <Button
          variant="primary"
          loading={start.isPending}
          onClick={() => pressOnce(latch, (outcome) => start.mutate(undefined, outcome), { onSuccess: () => setProblem(null), onError: (error) => setProblem(words(error)) })}
        >
          Fix it for me
        </Button>
      </div>
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </>
  )
}

/** The step in place of a fix the platform can't make: its reason, and Change it on the workflow's page, where its sandbox copy starts. */
function ChangeInstead({ useCaseId, words }: { useCaseId: string | undefined; words: string }) {
  return (
    <>
      <p className={styles['hint']}>{words}</p>
      {useCaseId ? (
        <div className={styles['buttons']}>
          <ChangeIt useCaseId={useCaseId} primary />
        </div>
      ) : null}
    </>
  )
}

function Ask({ runId, useCaseId, ask }: { runId: string; useCaseId: string | undefined; ask: Ask }) {
  switch (ask.is) {
    case 'button':
      return <AskButton runId={runId} />
    case 'change':
      return <ChangeInstead useCaseId={useCaseId} words={ask.words} />
    case 'note':
      return <p className={styles['hint']}>{ask.words}</p>
  }
}

/** Deploy to live, while the platform says this person can press it. Otherwise its reason stands in the button's place. */
function DeployToLive({ view }: { view: FixView }) {
  const deploy = useDeployFix(view.fix_id)
  const latch = useLatch()
  const words = useErrorWords()
  const [problem, setProblem] = useState<string | null>(null)
  const checks = <CheckLines checks={view.checks ?? []} />
  const needs = needsWords(view.needs)
  if (!view.can_deploy)
    return (
      <>
        {checks}
        {needs && view.needs?.too_few ? <p className={styles['hint']}>{needs}</p> : null}
        {view.why_not_deploy ? <p className={styles['hint']}>{view.why_not_deploy}</p> : null}
      </>
    )
  return (
    <>
      {checks}
      <div className={styles['buttons']}>
        <Button
          variant="primary"
          loading={deploy.isPending}
          onClick={() => pressOnce(latch, (outcome) => deploy.mutate(undefined, outcome), { onSuccess: () => setProblem(null), onError: (error) => setProblem(words(error)) })}
        >
          {DEPLOY_TO_LIVE}
        </Button>
      </div>
      {view.approval_off ? <p className={styles['hint']}>{APPROVAL_OFF_WORDS}</p> : null}
      {needs ? <p className={styles['hint']}>{needs}</p> : null}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </>
  )
}

/** Discard, last among the fix's buttons, asks first. The platform's own answer shows afterwards, and its words when it refuses. */
function DiscardFix({ view }: { view: FixView }) {
  const [confirming, setConfirming] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const discard = useDiscardFix(view.fix_id)
  const latch = useLatch()
  const words = useErrorWords()
  return (
    <>
      <div className={styles['buttons']}>
        {confirming ? (
          <ConfirmLine
            groupName={DISCARD_FIX}
            question={sureDiscardFix(view)}
            keep={KEEP_THE_FIX}
            yes={YES_DISCARD_FIX}
            busy={discard.isPending}
            onKeep={() => setConfirming(false)}
            onYes={() =>
              pressOnce(latch, (outcome) => discard.mutate(undefined, outcome), {
                onSuccess: () => setProblem(null),
                onError: (error) => {
                  setConfirming(false)
                  setProblem(words(error))
                },
              })
            }
          />
        ) : (
          <Button onClick={() => setConfirming(true)}>{DISCARD_FIX}</Button>
        )}
      </div>
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </>
  )
}

/**
 * The one setting a hand-back asks a person for, which a fix never changes itself: a button for each choice, and a box to type
 * in. Only an Operator can answer, so anyone else reads the question and a note, with no live button.
 */
function Question({ fixId, question, operator }: { fixId: string; question: FixQuestionView; operator: boolean }) {
  const answer = useAnswerFix(fixId)
  const latch = useLatch()
  const words = useErrorWords()
  const [typing, setTyping] = useState(false)
  const [text, setText] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const box = useRef<HTMLInputElement>(null)
  // Focus goes to the box only when the person opens it, never on a later redraw.
  useEffect(() => {
    if (typing) box.current?.focus()
  }, [typing])
  const send = (body: { choice: string } | { typed: string }) =>
    pressOnce(latch, (outcome) => answer.mutate({ setting: question.setting, ...body }, outcome), {
      onSuccess: () => {
        setProblem(null)
        setTyping(false)
        setText('')
      },
      onError: (error) => setProblem(words(error)),
    })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (text.trim() === '') return
    send({ typed: text.trim() })
  }
  return (
    <div className={styles['ask']}>
      <p>
        <b>{question.key}</b> {question.words}
      </p>
      {question.waits ? <p className={styles['hint']}>{question.waits}</p> : null}
      {!operator ? (
        <p className={styles['hint']}>{OPERATOR_ANSWERS}</p>
      ) : question.choices.length > 0 || question.typed !== null ? (
        <div className={styles['picks']}>
          {question.choices.map((choice) => (
            <Button key={choice.value} loading={answer.isPending} onClick={() => send({ choice: choice.value })}>
              {choice.label}
            </Button>
          ))}
          {question.typed !== null ? (
            <Button aria-expanded={typing} onClick={() => setTyping((was) => !was)}>
              {question.typed}
            </Button>
          ) : null}
        </div>
      ) : null}
      {operator && typing ? (
        <form className={styles['typeForm']} onSubmit={submit}>
          <input ref={box} type="text" autoComplete="off" className={styles['input']} aria-label={question.typed ?? 'Type it here'} placeholder="Type it here" value={text} onChange={(event) => setText(event.target.value)} />
          <Button type="submit" loading={answer.isPending}>
            Set
          </Button>
        </form>
      ) : null}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </div>
  )
}

function HandedBack({ fix, view, now, operator, stopped }: { fix: FixState; view: FixView | undefined; now: number; operator: boolean; stopped: string }) {
  const why = handedBackWords(fix, view, now, stopped)
  return (
    <>
      <dl className={styles['said']}>
        {why ? (
          <div>
            <dt>Why I stopped</dt>
            <dd>{why}</dd>
          </div>
        ) : null}
        <div>
          <dt>What I tried</dt>
          <dd>
            {fix.rounds.length > 0 ? (
              <ul className={styles['rounds']}>
                {fix.rounds.map((round) => (
                  <li key={round}>{round}</li>
                ))}
              </ul>
            ) : (
              NO_ROUND
            )}
          </dd>
        </div>
      </dl>
      {view ? (
        <>
          {view.question ? <Question fixId={view.fix_id} question={view.question} operator={operator} /> : null}
          <p>{NEXT_STEP}</p>
          <div className={styles['buttons']}>
            <ButtonLink to={`/workflows/${encodeURIComponent(view.use_case_id)}`}>Open the workflow</ButtonLink>
          </div>
        </>
      ) : null}
    </>
  )
}

function Next({ stage, fix, view, operator, approverId, now, stopped }: { stage: FixStage; fix: FixState; view: FixView | undefined; operator: boolean; approverId: string | null; now: number; stopped: string }) {
  switch (stage) {
    case 'ready':
    case 'approved':
      return view === undefined ? null : <DeployToLive view={view} />
    case 'waiting': {
      if (!view?.approval_id) return null
      const to = `/deploy-approvals/${encodeURIComponent(view.approval_id)}`
      return (
        <div className={styles['buttons']}>
          {approverId !== null && view.asked_by !== approverId ? (
            <ButtonLink variant="primary" to={to}>
              Review the fix
            </ButtonLink>
          ) : (
            <ButtonLink to={to}>Open the approval</ButtonLink>
          )}
        </div>
      )
    }
    case 'test_failed':
      // The sketch shows no button after a failed test run. Fix it again isn't built, so the card says what they can do.
      if (view === undefined) return null
      return (
        <>
          <p>{NEXT_STEP}</p>
          <div className={styles['buttons']}>
            <ButtonLink to={`/workflows/${encodeURIComponent(view.use_case_id)}`}>Open the workflow</ButtonLink>
          </div>
        </>
      )
    case 'handed_back':
      return <HandedBack fix={fix} view={view} now={now} operator={operator} stopped={stopped} />
    default:
      return null
  }
}

interface FixingProps {
  readonly runId: string
  /** The run's workflow, whose page Change it opens. */
  readonly useCaseId?: string | undefined
  readonly fix: FixState | null
  readonly operator: boolean
  readonly next: NextStep | undefined
  /** The platform's answer to whether a fix can start on this stop. Nothing until it has said. */
  readonly offer: FixOffer | null | undefined
  readonly now: number
  /** The signed-in person's id when they are an Approver, else null. */
  readonly approverId?: string | null
}

function useFixing({ runId, fix, operator, next, offer, now, approverId = null }: FixingProps) {
  const view = useFix(fix?.id ?? null).data
  const started = useStartedFix(runId)
  const stage = fixStageOf(fix, view, now)
  // A press the platform answered, before the run's own events carry the fix: nothing more to ask.
  const waiting = fix === null && started !== undefined && started.state !== 'handed_back'
  const ask = waiting ? null : askFix({ operator, next, offer, stage })
  const leads = waiting ? false : fixLeads({ ask, stage, view, approverId })
  return { view, started: waiting ? started : undefined, stage, ask, leads }
}

/** Whether the fix holds the stop's one main button, so the stop's own next step steps back to a plain one. */
export function useFixLeads(props: FixingProps): boolean {
  return useFixing(props).leads
}

/**
 * The run's fix under the stop, drawn from one source for each fact: the activity says which sub-agents came in and each round,
 * and the platform's own state says where the fix stands, in its own words. Past its deadline a fix reads as ended, never as
 * spinning. An Operator asks for one when the platform says it can start, and everyone else reads why not.
 */
export function FixSection(props: FixingProps & { loadedUpTo?: number; stopped: string }) {
  const { runId, useCaseId, fix, operator, now, loadedUpTo, approverId = null, stopped } = props
  const { view, started, stage, ask } = useFixing(props)
  if (started) {
    return (
      <div className={styles['fix']}>
        <p role="status">{started.said}</p>
      </div>
    )
  }
  if (fix === null || stage === null) {
    return ask === null ? null : (
      <div className={styles['fix']}>
        <Ask runId={runId} useCaseId={useCaseId} ask={ask} />
      </div>
    )
  }
  const ended = stage === 'handed_back'
  return (
    <div className={styles['fix']}>
      <FixCrew fix={fix} now={now} line={ended ? null : fixLine(fix, view, now)} {...(loadedUpTo === undefined ? {} : { loadedUpTo })} />
      {ended ? <p className={styles['head']}>{HANDED_BACK_HEAD}</p> : null}
      <Next stage={stage} fix={fix} view={view} operator={operator} approverId={approverId} now={now} stopped={stopped} />
      {fix.spent ? <p className={styles['hint']}>{spentLine(fix.spent)}</p> : null}
      {view?.can_discard ? <DiscardFix view={view} /> : null}
      {ask === null ? null : <Ask runId={runId} useCaseId={useCaseId} ask={ask} />}
    </div>
  )
}
