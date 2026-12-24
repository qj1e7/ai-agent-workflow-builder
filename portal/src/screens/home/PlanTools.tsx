import { useEffect, useId, useRef, useState, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import type { DiscoveryReply } from '../../api/types'
import { Button } from '../../ui/Button'
import { IconChevronRight, IconClock, IconSearch } from '../../ui/icons'
import { readyForReview, type Planner } from './discovery'
import { ProtoIcon } from './ProtoIcon'
import chat from './Planner.module.css'
import styles from './PlanTools.module.css'

type Tool = 'project' | 'repository' | 'schedule' | 'examples'

const TITLES: Record<Tool, string> = {
  project: 'Find a Jira project',
  repository: 'Find a GitHub repository',
  schedule: 'Set schedule',
  examples: 'Ways to reply',
}

const DAYS = [
  ['every_day', 'Every day'], ['weekdays', 'Every weekday'],
  ['monday', 'Every Monday'], ['tuesday', 'Every Tuesday'], ['wednesday', 'Every Wednesday'],
  ['thursday', 'Every Thursday'], ['friday', 'Every Friday'], ['saturday', 'Every Saturday'],
  ['sunday', 'Every Sunday'], ['manual', 'Only run it manually'],
] as const

export function replyHint(plan: DiscoveryReply): string {
  if (readyForReview(plan)) return 'Ask a question or describe a change…'
  if (plan.field === 'project') return 'Type a project key or reply in your own words…'
  return 'Reply in your own words…'
}

export function editPrompt(field: string, label: string): string {
  switch (field) {
    case '': return 'Tell me what to change and what to use instead.'
    case 'project': return 'Try “Change the project to …” with the Jira key.'
    case 'source': return 'Try “Watch … instead” with the repository name.'
    case 'title': return 'Try “Change the ticket title to …” with the new title.'
    case 'schedule': return 'Describe when it should run or choose Set schedule.'
    default: return `What should change in “${label}”?`
  }
}

function helper(plan: DiscoveryReply, planner: Planner): Tool | null {
  const field = planner.review?.kind === 'editing' ? planner.review.field : plan.field
  if (field === 'schedule' || field === 'half') return 'schedule'
  if (!plan.choices.length || field !== plan.field) return null
  if (field === 'source') return 'repository'
  return field === 'project' ? 'project' : null
}

function Examples({ plan }: { plan: DiscoveryReply }) {
  return (
    <>
      <p>Use your own words. You can answer several things at once, ask a question or change a detail.</p>
      <ul className={styles['examples']}>
        {plan.field === 'project' && plan.choices[0] ? <li>“Use Jira project {plan.choices[0].value}.”</li> : null}
        {plan.field === 'source' && plan.choices[0] ? <li>“Check {plan.choices[0].value}.”</li> : null}
        {plan.field === 'outcome' ? <li>“Open a Jira ticket after approval.”</li> : null}
        {plan.field === 'approval' ? <li>“Ask an Approver first.”</li> : null}
        {plan.field === 'title' ? <li>“Weekly patch review”</li> : null}
        {plan.field === 'half' ? <li>“am” or “pm”</li> : null}
        {plan.field === 'notice' ? <li>“Who approves?”</li> : null}
        {plan.field !== 'half' ? <li>“Every Monday at 9 am.”</li> : null}
        {plan.day ? <li>“Actually, make that Friday instead.”</li> : null}
        <li>“What have we got so far?”</li>
        <li>“Does this create anything now?”</li>
      </ul>
    </>
  )
}

interface ToolBody {
  readonly plan: DiscoveryReply
  readonly pick: (text: string) => void
  readonly close: () => void
}

function Finder({ plan, pick, repository }: Omit<ToolBody, 'close'> & { repository: boolean }) {
  const [term, setTerm] = useState('')
  const choices = plan.choices.filter(({ value, label }) => `${value} ${label}`.toLowerCase().includes(term.trim().toLowerCase()))
  return (
    <>
      <label className={styles['input']}>
        {repository ? 'Repository name or owner' : 'Project name or key'}
        <input type="text" value={term} onChange={event => setTerm(event.target.value)} autoComplete="off" />
      </label>
      <p className="muted" role="status">{choices.length ? `${choices.length} available` : 'No matches. Try another name or reply in chat.'}</p>
      <ul className={styles['choices']}>
        {choices.map(({ value, label }) => (
          <li key={value}>
            <button type="button" onClick={() => pick(value)}>
              <span>{label.includes(value) ? label : `${value} · ${label}`}</span>
              <IconChevronRight size={18} />
            </button>
          </li>
        ))}
      </ul>
    </>
  )
}

function Schedule({ plan, pick, close }: ToolBody) {
  const needsTime = plan.facts.some(fact => fact.field === 'title')
  const [day, setDay] = useState(needsTime && plan.day === 'manual' ? '' : plan.day ?? '')
  const [at, setAt] = useState(plan.at ?? '')
  const manual = day === 'manual'
  const submit = () => {
    const selected = DAYS.find(([id]) => id === day)
    if (selected && (manual || at)) pick(manual ? selected[1] : `${selected[1]} at ${at}`)
  }
  return (
    <form className={styles['schedule']} onSubmit={event => { event.preventDefault(); event.stopPropagation(); submit() }}>
      <label className={styles['input']}>
        How often?
        <select value={day} required onChange={event => setDay(event.target.value)}>
          <option value="">Choose when to run</option>
          {DAYS.map(([id, label]) => needsTime && id === 'manual' ? null : <option key={id} value={id}>{label}</option>)}
        </select>
      </label>
      {!manual ? (
        <label className={styles['input']}>
          Time ({plan.zone})
          <input type="time" value={at} required min="00:00" step={300} onChange={event => setAt(event.target.value)} />
          <span>Use a five-minute interval, such as 9:05 am.</span>
        </label>
      ) : null}
      <div className={styles['actions']}>
        <Button onClick={close}>Cancel</Button>
        <Button type="submit" variant="primary">Use schedule</Button>
      </div>
    </form>
  )
}

function ToolDialog({ tool, planner, plan, dismiss }: { tool: Tool; planner: Planner; plan: DiscoveryReply; dismiss: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()
  useEffect(() => {
    const el = dialog.current
    if (!el) return
    if (!el.open) el.showModal()
    el.querySelector<HTMLElement>('input, select')?.focus()
  }, [])
  const close = () => dialog.current?.close()
  const pick = (text: string) => {
    close()
    if (tool !== 'examples') planner.tell(tool, text)
  }
  return createPortal(
    <dialog className={styles['dialog']} ref={dialog} aria-labelledby={title} onClose={dismiss}>
      <div className={styles['head']}>
        <h2 id={title}>{TITLES[tool]}</h2>
        <Button small onClick={close}>Close</Button>
      </div>
      {tool === 'examples' ? <Examples plan={plan} /> : tool === 'schedule'
        ? <Schedule plan={plan} close={close} pick={pick} />
        : <Finder plan={plan} pick={pick} repository={tool === 'repository'} />}
    </dialog>,
    document.body,
  )
}

export function PlanTools({ planner, plan, box, busy }: { planner: Planner; plan: DiscoveryReply; box: RefObject<HTMLTextAreaElement | null>; busy: boolean }) {
  const [show, setShow] = useState<Tool | null>(null)
  const tool = helper(plan, planner)
  const open = (target: Tool) => { if (!busy) setShow(target) }
  const dismiss = () => {
    setShow(null)
    box.current?.focus()
  }
  return (
    <>
      {!tool && (plan.field === 'connection' || plan.field === 'route') && !planner.review ? (
        <button className={styles['helper']} type="button" disabled={busy} onClick={() => planner.tell('refresh', 'Check again.')}>
          Check again
        </button>
      ) : null}
      {tool ? (
        <button className={styles['helper']} type="button" aria-haspopup="dialog" disabled={busy} onClick={() => open(tool)}>
          {tool === 'schedule' ? <IconClock size={16} /> : <IconSearch size={16} />}
          {tool === 'schedule' ? 'Set schedule' : tool === 'project' ? 'Find project' : 'Find repository'}
        </button>
      ) : null}
      <button className={chat['examples']} type="button" aria-haspopup="dialog" aria-disabled={busy || undefined} onClick={() => open('examples')}>
        <ProtoIcon name="spark" size={16} /> Examples
      </button>
      {show ? <ToolDialog tool={show} planner={planner} plan={plan} dismiss={dismiss} /> : null}
    </>
  )
}
