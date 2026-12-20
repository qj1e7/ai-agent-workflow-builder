import { useEffect, useRef, useState } from 'react'
import { useErrorWords } from '../../api/context'
import { useChangePress, useOpenChange } from '../../api/changeQueries'
import { useMe } from '../../api/queries'
import { pressOnce, useLatch, whenAnswered } from '../../api/latch'
import type { ChangeView, RefinementView, WorkflowChangeOut } from '../../api/types'
import { Button, ButtonLink } from '../../ui/Button'
import { CheckLines } from '../drafted/ChecksBeforeDeploy'
import { roundWords } from '../drafted/Refinement'
import { NO_TRY_AGAIN, SimulationResult, TryAgainButton } from '../drafted/SimulationResult'
import { IconExternal } from '../../ui/icons'
import { ProtoAlert, ProtoEdit, ProtoStop } from '../../ui/protoIcons'
import { curly, EDIT_IN_SANDBOX, KEEP_THE_CHANGE, needsWords, WHAT_CHANGED, YES_DISCARD } from '../drafted/drafted'
import { APPROVAL_OFF_WORDS, changeLink, changeWords, DEPLOY_TO_LIVE, DISCARD, DONE_IN_SANDBOX, FIX_IT_FOR_ME, FIX_NEVER, KEEPS_RUNNING, leadingPress, openWords, SEE_WHAT_CHANGED, showsChange, sureDiscard } from './sandboxChange'
import { openEditorTab, type EditorTab } from './editorTab'
import { SetN8nPasswordAfter, WithN8nLogin } from './N8nLoginHint'
import styles from './Workflows.module.css'

interface OpenProps {
  readonly useCaseId: string
  readonly offer: WorkflowChangeOut
  /** Whether this is the one main button of the page now. */
  readonly leads: boolean
  /** Whether a live version keeps running meanwhile: only while the workflow is on, never while it is paused or turned off. */
  readonly running: boolean
  /** The button's words where the page asking for it names the step differently, such as a run's Change it. */
  readonly label?: string
  /** A Planner-built draft, never deployed: the copy is the draft's own blocks, so the button says Edit in the sandbox (ADR 0058, amended 9 Dec 2026). */
  readonly draft?: boolean
}

/**
 * Opens the workflow's change, then its sandbox copy in n8n, in a new tab (ADR 0058, decision 5). The tab opens first, on the press, so the
 * browser allows it, and closes again if the platform refuses. Open in n8n in the More menu and the run page's Change it both press it.
 */
export function useOpenSandbox(useCaseId: string) {
  const open = useOpenChange(useCaseId)
  const words = useErrorWords()
  const latch = useLatch()
  const [problem, setProblem] = useState<string | null>(null)
  const waiting = useRef<EditorTab | null>(null)
  useEffect(() => {
    const close = () => waiting.current?.close()
    window.addEventListener('pagehide', close)
    return () => {
      window.removeEventListener('pagehide', close)
      close()
    }
  }, [])
  const press = () => {
    const tab = openEditorTab(window)
    waiting.current = tab
    setProblem(null)
    pressOnce<ChangeView>(latch, (outcome) => open.mutate(undefined, outcome), {
      onSuccess: (change) => {
        if (change.editor_url) tab?.go(change.editor_url)
        else tab?.close()
      },
      onError: (error) => {
        tab?.close()
        setProblem(words(error))
      },
      onSettled: () => {
        waiting.current = null
      },
    })
  }
  return { press, pending: open.isPending, problem }
}

/**
 * The run page's Change it: opens the change, then its copy in the sandbox n8n, in a new tab. Under it, the sketch's line that
 * the live version keeps running. It is drawn only where the platform says it works for this person.
 */
export function MakeASandboxCopy({ useCaseId, offer, leads, running, label, draft = false }: OpenProps) {
  const open = useOpenSandbox(useCaseId)
  if (!offer.can_change) return null
  return (
    <div className={styles['sandboxOpen']}>
      <WithN8nLogin>
        <Button variant={leads ? 'primary' : 'secondary'} loading={open.pending} onClick={open.press}>
          {label ?? (draft ? EDIT_IN_SANDBOX : openWords(offer.change))}
          <IconExternal size={16} />
          <span className="visually-hidden"> (opens in a new tab)</span>
        </Button>
      </WithN8nLogin>
      {running && !draft && !offer.change?.said.includes(KEEPS_RUNNING) ? <p className={styles['small']}>{KEEPS_RUNNING}</p> : null}
      {open.problem ? (
        <p className={styles['problem']} role="alert">
          {open.problem}
          <SetN8nPasswordAfter problem={open.problem} />
        </p>
      ) : null}
    </div>
  )
}

interface WithdrawProps {
  readonly useCaseId: string
  readonly change: ChangeView
  readonly say: (text: string) => void
  readonly onClose: () => void
}

