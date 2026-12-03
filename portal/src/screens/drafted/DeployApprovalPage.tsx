import { useState } from 'react'
import { useParams } from 'react-router'
import { useErrorWords } from '../../api/context'
import { useDecideSetUp, useSetUpApproval } from '../../api/draftedQueries'
import { useUseCase } from '../../api/queries'
import { pressOnce, useLatch } from '../../api/latch'
import type { AfterYesView, DraftedSetUpView, SetUpApprovalView, SetUpDeclineReason, SetUpDecisionIn } from '../../api/types'
import { ApiError } from '../../api/client'
import { Button, ButtonLink } from '../../ui/Button'
import { Checks, Flag, Settings, Touches, WhoApproves, Words } from '../explain/Report'
import { approvalPill, YOUR_YES } from '../run/approvalWords'
import { DraftPill } from '../home/Building'
import { NotFoundPage } from '../../shell/NotFoundPage'
import { StatusPills } from '../workflows/Status'
import { approvedWords, declinedWords, setUpLine, type PillWords } from './drafted'
import { approvalOfAChange, ChangeEvidence } from './ChangeEvidence'
import { FixEvidence } from './FixEvidence'
import styles from './Drafted.module.css'

const notFound = (error: unknown): boolean => error instanceof ApiError && error.status === 404

export const PICK_A_REASON = 'Pick a reason first'

/**
 * The pill of a fix or change after the yes: Approved, Testing or Test failed. Ended reads Cancelled, as a closed request does. Once
 * it is live the pill stays Approved, never the sketch's Back on: the workflow may be paused since, and the page says where it stands now.
 */
const AFTER_YES_PILL: Readonly<Record<AfterYesView['state'], PillWords>> = {
  approved: { label: 'Approved', tone: 'ok' },
  testing: { label: 'Testing', tone: 'wait' },
  live: { label: 'Approved', tone: 'ok' },
  test_failed: { label: 'Test failed', tone: 'bad' },
  ended: { label: 'Cancelled', tone: 'quiet' },
}

/**
 * The page's one pill: the approval's own words, and the one an Approver who may decide reads, Needs your approval. After a yes it
 * follows where the fix or change stands, so a failed test run never reads Approved.
 */
export function setUpApprovalPill(view: Pick<SetUpApprovalView, 'approval' | 'you_can_decide'> & { readonly after_yes?: AfterYesView | null }): PillWords {
  if (view.approval.status === 'approved' && view.after_yes) return AFTER_YES_PILL[view.after_yes.state]
  switch (view.approval.status) {
    case 'waiting':
      return view.you_can_decide ? YOUR_YES : approvalPill({ is: 'open', step: 0, steps: 1, approvedBy: [] }, false)
    case 'approved':
      return approvalPill({ is: 'approved', by: [], at: null }, false)
    case 'declined':
      return approvalPill({ is: 'declined', record: { by: '', approvedBy: [], reason: null }, at: null }, false)
    case 'expired':
      return approvalPill({ is: 'expired' }, false)
    case 'replaced':
      return approvalPill({ is: 'cancelled' }, false)
    case 'withdrawn':
      return WITHDRAWN
  }
}

const WITHDRAWN: PillWords = { label: 'Withdrawn', tone: 'quiet' }

type Gone = 'expired' | 'replaced' | 'withdrawn'
const GONE: Readonly<Record<Gone, string>> = {
  expired: 'No one answered in time. Nothing was set up.',
  withdrawn: 'Withdrawn, because the draft was discarded. Nothing was set up.',
  replaced: 'A newer revision replaced this one. Nothing was set up.',
}

const OPEN_THE_RUN = 'Open the run'
const OPEN_THE_WORKFLOW = 'Open the workflow'
const DELETED_SINCE = 'The workflow was deleted since.'

const workflowPage = (useCaseId: string) => `/workflows/${encodeURIComponent(useCaseId)}`

interface Next {
  readonly words: string
  readonly to: string
  /** The way goes to the workflow's own page, which a deleted workflow no longer has. */
  readonly workflow: boolean
}

