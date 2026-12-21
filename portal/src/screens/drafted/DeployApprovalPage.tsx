import { useState } from 'react'
import { useParams } from 'react-router'
import { useErrorWords } from '../../api/context'
import { useDecideDeploy, useDeployApproval } from '../../api/draftedQueries'
import { useUseCase } from '../../api/queries'
import { useNow } from '../../api/ticking'
import { pressOnce, useLatch } from '../../api/latch'
import type { DeployApprovalView, DeployDeclineReason, DeployDecisionIn } from '../../api/types'
import { ApiError } from '../../api/client'
import { tourMark } from '../../tour/mark'
import { Button, ButtonLink } from '../../ui/Button'
import { CardFold } from '../../ui/Card'
import { cx } from '../../ui/cx'
import { cutBelow, cutTexts, pressedLate } from '../decision/card'
import { DecisionCard, Line } from '../decision/DecisionCard'
import { InFull } from '../decision/InFull'
import { MoreToRead } from '../decision/MoreToRead'
import { Checks, NamesAsText, Settings, Touches } from '../explain/Report'
import { useFocusAfter } from '../run/questions'
import { StatusBox } from '../run/StatusBox'
import { CHECK_TEAMS, type StageTone } from '../run/words'
import { renewedWords } from '../settings/systems'
import { NotFoundPage } from '../../shell/NotFoundPage'
import { StatusPills } from '../workflows/Status'
import { approveWords, askWho, proposalRule, WHO_APPROVES_A_PROPOSAL, WHO_APPROVES_EACH_RUN, whoApprovesAbove } from './drafted'
import { ChangeChecks, FIX_IT_SET, keepsRunning } from './ChangeEvidence'
import { Compared } from './Compared'
import { FixEvidence } from './FixEvidence'
import { NO_TRY_AGAIN as NO_TRY, SimulationResult } from './SimulationResult'
import styles from './Drafted.module.css'
import page from './DeployApproval.module.css'
import { runWhen } from '../workflows/times'

const notFound = (error: unknown): boolean => error instanceof ApiError && error.status === 404

export const PICK_A_REASON = 'Pick a reason first'

const OPEN_THE_RUN = 'Open the run'
const OPEN_THE_WORKFLOW = 'Open the workflow'
const DELETED_SINCE = 'The workflow was deleted since.'

const TONE: Readonly<Record<DeployApprovalView['card']['state'], StageTone>> = { waiting: 'wait', approved: 'ok', declined: 'bad', ended: 'quiet', invalid: 'bad' }

/** The box under the title says where the request stands: whether this person decides, or the card's own word for it. It holds no button. */
function Standing({ view }: { view: DeployApprovalView }) {
  const { card } = view
  const decides = card.state === 'waiting' && view.you_can_decide
  const heading = decides ? 'Needs your decision' : card.state === 'waiting' ? 'Waiting for an Approver' : card.tag
  return <StatusBox heading={heading} line={card.state === 'waiting' ? (decides ? 'Nothing goes live unless you approve.' : 'Nothing goes live until an Approver approves it.') : ''} tone={TONE[card.state]} />
}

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

/** Once it is approved, where the workflow stands now and the way to it: to its run for a fix, to its page for a change, and to the workflow once a draft is on. */
function After({ view }: { view: DeployApprovalView }) {
  const { approval, after_yes: after, change, deploy, fix } = view
  if (approval.status !== 'approved') return null
  if (after && fix) return <WorkflowNow useCaseId={fix.use_case_id} next={{ words: OPEN_THE_RUN, to: `/runs/${encodeURIComponent(fix.run_id)}`, workflow: false }} />
  if (after && change) return <WorkflowNow useCaseId={change.use_case_id} next={{ words: OPEN_THE_WORKFLOW, to: workflowPage(change.use_case_id), workflow: true }} />
  if (deploy?.state === 'on' && deploy.use_case_id) return <WorkflowNow useCaseId={deploy.use_case_id} next={{ words: 'Open it', to: workflowPage(deploy.use_case_id), workflow: true }} />
  return null
}

interface DecideProps {
  readonly view: DeployApprovalView
  readonly pending: boolean
  readonly send: (body: DeployDecisionIn) => void
}

function Decide({ view, pending, send }: DecideProps) {
  const [declining, setDeclining] = useState(false)
  const [reason, setReason] = useState<DeployDeclineReason | null>(null)
  return (
    <div className={styles['decide']}>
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
              <Button variant="danger-outline" loading={pending} onClick={() => send({ verdict: 'decline', digest: view.digest, reason })}>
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
          <Button variant="approve" loading={pending} onClick={() => send({ verdict: 'approve', digest: view.digest })}>
            {approveWords(view)}
          </Button>
          <Button onClick={() => setDeclining(true)}>Decline</Button>
        </div>
      )}
    </div>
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
        </p>
      ) : null}
    </section>
  )
}