export const WITHDRAW_ASK = 'Withdraw this change? It leaves the Approver’s list and nothing changes.'
export const WITHDREW = 'Withdrew the change. Nothing changed.'

/** Withdraw, from the More menu, on a change that waits for approval. The platform's discard call withdraws the approval, so it asks first. */
export function WithdrawChange({ useCaseId, change, say, onClose }: WithdrawProps) {
  const press = useChangePress(useCaseId, change.change_id)
  const latch = useLatch()
  const words = useErrorWords()
  const [problem, setProblem] = useState<string | null>(null)
  return (
    <div className={styles['banner']} data-tone="wait" role="group" aria-label="Withdraw the change">
      <p>{WITHDRAW_ASK}</p>
      <div className={styles['bannerButtons']}>
        <Button
          variant="danger-outline"
          loading={press.isPending}
          onClick={() => {
            setProblem(null)
            pressOnce<ChangeView>(latch, (outcome) => whenAnswered(press.mutateAsync('discard'), outcome), {
              onSuccess: () => {
                say(WITHDREW)
                onClose()
              },
              onError: (error) => setProblem(words(error)),
            })
          }}
        >
          Withdraw
        </Button>
        <Button onClick={onClose}>Keep it</Button>
      </div>
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </div>
  )
}

interface BannerProps {
  readonly useCaseId: string
  readonly offer: WorkflowChangeOut
  readonly primary: boolean
  readonly say: (text: string) => void
}

const MARK = { wait: ProtoAlert, bad: ProtoStop, off: ProtoEdit } as const

/**
 * What the newest change says, in the platform's words, and the buttons the platform offers for it: Done, Deploy to live and
 * Discard, each only when it says so. `primary` says whether its main button is the page's one main button. A sent change links to the approval that holds what changed.
 * A checked change shows its cases on practice systems with their marks, a failed one in view, as the draft card does. A practice run
 * with no result says so in the banner's line, with Try again under it while the platform offers it (I21). Under a
 * failed case, Fix it for me, while the platform offers it, and how a fix stands once one started (ADR 0055, amended 9 Dec 2026).
 * Done on a Planner-built draft makes the draft's next version and ends the change, so the panel leaves and `say` tells which version.
 */