/**
 * Where the workflow stands now, read from the workflow itself, in the pill Workflows shows: the yes is history, and the workflow may
 * have been turned on, paused or deleted since (principle 7). No way to a deleted workflow's page is offered.
 */
function WorkflowNow({ useCaseId, next }: { useCaseId: string; next: Next }) {
  const workflow = useUseCase(useCaseId)
  const deleted = workflow.isError && notFound(workflow.error)
  return (
    <>
      {workflow.data ? (
        <p className={styles['said']}>
          Now <StatusPills useCase={workflow.data} />
        </p>
      ) : deleted ? (
        <p className={styles['said']}>{DELETED_SINCE}</p>
      ) : null}
      {deleted && next.workflow ? null : (
        <p>
          <ButtonLink to={next.to}>{next.words}</ButtonLink>
        </p>
      )}
    </>
  )
}

function SetUpOutcome({ setUp }: { setUp: DraftedSetUpView }) {
  const line = setUpLine(setUp)
  return (
    <>
      <p className={line.kind === 'set_up' ? styles['ok'] : styles['said']}>{line.words}</p>
      {line.kind === 'set_up' && line.useCaseId !== null ? <WorkflowNow useCaseId={line.useCaseId} next={{ words: 'Open it', to: workflowPage(line.useCaseId), workflow: true }} /> : null}
    </>
  )
}

/** A fix's or a change's state after the yes, in the words its run's or workflow's page shows, with the way to that page, where the next step is. */
function AfterYes({ view, after }: { view: SetUpApprovalView; after: AfterYesView }) {
  const at = view.fix
    ? { useCaseId: view.fix.use_case_id, next: { words: OPEN_THE_RUN, to: `/runs/${encodeURIComponent(view.fix.run_id)}`, workflow: false } }
    : view.change
      ? { useCaseId: view.change.use_case_id, next: { words: OPEN_THE_WORKFLOW, to: workflowPage(view.change.use_case_id), workflow: true } }
      : null
  return (
    <>
      <p className={after.state === 'live' ? styles['ok'] : styles['said']}>{after.words}</p>
      {at ? <WorkflowNow useCaseId={at.useCaseId} next={at.next} /> : null}
    </>
  )
}

function Outcome({ view }: { view: SetUpApprovalView }) {
  const { status } = view.approval
  if (status === 'declined') return <p className={styles['said']}>{declinedWords(view.approval)}</p>
  if (status === 'expired' || status === 'replaced' || status === 'withdrawn') return <p className={styles['said']}>{GONE[status]}</p>
  return (
    <>
      <p className={styles['ok']}>{approvedWords(view.approval)}</p>
      {view.after_yes ? <AfterYes view={view} after={view.after_yes} /> : view.set_up ? <SetUpOutcome setUp={view.set_up} /> : null}
    </>
  )
}

function Decide({ view }: { view: SetUpApprovalView }) {
  const decide = useDecideSetUp(view.approval_id)
  const latch = useLatch()
  const words = useErrorWords()
  const [declining, setDeclining] = useState(false)
  const [reason, setReason] = useState<SetUpDeclineReason | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const send = (body: SetUpDecisionIn) => pressOnce(latch, (outcome) => decide.mutate(body, outcome), { onSuccess: () => setProblem(null), onError: (error) => setProblem(words(error)) })
  return (
    <>
      {declining ? (
        <div className={styles['more']}>
          <p className={styles['said']}>
            <b>Why?</b> <span className={styles['note']}>The person who asked for it will see it.</span>
          </p>
          <ul className={styles['reasons']} aria-label="Reasons">
            {view.decline_reasons.map((option) => (
              <li key={option}>
                <Button aria-pressed={reason === option} variant={reason === option ? 'primary' : 'secondary'} onClick={() => setReason(option as SetUpDeclineReason)}>
                  {option}
                </Button>
              </li>
            ))}
          </ul>
          <div className={styles['foot']}>
            <Button
              onClick={() => {
                setDeclining(false)
                setReason(null)
              }}
            >
              Cancel
            </Button>
            {reason === null ? (
              <span className={styles['stand']}>{PICK_A_REASON}</span>
            ) : (
              <Button variant="danger-outline" loading={decide.isPending} onClick={() => send({ verdict: 'decline', digest: view.digest, reason })}>
                Decline
              </Button>
            )}
          </div>
        </div>
      ) : (
        <div className={styles['foot']}>
          <Button variant="approve" loading={decide.isPending} onClick={() => send({ verdict: 'approve', digest: view.digest })}>
            Approve
          </Button>
          <Button onClick={() => setDeclining(true)}>Decline</Button>
        </div>
      )}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </>
  )
}

