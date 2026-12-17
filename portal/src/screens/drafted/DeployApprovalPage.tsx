import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { useErrorWords } from '../../api/context'
import { useDecideDeploy, useDeployApproval } from '../../api/draftedQueries'
import { useUseCase } from '../../api/queries'
import { useNow } from '../../api/ticking'
import { pressOnce, useLatch } from '../../api/latch'
import type { AfterYesView, DeployApprovalView, DeployDeclineReason, DeployDecisionIn } from '../../api/types'
import { ApiError } from '../../api/client'
import { tourMark } from '../../tour/mark'
import { Button, ButtonLink } from '../../ui/Button'
import { CardFold } from '../../ui/Card'
import { useFromChat } from '../../ui/fromChat'
import { IconAlert, IconCheck, IconChevronLeft, IconClock, IconFork, IconGate, IconInfo, IconPencil, type Icon } from '../../ui/icons'
import { Checks, Flag, NamesAsText, Settings, Touches, Words } from '../explain/Report'
import { approvalPill, endsLine, YOUR_YES } from '../run/approvalWords'
import { DraftPill } from '../home/Building'
import { andList } from '../run/words'
import { NotFoundPage } from '../../shell/NotFoundPage'
import { StatusPills } from '../workflows/Status'
import { deployOfAFix, AGAIN_TITLE, approveWords, askWho, decideLine, proposalRule, WHO_APPROVES_A_PROPOSAL, WHO_APPROVES_EACH_RUN, whoApprovesAbove, deployFrom, highRiskWords, deployLines, declinedWords, GONE_WORDS, movedLine, NOT_CONNECTED_RISK, notConnectedWords, riskNotes, riskyWords, SAME_WORKFLOW, STAYS_OFF, WHAT_CHANGED, type PillWords } from './drafted'
import { deployOfAChange, ChangeChecks, ChangeWhat } from './ChangeEvidence'
import { FixEvidence } from './FixEvidence'
import { NO_TRY_AGAIN as NO_TRY, SimulationResult } from './SimulationResult'
import styles from './Drafted.module.css'
import workflowStyles from '../workflows/Workflows.module.css'
import { runWhen } from '../workflows/times'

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
    case 'ended':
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
  // Its deploy ended before an answer, so the deploy's own line says why, as the draft's card does (ADR 0061, amended 13 Dec 2026).
  if (status === 'ended') return <DeployOutcome view={view} />
  return (
    <>
      {view.after_yes ? (
        <>
          <p className={styles['ok']}>{view.approval.approved_by.length > 0 ? `Approved by ${andList(view.approval.approved_by)}.` : 'Approved.'}</p>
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
  const line = decideLine(view)
  const send = (body: DeployDecisionIn) => pressOnce(latch, (outcome) => decide.mutate(body, outcome), { onSuccess: () => setProblem(null), onError: (error) => setProblem(words(error)) })
  return (
    <div className={styles['decide']}>
      {line ? (
        <p className={styles['said']} data-needs>
          {line}
        </p>
      ) : null}
      {declining ? (
        <>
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
          <div className={styles['actions']}>
            {reason === null ? (
              <span className={styles['stand']}>{PICK_A_REASON}</span>
            ) : (
              <Button variant="danger-outline" loading={decide.isPending} onClick={() => send({ verdict: 'decline', digest: view.digest, reason })}>
                Decline
              </Button>
            )}
            <Button
              onClick={() => {
                setDeclining(false)
                setReason(null)
              }}
            >
              Cancel
            </Button>
          </div>
        </>
      ) : (
        <div className={styles['actions']}>
          <Button variant="approve" loading={decide.isPending} onClick={() => send({ verdict: 'approve', digest: view.digest })}>
            {approveWords(view)}
          </Button>
          <Button onClick={() => setDeclining(true)}>Decline</Button>
        </div>
      )}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </div>
  )
}

/**
 * In Details, each system the deploy record names, in words and never as an address or an account. The platform's own practice copy
 * says so, and one that isn't connected says that. A system that is just in place needs no line of its own. A Tell's place says where
 * it posts in the platform's own words (ADR 0063, section 4), once for all its places.
 */
function Systems({ view, gone }: { view: DeployApprovalView; gone: ReadonlySet<string> }) {
  const rows = view.systems.flatMap((system): { system: string | null; words: string }[] => {
    if (system.said) return [{ system: null, words: system.said }]
    const words = system.practice ? `A practice copy, not your real ${system.system}.` : system.address === null || gone.has(system.system) ? 'Not connected yet.' : null
    return words === null ? [] : [{ system: system.system, words }]
  })
  const shown = rows.filter((row, index) => rows.findIndex((other) => other.system === row.system && other.words === row.words) === index)
  if (shown.length === 0) return null
  return (
    <ul className={styles['rows']} aria-label="Systems">
      {shown.map((row) => (
        <li key={`${row.system ?? ''}${row.words}`}>
          {row.system === null ? (
            <span>{row.words}</span>
          ) : (
            <>
              <b>{row.system}</b> <span>{row.words}</span>
            </>
          )}
        </li>
      ))}
    </ul>
  )
}

/**
 * Each write, and whether it waits for an Approver on each run, in one plain sentence after what looks risky, as the sketch's per-run
 * line. A write a step guards is no risk, so it never sits in the risks' list (W16h A3).
 */
function WritesPerRun({ view }: { view: DeployApprovalView }) {
  if (view.writes.length === 0) return null
  return <p className={styles['note']}>{view.writes.map((write) => `“${write.block}” ${write.words}.`).join(' ')}</p>
}

const GLANCE_ICON: Readonly<Record<string, Icon>> = { When: IconClock, Does: IconFork, Changes: IconPencil, 'Asks an Approver': IconGate }

/** The row for a step that asks only above a number of records, from the platform's own number and sentence (ADR 0070, section 5). */
const ASKS_AN_APPROVER = 'Asks an Approver'
const askRow = (view: DeployApprovalView): { readonly label: string; readonly said: readonly { readonly text: string; readonly quoted: boolean }[] } | null =>
  typeof view.asks_above === 'number' ? { label: ASKS_AN_APPROVER, said: [{ text: `Above ${String(view.asks_above)} ${view.asks_above === 1 ? 'record' : 'records'}.${view.asks_note ? ` ${view.asks_note}` : ''}`, quoted: false }] } : null

/**
 * I2 (team lead, 7 Dec 2026): When, Does and Changes, each with a small icon tile, as code built them from the version being
 * approved, never from the AI's words (principle 6). A report the checker couldn't read has none, so the summary stands instead.
 */
function Glance({ view }: { view: DeployApprovalView }) {
  const { report } = view
  if (report.glance.length === 0) {
    return (
      <p className={styles['lead']} data-in-short>
        <Words segments={report.summary} />
      </p>
    )
  }
  return (
    <dl className={styles['glance']} data-in-short>
      {[...report.glance, ...[askRow(view)].filter((row) => row !== null)].map((row) => {
        const Mark = GLANCE_ICON[row.label] ?? IconInfo
        return (
          <div key={row.label}>
            <dt>
              <span className={styles['tile']}>
                <Mark size={18} />
              </span>
              {row.label}
            </dt>
            <dd>
              <Words segments={row.said} />
            </dd>
          </div>
        )
      })}
    </dl>
  )
}

function whenAsked({ asks_above: above, asks_on_each_run: eachRun }: DeployApprovalView): { title: string; rule: string } {
  if (above != null) return { title: whoApprovesAbove(above), rule: '' }
  return eachRun ? { title: WHO_APPROVES_EACH_RUN, rule: '' } : { title: WHO_APPROVES_A_PROPOSAL, rule: proposalRule() }
}

/** Who approves on each run, and each write's own line: Details, not the decision (I2). Null when there is neither. */
function WhoApproves({ view }: { view: DeployApprovalView }) {
  const writes = view.change || view.fix ? null : <WritesPerRun view={view} />
  if (!view.approvers && (writes === null || view.writes.length === 0)) return null
  const when = whenAsked(view)
  return (
    <section className={styles['more']} aria-label="Who approves">
      {writes}
      {view.approvers ? (
        <p className={styles['note']}>
          <b>{when.title}</b> {askWho(view.approvers, view.approval.sent_by)}
          {when.rule && ` ${when.rule}`}
          {view.asks_note && ` ${view.asks_note}`}
        </p>
      ) : null}
    </section>
  )
}

const kindOf = (view: DeployApprovalView): string =>
  view.again ? AGAIN_TITLE : view.change ? deployOfAChange(view.change.made_by) : view.fix ? deployOfAFix(view.fix.asked_by) : deployFrom(view.approval.sent_by, view.made_by ?? null)

function Back() {
  if (useFromChat()) return null
  return (
    <Link to="/workflows" className={workflowStyles['back']}>
      <IconChevronLeft size={16} />
      Workflows
    </Link>
  )
}

/**
 * What an Approver decides on for a draft, in the order they read it: a back link, the title and pill, a warning when a system it
 * posts to isn't connected, then boxes: What it does, and beside it Checks (what looks risky, the practice run in one line, then Decline
 * or Approve and deploy). Once decided, the practice line no longer says what Deploy to live will do. The settings, the systems and the
 * platform's checks are folded under that, in Details (ADR 0061, redrawn 6 Dec 2026). Two columns from 900px of page width, else one. The buttons show only to someone who may
 * decide. Everyone else reads why not, in its place (principle 9).
 */
export function DeployApproval({ view }: { view: DeployApprovalView }) {
  const { report } = view
  const notes = riskNotes(report.flags)
  const pill = deployApprovalPill(view)
  const waiting = view.approval.status === 'waiting'
  const now = useNow(() => new Date())
  const ends = waiting ? endsLine(view.approval.expires_at, 'deploy', now) : null
  const warning = notConnectedWords(report.touches)
  const risky = report.risky
  const high = highRiskWords(view.needs)
  const gone = new Set(report.touches.filter((touch) => touch.not_connected && touch.system !== null).map((touch) => touch.system ?? ''))
  // A change's practice run leads with the draft's, above the buttons, so a failed case is read before the yes (12 Dec walk).
  const practice = view.simulation ?? view.change?.simulation ?? null
  return (
    <NamesAsText.Provider value>
      <div className={styles['page']}>
        <Back />
        <div className={styles['pageHead']}>
          <h1 tabIndex={-1}>{view.name}</h1>
          <DraftPill label={pill.label} tone={pill.tone} />
        </div>
        <p className={styles['kind']}>{kindOf(view)}</p>
        {warning !== null ? (
          <p className={styles['warn']} role="note">
            <IconAlert aria-hidden="true" />
            <span>{warning}</span>
          </p>
        ) : null}
        <div className={styles['layout']}>
          <div className={styles['what']}>
            {view.again ? (
              <section className={styles['box']} aria-label={WHAT_CHANGED}>
                <h2 className={styles['section']}>{WHAT_CHANGED}</h2>
                <ul className={styles['rows']}>
                  {view.again.moved.map((moved) => (
                    <li key={moved.system}>{movedLine(moved)}</li>
                  ))}
                </ul>
                <p className={styles['said']}>{SAME_WORKFLOW}</p>
              </section>
            ) : null}
            {view.change ? (
              <div className={styles['box']}>
                <ChangeWhat change={view.change} waiting={waiting} />
              </div>
            ) : null}
            {view.fix ? (
              <div className={styles['box']}>
                <FixEvidence fix={view.fix} />
              </div>
            ) : null}
            <section className={styles['box']} aria-label="What it does">
              <h2 className={styles['section']}>What it does</h2>
              <Glance view={view} />
            </section>
          </div>
          <div className={styles['side']}>
            <section className={styles['box']} aria-label="Checks">
              <h2 className={styles['section']}>Checks</h2>
              <section className={styles['more']} aria-label="What looks risky">
                {high === null ? null : <p data-high-risk>{high}</p>}
                {risky > 0 ? (
                  <>
                    <p>{riskyWords(risky)}</p>
                    <ul className={styles['rows']}>
                      {warning !== null ? (
                        <li>
                          <b>{NOT_CONNECTED_RISK}</b> <span className={styles['note']}>{warning}</span>
                        </li>
                      ) : null}
                      {notes.map((flag, index) => (
                        <Flag key={index} flag={flag} />
                      ))}
                    </ul>
                  </>
                ) : high === null ? (
                  <p className={styles['tick']}>
                    <IconCheck aria-hidden="true" />
                    <span>{riskyWords(0)}</span>
                  </p>
                ) : null}
              </section>
              {practice ? <SimulationResult simulation={{ ...practice, can_try_again: false }} tryAgain={NO_TRY} closing={waiting ? 'approval' : 'none'} decides={view.you_can_decide} line /> : null}
              <div className={styles['foot']} {...tourMark('decision')}>
                {waiting ? view.you_can_decide ? <Decide view={view} /> : <p className={styles['stand']}>{view.why_not}</p> : <Outcome view={view} />}
                {ends ? <p className={styles['note']}>{ends}</p> : null}
                {view.approval.reminded.map((one) => (
                  <p key={one.at} className={styles['note']}>
                    {runWhen(one.at, now)}: {one.said}
                  </p>
                ))}
              </div>
            </section>
            {view.change ? (
              <div className={styles['box']}>
                <ChangeChecks change={view.change} />
              </div>
            ) : null}
          </div>
          <div className={styles['box']} data-details>
            <CardFold summary="Details">
              <WhoApproves view={view} />
              <section className={styles['more']} aria-label="What it reads and changes">
                <h2 className={styles['section']}>What it reads and changes</h2>
                <Touches touches={report.touches} />
                {view.change || view.fix ? null : <Systems view={view} gone={gone} />}
              </section>
              {report.settings.length > 0 ? (
                <section className={styles['more']} aria-label="Settings">
                  <h2 className={styles['section']}>Settings</h2>
                  <Settings settings={report.settings} />
                </section>
              ) : null}
              {report.fixed.length + report.passed.length > 0 ? (
                <section className={styles['more']} aria-label="What the platform added and checked">
                  <h2 className={styles['section']}>What the platform added and checked</h2>
                  <Checks report={report} />
                </section>
              ) : null}
            </CardFold>
          </div>
        </div>
      </div>
    </NamesAsText.Provider>
  )
}

export function DeployApprovalRoute() {
  const { approvalId = '' } = useParams()
  const query = useDeployApproval(approvalId)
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
  return <DeployApproval key={query.data.approval_id} view={query.data} />
}
