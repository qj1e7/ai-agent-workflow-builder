import { useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { canChangeSettings } from '../../api/me'
import { useMe } from '../../api/queries'
import type { CheckView, DraftedWorkflowView } from '../../api/types'
import { Button } from '../../ui/Button'
import { IconCheck, IconX } from '../../ui/icons'
import { isSystemId } from '../settings/systems'
import { SystemForm } from '../settings/SystemForm'
import { AnswerPicks } from './DraftedSettings'
import styles from './Drafted.module.css'

export const CHECKS_HEADING = 'Checks before deploy'
export const PICK_ONE_WORDS = 'Pick one of these.'
export const OPERATORS_FIX_WORDS = 'Admins add, update and fix systems.'

type State = CheckView['state']

/** How each state reads: the mark's name for a screen reader, and whether the line has something to do. State is never colour alone. */
const STATES: Readonly<Record<State, { readonly mark: string; readonly ok: boolean }>> = {
  passed: { mark: 'Found', ok: true },
  not_found: { mark: 'Not found', ok: false },
  not_added: { mark: 'Not added', ok: false },
  not_working: { mark: 'Not working', ok: false },
  no_answer: { mark: 'No answer', ok: false },
  doesnt_fit: { mark: 'Doesn’t fit', ok: false },
  not_checked: { mark: 'Not checked', ok: true },
}

/** The lines to show: while a question is still open only the ones that fail, so the question stays the one thing to do. */
export function checksShown(view: Pick<DraftedWorkflowView, 'checks' | 'question'>): readonly CheckView[] {
  const checks = view.checks ?? []
  return view.question === null ? checks : failingChecks(checks)
}

/** The checks Deploy to live waits for. */
export const failingChecks = (checks: readonly CheckView[]): readonly CheckView[] => checks.filter((check) => !STATES[check.state].ok)

const startWords = (check: CheckView): string => (check.state === 'not_added' ? `${check.system} isn’t added yet. Let’s add it.` : `${check.system} isn’t working. Let’s fix it.`)
const buttonWords = (check: CheckView): string => `${check.state === 'not_added' ? 'Add' : 'Fix'} ${check.system}`

interface FixProps {
  readonly check: CheckView
  readonly admin: boolean
  readonly open: boolean
  readonly onToggle: () => void
  readonly onCancel: () => void
  readonly onDone: () => void
}

/** The way to put a system right: a button for an Admin, who changes systems (ADR 0069), the form inline under it, and words for anyone else. */
export function SystemFix({ check, admin, open, onToggle, onCancel, onDone }: FixProps) {
  if (!admin) return <span className={styles['note']}>{OPERATORS_FIX_WORDS}</span>
  if (check.system_id === null || !isSystemId(check.system_id)) return null
  return (
    <>
      <span className={styles['picks']}>
        <Button aria-expanded={open} onClick={onToggle}>
          {buttonWords(check)}
        </Button>
      </span>
      {open ? (
        <>
          <p className={styles['note']}>{startWords(check)}</p>
          <SystemForm system={check.system_id} onCancel={onCancel} onDone={onDone} />
        </>
      ) : null}
    </>
  )
}

/** What reads the checks: a drafted card, a set-up card's deploy, a change to a live workflow and a fix. */
const REREAD = ['drafted', 'systems', 'planner-deploy', 'use-case', 'fix']

/** Once a system is saved, the card and the systems are read again, so the check runs at once. */
function SystemFixing({ check, admin }: { check: CheckView; admin: boolean }) {
  const [open, setOpen] = useState(false)
  const queryClient = useQueryClient()
  return (
    <SystemFix
      check={check}
      admin={admin}
      open={open}
      onToggle={() => setOpen((was) => !was)}
      onCancel={() => setOpen(false)}
      onDone={() => {
        setOpen(false)
        void Promise.all(REREAD.map((key) => queryClient.invalidateQueries({ queryKey: [key] })))
      }}
    />
  )
}

function CheckRow({ view, check, admin, notFound }: { view: DraftedWorkflowView | undefined; check: CheckView; admin: boolean; notFound: ReactNode }) {
  const { mark, ok } = STATES[check.state]
  const setting = check.state === 'not_found' ? view?.settings.find((candidate) => candidate.id === check.setting) : undefined
  return (
    <li className={`${styles['part']} ${styles['check']}`} data-state={check.state}>
      <span className={styles['icon']} role="img" aria-label={mark}>
        {ok ? <IconCheck aria-hidden="true" /> : <IconX aria-hidden="true" />}
      </span>
      <span className={styles['value']}>
        <span>
          {ok ? check.words : <b>{check.words}</b>}
          {check.state === 'not_found' && setting ? <> {PICK_ONE_WORDS}</> : null}
        </span>
        {view && setting ? <AnswerPicks view={view} setting={setting} /> : null}
        {check.state === 'not_found' && !setting && notFound ? <span className={styles['picks']}>{notFound}</span> : null}
        {check.state === 'not_added' || check.state === 'not_working' ? <SystemFixing check={check} admin={admin} /> : null}
      </span>
    </li>
  )
}

/**
 * The lines themselves, under their heading. A drafted card passes its view, so a place not found can be picked again there. A set-up
 * card, a change and a fix pass only their checks: each has its own way to answer. `notFound` is that way for a place not found, as a
 * change's button to its sandbox copy, drawn on the line itself.
 */
export function CheckLines({ checks, view, notFound = null }: { checks: readonly CheckView[]; view?: DraftedWorkflowView; notFound?: ReactNode }) {
  const admin = canChangeSettings(useMe().data)
  if (checks.length === 0) return null
  return (
    <div className={styles['checks']}>
      <p className={styles['checksHead']}>{CHECKS_HEADING}</p>
      <ul className={styles['parts']} aria-label={CHECKS_HEADING}>
        {checks.map((check, index) => (
          <CheckRow key={`${check.state}-${check.system}-${String(index)}`} view={view} check={check} admin={admin} notFound={notFound} />
        ))}
      </ul>
    </div>
  )
}

/** What the platform read from the real systems before a deploy, line by line. It only shows them: the platform decides if Deploy to live is there. */
export function ChecksBeforeDeploy({ view }: { view: DraftedWorkflowView }) {
  if (view.state !== 'draft' || view.in_n8n !== null) return null
  return <CheckLines checks={checksShown(view)} view={view} />
}
