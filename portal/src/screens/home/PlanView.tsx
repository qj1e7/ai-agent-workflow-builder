import { useId, useState } from 'react'
import type { DiscoveryReply } from '../../api/types'
import { Button } from '../../ui/Button'
import { ConfirmLine } from '../../ui/ConfirmLine'
import { IconBell, IconBrief, IconCheck, IconClock, IconFork, IconLock, IconPencil, IconShield, IconTicket, type Icon } from '../../ui/icons'
import { Link } from '../../ui/Link'
import { Pill } from '../../ui/Pill'
import { useShownInPanel } from '../../ui/sidePanel'
import { workflowPath } from '../workflows/workflow'
import { useChat, usePlanner } from './ChatProvider'
import { changedFacts, readyForReview, type Planner } from './discovery'
import { ProtoIcon } from './ProtoIcon'
import styles from './PlanView.module.css'

const ICONS: Readonly<Record<string, Icon>> = {
  source: IconFork, approval: IconShield, schedule: IconClock, project: IconTicket, title: IconTicket,
  outcome: IconTicket, notice: IconBell, channel: IconBell, sequence: IconBell,
}

const focusBox = () => requestAnimationFrame(() => document.getElementById('planner-box')?.focus())

function Notice({ plan, planner }: { plan: DiscoveryReply; planner: Planner }) {
  const id = useId()
  if (plan.field !== 'notice' && !plan.allow_notice) return null
  return (
    <div className={styles['notice']}>
      <input
        id={id}
        aria-describedby={`${id}-scope`}
        type="checkbox"
        checked={plan.allow_notice}
        onChange={event => event.target.checked
          ? planner.tell('allow_notice', 'Allow only the approval notice in Teams.')
          : planner.tell('remove_notice', 'Remove permission for the approval notice in Teams.')}
      />
      <span>
        <label htmlFor={id}>Allow only the approval notice in Teams</label>
        <span id={`${id}-scope`}>Other posts stay blocked. Changing the plan clears this permission.</span>
      </span>
    </div>
  )
}

export function PlanQuestion({ plan, active }: { plan: DiscoveryReply; active: boolean }) {
  const planner = usePlanner()
  const beside = useShownInPanel({ kind: 'plan', id: plan.plan_id })
  const [explain, setExplain] = useState(false)
  const current = active && planner?.plan === plan && !planner.review
  const preview = current ? planner.preview : null
  return (
    <>
      {current && preview ? (
        <div><Button small icon={IconClock} onClick={() => planner.tell('schedule', preview)}>
          Use {preview.replace(/^Every /, 'every ')}
        </Button></div>
      ) : null}
      {plan.question ? <p><strong>{plan.question}</strong></p> : null}
      {current && plan.why ? (
        <div>
          <button type="button" className={styles['why']} aria-expanded={explain} onClick={() => setExplain(!explain)}>
            <ProtoIcon name="question" /> Why ask?
          </button>
          {explain ? <p className={styles['reason']}>{plan.why}</p> : null}
        </div>
      ) : null}
      {current && !beside ? <Notice plan={plan} planner={planner} /> : null}
      {current && plan.can_pause ? <div><Button small onClick={() => planner.pause(true)}>Pause planning</Button></div> : null}
      {current && readyForReview(plan) ? <p><strong>Review your plan before creating a draft.</strong></p> : null}
    </>
  )
}

export function PlanStatus({ planner, busy }: { planner: Planner; busy: boolean }) {
  const refresh = () => planner.tell('refresh', 'Refresh my plan.')
  switch (planner.review?.kind) {
    case 'resume':
      return (
        <div className={styles['recovery']}>
          <p role="status">You were planning in this tab. Resume to check the latest details.</p>
          <Button variant="primary" loading={busy} onClick={refresh}>{busy ? 'Resuming…' : 'Resume planning'}</Button>
        </div>
      )
    case 'creating':
      return <p role="status">Creating your draft…</p>
    case 'unknown':
      return (
        <div className={styles['recovery']}>
          <p role="alert">I didn’t get confirmation. You can check again without creating a second draft.</p>
          <Button variant="primary" onClick={planner.create}>Check draft status</Button>
        </div>
      )
    case 'unavailable':
      return <p role="alert">I couldn’t confirm this draft. Check Workflows and your saved drafts before starting a new chat.</p>
    case 'stale':
      return (
        <div className={styles['recovery']}>
          <p role="alert">This plan changed or expired. Refresh it before sending any changes.</p>
          <Button variant="primary" loading={busy} onClick={refresh}>{busy ? 'Refreshing…' : 'Refresh plan'}</Button>
        </div>
      )
    case 'paused':
      return (
        <div className={styles['recovery']}>
          <p role="status">Planning paused in this tab. No draft has been created.</p>
          <Button onClick={() => { planner.pause(false); focusBox() }}>Resume planning</Button>
        </div>
      )
    default:
      return null
  }
}

