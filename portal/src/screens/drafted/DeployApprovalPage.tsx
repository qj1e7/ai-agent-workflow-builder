import { useState } from 'react'
import { useParams } from 'react-router'
import { useErrorWords } from '../../api/context'
import { useDecideDeploy, useDeployApproval } from '../../api/draftedQueries'
import { useUseCase } from '../../api/queries'
import { pressOnce, useLatch } from '../../api/latch'
import { useNow } from '../../api/ticking'
import type { AfterYesView, DeployApprovalView, DeployDeclineReason, DeployDecisionIn } from '../../api/types'
import { ApiError } from '../../api/client'
import { Button, ButtonLink } from '../../ui/Button'
import { Checks, Flag, Settings, Touches, Words } from '../explain/Report'
import { approvalPill, YOUR_YES } from '../run/approvalWords'
import { DraftPill } from '../home/Building'
import { NotFoundPage } from '../../shell/NotFoundPage'
import { renewedWords } from '../settings/systems'
import { StatusPills } from '../workflows/Status'
import { AGAIN_TITLE, APPROVE_AND_DEPLOY, askWho, NOTHING_PROPOSED_ISNT_ASKED, ON_PRACTICE_SYSTEMS, WHO_APPROVES_A_PROPOSAL, WHO_APPROVES_EACH_RUN, deployFrom, deployLines, declinedWords, GONE_WORDS, movedLine, NEEDS_YOUR_APPROVAL, riskNotes, riskyWords, SAME_WORKFLOW, STAYS_OFF, WHAT_CHANGED, type PillWords } from './drafted'
import { deployOfAChange, ChangeEvidence } from './ChangeEvidence'
import { FixEvidence } from './FixEvidence'
import { SimulationResult } from './SimulationResult'
import styles from './Drafted.module.css'