/**
 * What the Approver reads beside the card because the card doesn't hold it: what Fix it for me set, the version that runs meanwhile,
 * each key renewed, which ADR 0061 puts where a deploy is read, and the whole of any text the card cut.
 */
function MoreAboutIt({ view, now }: { view: DeployApprovalView; now: Date }) {
  const { card, change, systems } = view
  const renewed = systems.flatMap(({ system, renewed_by: by, renewed_at: at }) => (by && at ? [{ system, words: renewedWords(by, at, now, system) }] : []))
  const meanwhile = change && card.state === 'waiting' ? keepsRunning(change.base_version) : null
  const fixed = change?.fixed ?? []
  if (renewed.length === 0 && meanwhile === null && fixed.length === 0 && cutTexts(card).length === 0) return null
  return (
    <div className={styles['box']} data-more>
      {fixed.length > 0 ? (
        <section className={styles['more']} aria-label={FIX_IT_SET}>
          <h2 className={styles['section']}>{FIX_IT_SET}</h2>
          <ul className={styles['rows']}>
            {fixed.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </section>
      ) : null}
      {meanwhile ? <p>{meanwhile}</p> : null}
      {renewed.length > 0 ? (
        <ul className={styles['rows']} aria-label="Keys renewed">
          {renewed.map(({ system, words }) => (
            <li key={system}>
              <b>{system}</b> {words}
            </li>
          ))}
        </ul>
      ) : null}
      <InFull card={card} heading="h2" />
    </div>
  )
}

/**
 * A deploy's approval page (ADR 0075). It leads with the decision card, whose words are platform-api's, and the practice result, so a
 * failed case is read before the buttons. Then what the card doesn't hold: a change's or a fix's evidence beside it, what differs from
 * the version in use (ADR 0074), and the settings, the steps and the platform's checks folded in Details. The buttons show only to someone who may decide. Everyone else reads why not.
 */
export function DeployApproval({ view }: { view: DeployApprovalView }) {
  const { card, report } = view
  const now = useNow(() => new Date())
  const words = useErrorWords()
  const latch = useLatch()
  const decide = useDecideDeploy(view.approval_id)
  const { ref: stands, request: focusStands } = useFocusAfter<HTMLParagraphElement>()
  const send = (body: DeployDecisionIn) => pressOnce(latch, (outcome) => decide.mutate(body, outcome), { onSuccess: focusStands })
  const late = pressedLate(card, decide.error)
  const waiting = card.state === 'waiting'
  const practice = view.simulation ?? view.change?.simulation ?? null
  const evidence = view.change ? <ChangeChecks change={view.change} /> : view.fix ? <FixEvidence fix={view.fix} /> : null
  return (
    <NamesAsText.Provider value>
      <div className={page['wrap']} data-narrow data-review>
        <div className={styles['page']}>
          <div className={cx(styles['layout'], evidence !== null && styles['withEvidence'])}>
            <div className={styles['lead']} {...tourMark('decision')}>
              <DecisionCard card={card} heading="h1" highRisk={view.needs?.level === 'high'} standsRef={stands} lead={<Standing view={view} />}>
                {practice ? <SimulationResult simulation={{ ...practice, can_try_again: false }} tryAgain={NO_TRY} closing={waiting ? 'approval' : 'none'} decides={view.you_can_decide} line /> : null}
                {waiting && view.approval.posted === 'unconfirmed' ? <p className={styles['note']} role="status">{CHECK_TEAMS}</p> : null}
                {decide.error ? (
                  <p className={styles['problem']} role="alert">
                    {late ? <Line line={late} /> : words(decide.error)}
                  </p>
                ) : null}
                {waiting && view.you_can_decide ? <MoreToRead parts={cutBelow(card)} /> : null}
                {waiting ? view.you_can_decide ? <Decide view={view} pending={decide.isPending} send={send} /> : <p className={styles['stand']}>{view.why_not}</p> : <After view={view} />}
                {view.approval.reminded.map((one) => (
                  <p key={one.at} className={styles['note']}>
                    {runWhen(one.at, now)}: {one.said}
                  </p>
                ))}
              </DecisionCard>
            </div>
            {evidence ? <div className={cx(styles['box'], styles['evidence'])}>{evidence}</div> : null}
            <div className={styles['rest']}>
              <MoreAboutIt view={view} now={now} />
              {view.compared ? <Compared compared={view.compared} /> : null}
              <div className={styles['box']} data-details>
                <CardFold summary="Details">
                  <WhoApproves view={view} />
                  <section className={styles['more']} aria-label="What it reads and changes">
                    <h2 className={styles['section']}>What it reads and changes</h2>
                    <Touches touches={report.touches} />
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