export function DiscardPlan({ planner }: { planner: Planner }) {
  const [confirm, setConfirm] = useState(false)
  return confirm ? (
    <ConfirmLine
      groupName="Discard plan"
      question="Discard this plan and keep the chat?"
      keep="Keep planning"
      yes="Discard plan"
      onKeep={() => { setConfirm(false); focusBox() }}
      onYes={() => { setConfirm(false); planner.tell('cancel', 'Discard this plan.') }}
    />
  ) : (
    <button type="button" className={styles['why']} onClick={() => setConfirm(true)}>Discard plan</button>
  )
}

export function planHeading(planner: Planner | null) {
  const ready = planner?.plan && readyForReview(planner.plan)
  const tab = ready ? 'Review' : 'Plan'
  if (planner?.review?.kind === 'unknown') return { title: 'Draft status', tab }
  if (planner?.review?.kind === 'stale') return { title: 'Plan needs a refresh', tab }
  return { title: ready ? 'Review your plan' : 'Plan so far', tab }
}

export function PlanPanel({ narrow }: { narrow: boolean }) {
  const { planner, text, thread, busy, closePanel, problem } = useChat()
  const plan = planner?.plan
  if (!planner || !plan) return null
  const ready = readyForReview(plan)
  const changed = changedFacts(thread, plan)
  const editing = planner.review?.kind === 'editing'
  const locked = !!planner.review && !editing
  const issue = text.trim() ? 'Send or clear your message before creating a draft.'
    : editing ? 'Finish or cancel your change in chat.' : 'Retry your last message in chat.'
  const edit = (label: string, field?: string) => {
    planner.edit(label, field)
    if (narrow) closePanel()
    focusBox()
  }
  return (
    <div className={styles['panel']}>
      <div className={styles['summary']}>
        <p className={styles['version']}>Plan version {plan.revision}</p>
        {!locked && !busy ? (
          planner.canCreate ? <Pill tone="ok">Ready</Pill>
            : <Pill tone="wait">{ready ? 'Changes pending' : 'Needs input'}</Pill>
        ) : null}
      </div>
      {plan.similar && !locked ? (
        <p className={styles['related']}>
          <Link to={workflowPath(plan.similar)}>{plan.similar.name}</Link> uses this repository and Jira project.
          {' '}You’re creating a separate draft.
        </p>
      ) : null}
      <ol className={styles['facts']} aria-label="Plan details">
        {plan.facts.map((fact, index) => {
          const Symbol = ICONS[fact.field] ?? IconBrief
          return (
            <li key={`${fact.field}-${index}`}>
              <span className={styles['icon']} data-field={fact.field}><Symbol size={19} /></span>
              <div className={styles['detail']}>
                <span>{fact.label} {changed.has(fact.field) ? <strong className={styles['changed']}>Updated</strong> : null}</span>
                <strong>{fact.value}</strong>
                {fact.note ? <span>{fact.note}</span> : null}
              </div>
              {!locked && !busy && fact.field !== 'quiet' && fact.field !== 'limits' ? (
                <button type="button" aria-label={`Change ${fact.label}`} className={styles['pencil']} onClick={() => edit(fact.label, fact.field)}>
                  <IconPencil size={19} />
                </button>
              ) : null}
            </li>
          )
        })}
      </ol>
      <div className={styles['foot']}>
        {locked ? <PlanStatus planner={planner} busy={busy} /> : busy ? <p role="status">Checking your reply…</p> : (
          <>
            {plan.blocked && plan.message ? <p className={styles['warning']}>{plan.message}</p> : null}
            {!editing ? <Notice plan={plan} planner={planner} /> : null}
            {ready ? (
              <>
                <p className={styles['safety']}><IconLock size={17} /> The draft stays off. Going live is a separate step.</p>
                {!planner.canCreate ? <p className={styles['warning']}>{problem ?? issue}</p> : null}
                <div className={styles['actions']}>
                  <Button onClick={() => edit('Plan')}>Change in chat</Button>
                  <Button variant="primary" icon={IconCheck} disabled={!planner.canCreate} onClick={planner.create}>Create draft</Button>
                </div>
              </>
            ) : (
              <>
                {narrow && plan.question ? <p>{plan.question}</p> : null}
                {narrow ? <Button onClick={() => { closePanel(); focusBox() }}>Reply in chat</Button> : <p className="muted">You can change any detail in chat.</p>}
              </>
            )}
          </>
        )}
      </div>
    </div>
  )
}