const NO_TRY_AGAIN = { pending: false, press: () => undefined }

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
export function deployApprovalPill(view: Pick<DeployApprovalView, 'approval' | 'you_can_decide'> & { readonly after_yes?: AfterYesView | null }): PillWords {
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

/** Where the deploy stands after the yes, in the card's own words, with the way to the workflow once it is on. */
function DeployOutcome({ view }: { view: DeployApprovalView }) {
  const lines = deployLines({ deploy: view.deploy, approval: view.approval, approval_off: false, can_deploy: false, why_not_deploy: null })
  return (
    <>
      {lines.map((line) => (
        <p key={line.words} className={line.tone === 'ok' ? styles['ok'] : styles['said']}>
          {line.words}
        </p>
      ))}
      {lines.map((line) => (line.useCaseId ? <WorkflowNow key={line.useCaseId} useCaseId={line.useCaseId} next={{ words: 'Open it', to: workflowPage(line.useCaseId), workflow: true }} /> : null))}
    </>
  )
}

/** A fix's or a change's state after the yes, in the words its run's or workflow's page shows, with the way to that page, where the next step is. */
function AfterYes({ view, after }: { view: DeployApprovalView; after: AfterYesView }) {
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

function Outcome({ view }: { view: DeployApprovalView }) {
  const { status } = view.approval
  if (status === 'declined') return <p className={styles['said']}>{view.again ? declinedWords(view.approval, null, STAYS_OFF) : declinedWords(view.approval)}</p>
  if (status === 'expired' || status === 'replaced' || status === 'withdrawn') return <p className={styles['said']}>{GONE_WORDS[status]}</p>
  return (
    <>
      {view.after_yes ? (
        <>
          <p className={styles['ok']}>{view.approval.decided_by ? `Approved by ${view.approval.decided_by}.` : 'Approved.'}</p>
          <AfterYes view={view} after={view.after_yes} />
        </>
      ) : (
        <DeployOutcome view={view} />
      )}
    </>
  )
}

function Decide({ view }: { view: DeployApprovalView }) {
  const decide = useDecideDeploy(view.approval_id)
  const latch = useLatch()
  const words = useErrorWords()
  const [declining, setDeclining] = useState(false)
  const [reason, setReason] = useState<DeployDeclineReason | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const send = (body: DeployDecisionIn) => pressOnce(latch, (outcome) => decide.mutate(body, outcome), { onSuccess: () => setProblem(null), onError: (error) => setProblem(words(error)) })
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
                <Button aria-pressed={reason === option} variant={reason === option ? 'primary' : 'secondary'} onClick={() => setReason(option as DeployDeclineReason)}>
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
            {APPROVE_AND_DEPLOY}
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

/** Under the report's own words, each system the deploy record names with its address and account, and each write with whether it waits for an Approver on each run. */
function ReadsAndChanges({ view, now }: { view: DeployApprovalView; now: Date }) {
  return (
    <>
      {view.systems.length > 0 ? (
        <ul className={styles['rows']} aria-label="Systems">
          {view.systems.map((system) => (
            <li key={system.system}>
              <b>{system.system}</b> <span>{placeOf(system)}</span>
              {system.renewed_by && system.renewed_at ? <p className={styles['note']}>{renewedWords(system.renewed_by, system.renewed_at, now)}</p> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {view.writes.length > 0 ? (
        <ul className={styles['rows']} aria-label="Writes">
          {view.writes.map((write) => (
            <li key={write.block}>
              <b>{write.block}</b> <span>{write.words}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </>
  )
}

export const NO_ADDRESS = 'No address set'

const placeOf = (system: DeployApprovalView['systems'][number]): string => {
  const address = system.address ?? NO_ADDRESS
  return system.account === null ? address : `${address}, as ${system.account}`
}

const kindOf = (view: DeployApprovalView): string =>
  view.again ? AGAIN_TITLE : view.change ? deployOfAChange(view.change.made_by) : view.fix ? `Deploy to live, a fix from ${view.fix.asked_by}’s request` : deployFrom(view.approval.sent_by)

/**
 * What an Approver decides on for a draft, all in view: In short, what it reads and changes, what looks risky, then Decline or
 * Approve and deploy, with the settings and the platform's checks under that (ADR 0061). The buttons show only to someone who may
 * decide. Everyone else reads why not, in its place (principle 9).
 */
export function DeployApproval({ view, now = new Date() }: { view: DeployApprovalView; now?: Date }) {
  const { report } = view
  const notes = riskNotes(report.flags)
  const pill = deployApprovalPill(view)
  const waiting = view.approval.status === 'waiting'
  return (
    <div className={styles['page']}>
      <div className={styles['pageHead']}>
        <div>
          <p className={styles['kind']}>{kindOf(view)}</p>
          <h1 tabIndex={-1}>{view.name}</h1>
        </div>
        <DraftPill label={pill.label} tone={pill.tone} />
      </div>
      {view.again ? (
        <section className={styles['more']} aria-label={WHAT_CHANGED}>
          <h2 className={styles['kind']}>{WHAT_CHANGED}</h2>
          <ul className={styles['rows']}>
            {view.again.moved.map((moved) => (
              <li key={moved.system}>{movedLine(moved)}</li>
            ))}
          </ul>
          <p className={styles['said']}>{SAME_WORKFLOW}</p>
        </section>
      ) : null}
      {waiting && view.you_can_decide && !view.change && !view.fix && !view.again ? <p className={styles['said']}>{NEEDS_YOUR_APPROVAL}</p> : null}
      {view.change ? <ChangeEvidence change={view.change} waiting={waiting} /> : null}
      <p className={styles['said']} data-in-short>
        <Words segments={report.in_short} />
      </p>
      {view.fix ? <FixEvidence fix={view.fix} /> : null}
      {view.approvers ? (
        <section className={styles['more']} aria-label={view.asks_on_each_run ? WHO_APPROVES_EACH_RUN : WHO_APPROVES_A_PROPOSAL}>
          <h2 className={styles['kind']}>{view.asks_on_each_run ? WHO_APPROVES_EACH_RUN : WHO_APPROVES_A_PROPOSAL}</h2>
          <p>{askWho(view.approvers, view.approval.sent_by)}{view.asks_on_each_run ? '' : ` ${NOTHING_PROPOSED_ISNT_ASKED}`}</p>
        </section>
      ) : null}
      {view.simulation ? (
        <section className={styles['more']} aria-label={ON_PRACTICE_SYSTEMS}>
          <h2 className={styles['kind']}>{ON_PRACTICE_SYSTEMS}</h2>
          <SimulationResult simulation={{ ...view.simulation, can_try_again: false }} tryAgain={NO_TRY_AGAIN} closing="deploy" />
        </section>
      ) : null}
      <section className={styles['more']} aria-label="What it reads and changes">
        <h2 className={styles['kind']}>What it reads and changes</h2>
        <Touches touches={report.touches} />
        {view.change || view.fix ? null : <ReadsAndChanges view={view} now={now} />}
      </section>
      <section className={styles['more']} aria-label="What looks risky">
        <h2 className={styles['kind']}>What looks risky</h2>
        <p>{riskyWords(notes.length)}</p>
        {notes.length > 0 ? (
          <ul className={styles['rows']}>
            {notes.map((flag, index) => (
              <Flag key={index} flag={flag} />
            ))}
          </ul>
        ) : null}
      </section>
      {waiting ? (
        view.you_can_decide ? (
          <Decide view={view} />
        ) : (
          <p className={styles['stand']}>{view.why_not}</p>
        )
      ) : (
        <Outcome view={view} />
      )}
      {report.settings.length > 0 ? (
        <section className={styles['more']} aria-label="Settings">
          <h2 className={styles['kind']}>Settings</h2>
          <Settings settings={report.settings} />
        </section>
      ) : null}
      {report.fixed.length + report.passed.length > 0 ? (
        <section className={styles['more']} aria-label="What the platform added and checked">
          <h2 className={styles['kind']}>What the platform added and checked</h2>
          <Checks report={report} />
        </section>
      ) : null}
    </div>
  )
}

export function DeployApprovalRoute() {
  const { approvalId = '' } = useParams()
  const query = useDeployApproval(approvalId)
  const now = useNow(() => new Date())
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
  return <DeployApproval key={query.data.approval_id} view={query.data} now={now} />
}