export function ChangeBanner({ useCaseId, offer, primary, say }: BannerProps) {
  const { change } = offer
  const said = changeWords(offer)
  if (!change || !said) return null
  const Mark = MARK[said.tone]
  const lead = primary ? leadingPress(change) : null
  // A change that is only open has nothing but its line and buttons, so it is a short note, not a box.
  if (change.state === 'open') {
    return (
      <div className={styles['noteLine']} data-change={change.state}>
        <ProtoEdit size={18} />
        <span>{said.text}</span>
        <ChangeButtons useCaseId={useCaseId} change={change} lead={lead} say={say} />
      </div>
    )
  }
  // A change that can't run leads with that reason, so it isn't said again below the buttons.
  const whyNot = !change.can_deploy && change.why_not_deploy && (change.state === 'read_back' || change.state === 'checked') && curly(change.why_not_deploy) !== said.text ? change.why_not_deploy : null
  return (
    <div className={styles['banner']} data-tone={said.tone} data-change={change.state}>
      <span className={styles['bannerMark']}>
        <Mark size={18} />
      </span>
      <p>{said.text}</p>
      <div className={styles['bannerButtons']}>
        <ChangeButtons useCaseId={useCaseId} change={change} lead={lead} say={say} />
      </div>
      {whyNot ? <p className={styles['small']}>{whyNot}</p> : null}
      {change.state === 'checked' && change.simulation?.state === 'done' ? (
        <div className={styles['bannerMore']}>
          <SimulationResult simulation={{ ...change.simulation, can_try_again: false }} tryAgain={NO_TRY_AGAIN} onWorkflowPage closing={change.can_deploy ? 'deploy' : 'none'} />
        </div>
      ) : null}
      {change.state === 'checked' && change.simulation?.can_try_again ? (
        <div className={styles['bannerMore']}>
          <TryChangeAgain useCaseId={useCaseId} changeId={change.change_id} />
        </div>
      ) : null}
      {change.refinement && (change.state === 'read_back' || change.state === 'checked') ? <ChangeFix useCaseId={useCaseId} change={change} refinement={change.refinement} /> : null}
      {/* I3: what changed, one line each, under the practice result and before Deploy to live is pressed. The platform's own lines, the
          ones the Approver's page lists, so both pages say the same thing, then what Fix it for me set (I27). No heading. */}
      {(change.state === 'read_back' || change.state === 'checked') && change.changes.length + change.fixed.length > 0 ? (
        <div className={styles['bannerMore']}>
          <ul className={styles['changeLines']} aria-label={WHAT_CHANGED}>
            {[...change.changes, ...change.fixed].map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {change.state === 'read_back' || change.state === 'checked' ? (
        <CheckLines checks={change.checks ?? []} notFound={<MakeASandboxCopy useCaseId={useCaseId} offer={offer} leads={false} running={false} />} />
      ) : null}
    </div>
  )
}

/** Try again on a change's practice run that got no answer or didn't finish. The banner's line above it says which. */
function TryChangeAgain({ useCaseId, changeId }: { readonly useCaseId: string; readonly changeId: string }) {
  const press = useChangePress(useCaseId, changeId)
  return <TryAgainButton tryAgain={{ pending: press.isPending, press: (outcome) => whenAnswered(press.mutateAsync('practice'), outcome) }} label="Try again" />
}

/**
 * Fix it for me on a change's failed practice cases: the platform's words lead, offered, fixing, fixed, unchanged or given up with
 * why, then each round as code counted it. Only an Operator it is offered to sees the button. It never stands in for Deploy to live.
 */
function ChangeFix({ useCaseId, change, refinement }: { readonly useCaseId: string; readonly change: ChangeView; readonly refinement: RefinementView }) {
  const press = useChangePress(useCaseId, change.change_id)
  const latch = useLatch()
  const words = useErrorWords()
  const [problem, setProblem] = useState<string | null>(null)
  return (
    <section className={styles['bannerMore']} aria-label={FIX_IT_FOR_ME} data-refinement={refinement.state}>
      <p role={refinement.state === 'refining' ? 'status' : undefined}>{refinement.said}</p>
      {refinement.rounds.length > 0 ? (
        <ul>
          {refinement.rounds.map((round) => (
            <li key={round.round}>{roundWords(round)}</li>
          ))}
        </ul>
      ) : null}
      {refinement.state === 'offered' && refinement.can_start ? (
        <>
          <p className={styles['small']}>{FIX_NEVER}</p>
          <p>
            <Button
              loading={press.isPending}
              onClick={() => {
                setProblem(null)
                pressOnce<ChangeView>(latch, (outcome) => press.mutate('fix', outcome), { onError: (error) => setProblem(words(error)) })
              }}
            >
              {FIX_IT_FOR_ME}
            </Button>
          </p>
        </>
      ) : null}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </section>
  )
}

interface ButtonsProps {
  readonly useCaseId: string
  readonly change: ChangeView
  readonly lead: 'done' | 'deploy' | null
  readonly say: (text: string) => void
}

function ChangeButtons({ useCaseId, change, lead, say }: ButtonsProps) {
  const press = useChangePress(useCaseId, change.change_id)
  const latch = useLatch()
  const words = useErrorWords()
  const [problem, setProblem] = useState<string | null>(null)
  const [asking, setAsking] = useState(false)
  const me = useMe().data
  const needs = change.can_deploy || change.needs?.too_few ? needsWords(change.needs) : null
  const go = (what: 'done' | 'deploy' | 'discard') => {
    setProblem(null)
    pressOnce<ChangeView>(latch, (outcome) => whenAnswered(press.mutateAsync(what), outcome), {
      onSuccess: (answer) => {
        const stays: boolean = showsChange(answer)
        if (what === 'done' && !stays) say(curly(answer.said))
      },
      onError: (error) => setProblem(words(error)),
    })
  }
  const pending = (what: string) => press.isPending && press.variables === what
  return (
    <>
      {change.can_done ? (
        <Button variant={lead === 'done' ? 'primary' : 'secondary'} loading={pending('done')} onClick={() => go('done')}>
          {DONE_IN_SANDBOX}
        </Button>
      ) : null}
      {change.can_deploy ? (
        <>
          <Button variant={lead === 'deploy' ? 'primary' : 'secondary'} loading={pending('deploy')} onClick={() => go('deploy')}>
            {DEPLOY_TO_LIVE}
          </Button>
          {change.approval_off ? <span className={styles['small']}>{APPROVAL_OFF_WORDS}</span> : null}
        </>
      ) : null}
      {needs ? <span className={styles['small']}>{needs}</span> : null}
      {change.state === 'sent' && change.approval_id ? <ButtonLink to={changeLink(change.approval_id)}>{SEE_WHAT_CHANGED}</ButtonLink> : null}
      {change.can_discard && change.state !== 'sent' && !asking ? (
        <Button variant="danger-outline" onClick={() => setAsking(true)}>
          {DISCARD}
        </Button>
      ) : null}
      {change.can_discard && change.state !== 'sent' && asking ? (
        <>
          <span>{sureDiscard(change, me?.id)}</span>
          <Button variant="danger-outline" loading={pending('discard')} onClick={() => go('discard')}>
            {YES_DISCARD}
          </Button>
          <Button onClick={() => setAsking(false)}>{KEEP_THE_CHANGE}</Button>
        </>
      ) : null}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </>
  )
}