/**
 * What an Approver decides on for a draft, all in view: In short, the flags, what it reads, writes and posts, who approves each write,
 * each setting with the key for each write block and every guess marked, and code's checks (ADR 0051). Approve and Decline show only to
 * someone who may decide. Everyone else reads why not, in its place (principle 9).
 */
export function SetUpApproval({ view }: { view: SetUpApprovalView }) {
  const { report } = view
  const pill = setUpApprovalPill(view)
  const waiting = view.approval.status === 'waiting'
  return (
    <div className={styles['page']}>
      <div className={styles['pageHead']}>
        <div>
          <p className={styles['kind']}>{view.change ? approvalOfAChange(view.change.made_by) : view.fix ? `Set-up approval, from ${view.fix.asked_by}’s request for a fix` : `Set-up approval, from ${view.approval.sent_by}’s draft`}</p>
          <h1 tabIndex={-1}>{view.name}</h1>
        </div>
        <DraftPill label={pill.label} tone={pill.tone} />
      </div>
      {view.change ? <ChangeEvidence change={view.change} /> : null}
      <p className={styles['said']} data-in-short>
        <Words segments={report.in_short} />
      </p>
      {view.fix ? <FixEvidence fix={view.fix} /> : null}
      {report.flags.length > 0 ? (
        <section className={styles['more']} aria-label="Flags">
          <h2 className={styles['kind']}>Flags</h2>
          <ul className={styles['rows']}>
            {report.flags.map((flag, index) => (
              <Flag key={index} flag={flag} />
            ))}
          </ul>
        </section>
      ) : null}
      <section className={styles['more']} aria-label="What it reads, writes and posts">
        <h2 className={styles['kind']}>What it reads, writes and posts</h2>
        <Touches touches={report.touches} />
      </section>
      <section className={styles['more']} aria-label="Who approves each write">
        <h2 className={styles['kind']}>Who approves each write</h2>
        <WhoApproves approves={report.approves} />
      </section>
      {report.settings.length > 0 ? (
        <section className={styles['more']} aria-label="Settings">
          <h2 className={styles['kind']}>Settings</h2>
          <Settings settings={report.settings} />
        </section>
      ) : null}
      {report.fixed.length + report.passed.length > 0 ? (
        <section className={styles['more']} aria-label="Safety checks">
          <h2 className={styles['kind']}>Safety checks</h2>
          <Checks report={report} />
        </section>
      ) : null}
      {waiting ? (
        view.you_can_decide ? (
          <Decide view={view} />
        ) : (
          <p className={styles['stand']}>{view.why_not}</p>
        )
      ) : (
        <Outcome view={view} />
      )}
    </div>
  )
}

export function SetUpApprovalRoute() {
  const { approvalId = '' } = useParams()
  const query = useSetUpApproval(approvalId)
  if (query.isPending) {
    return (
      <p className="muted" role="status">
        Loading
      </p>
    )
  }
  if (query.isError) {
    return notFound(query.error) ? (
      <NotFoundPage />
    ) : (
      <p role="alert">
        The approval could not be loaded. <Button onClick={() => void query.refetch()}>Try again</Button>
      </p>
    )
  }
  return <SetUpApproval key={query.data.approval_id} view={query.data} />
}
