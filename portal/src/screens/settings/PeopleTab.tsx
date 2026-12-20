import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useCacheScope } from '../../api/context'
import { useLatch } from '../../api/latch'
import { useAddPerson, useChangeRole, useConfirmations, useDecideConfirmation, useMyN8n, usePeopleList, useSetN8nAccess, useSetOperator } from '../../api/settingsQueries'
import type { ConfirmationOut, Me, PersonOut, Role } from '../../api/types'
import { Button } from '../../ui/Button'
import { ConfirmLine } from '../../ui/ConfirmLine'
import { focusIfFocusFell } from '../../ui/focus'
import { personTone } from '../../ui/personTone'
import {
  actedAsPasswordWords,
  addedWords,
  askedRoleWords,
  canChangeSettings,
  canChangeN8nAccess,
  confirmationsById,
  decidedRoleWords,
  n8nAccessWords,
  ONLY_ADMINS_WORDS,
  operatorChangeWords,
  peopleRefusalOf,
  pendingDecisionFor,
  pendingRole,
  pendingRoleWords,
  personStatusWords,
  removalQuestion,
  ROLE_NAMES,
  ROLE_RULES,
  ROLE_RULES_TITLE,
  roleRemovedWords,
  rolesWords,
  saidAfterListChange,
  saidAfterRefusal,
  undoLabel,
  emailLooksRight,
  BAD_EMAIL_WORDS,
  EMAIL_EXAMPLE_WORDS,
  undoneWords,
  type PendingRole,
  type PeopleNotice,
  type PeopleSaid,
  type Removal,
} from './settings'
import { FieldError, History, Rules, useFocusOnNextRender, useSettingsWords } from './SettingsParts'
import styles from './Settings.module.css'
import { SettingsNote } from './marks'
import { Pill } from '../../ui/Pill'

const NOTICE_ID = 'people-notice'
const PROBLEM_ID = 'people-problem'
const LEFT_ID = 'people-left'
export const PEOPLE_LEAD =
  'Operators set up workflows. Approvers approve or decline changes. Admins change settings and who has which role. People sign in with their NCS account.'

const operatorBoxId = (personId: string) => `person-${personId}-operator`
const approverBoxId = (personId: string) => `person-${personId}-approver`
const adminBoxId = (personId: string) => `person-${personId}-admin`
const n8nBoxId = (personId: string) => `person-${personId}-n8n`
const rowErrorId = (personId: string) => `person-${personId}-error`

interface Asking {
  readonly personId: string
  readonly removal: Removal
}

const BOX_OF_REMOVAL: Record<Removal, (personId: string) => string> = { operator: operatorBoxId, approver: approverBoxId, admin: adminBoxId, n8n: n8nBoxId }
const boxOfRemoval = ({ personId, removal }: Asking) => BOX_OF_REMOVAL[removal](personId)
const stillHeld = (person: PersonOut, removal: Removal) => (removal === 'n8n' ? person.n8n_access : person[removal])

const NOTHING_SAID: PeopleSaid = { notice: null, problem: null, left: null }

interface Settled {
  readonly onSuccess: () => void
  readonly onError: (error: unknown) => void
  readonly onSettled: () => void
}

interface Busy {
  readonly personId: string
  readonly act: 'operator' | 'approver' | 'admin' | 'n8n' | 'confirm' | 'not_now' | 'undo'
  readonly to?: boolean
  /** The confirmation a Confirm or Not now is for, as a row may have more than one waiting. */
  readonly confirmationId?: string
}

export function PeopleTab({ me }: { me: Me | undefined }) {
  const people = usePeopleList()
  const confirmations = useConfirmations()
  const words = useSettingsWords()
  const viewer = useCacheScope()
  if (people.isPending) {
    return (
      <section className={styles['panel']} aria-label="People and permissions">
        <p className="muted" role="status">
          Loading
        </p>
      </section>
    )
  }
  if (people.isError) {
    return (
      <section className={styles['panel']} aria-label="People and permissions">
        <p role="status">{words(people.error)}</p>
        <div className={styles['buttons']}>
          <Button onClick={() => void people.refetch()}>Try again</Button>
        </div>
      </section>
    )
  }
  return <PeoplePanel key={viewer} people={people.data} confirmations={confirmations.data} me={me} />
}

interface PanelProps {
  people: readonly PersonOut[]
  confirmations: readonly ConfirmationOut[] | undefined
  me: Me | undefined
}

export function PeoplePanel({ people, confirmations, me }: PanelProps) {
  const words = useSettingsWords()
  const admin = canChangeSettings(me)
  const setOperator = useSetOperator()
  const changeRole = useChangeRole()
  const setN8nAccess = useSetN8nAccess()
  const decide = useDecideConfirmation()
  const latch = useLatch()
  const focus = useFocusOnNextRender()
  const [said, setSaid] = useState<PeopleSaid>(NOTHING_SAID)
  const [listed, setListed] = useState(people)
  const [busy, setBusy] = useState<Busy | null>(null)
  const [asking, setAsking] = useState<Asking | null>(null)
  if (listed !== people) {
    setListed(people)
    setSaid(saidAfterListChange(listed, people, said))
    if (asking !== null && !people.some((person) => person.id === asking.personId && stillHeld(person, asking.removal))) setAsking(null)
  }
  const { notice, problem, left } = said
  const tell = (next: PeopleNotice) => setSaid((now) => ({ notice: next, problem: null, left: now.left }))

  const waiting = confirmationsById(confirmations)
  const names = new Map(people.map((person) => [person.id, person.display]))
  const noticeHasRow = notice !== null && people.some((person) => person.id === notice.personId)
  // A row that left the list takes its own error with it, so that error moves to the page.
  const problemLostRow = problem !== null && !people.some((person) => person.id === problem.personId)
  useEffect(() => {
    if (problemLostRow) document.getElementById(PROBLEM_ID)?.focus()
  }, [problemLostRow])
  // When the focused row is the one that left, focus would fall to the page body, so the line that says so takes it.
  useEffect(() => {
    if (left) focusIfFocusFell(LEFT_ID)
  }, [left])
  // A read can close the question while focus is in it, so focus goes back to the box it came from.
  const asked = useRef<Asking | null>(null)
  useEffect(() => {
    if (asked.current !== null && asking === null) focusIfFocusFell(boxOfRemoval(asked.current))
    asked.current = asking
  }, [asking])

  function change(person: PersonOut, act: Busy['act'], to: boolean | undefined, send: (done: Settled) => void, after: () => void, confirmationId?: string) {
    latch.run((settled) => {
      setBusy({ personId: person.id, act, ...(to === undefined ? {} : { to }), ...(confirmationId === undefined ? {} : { confirmationId }) })
      setSaid((now) => ({ notice: now.notice, problem: null, left: null }))
      send({
        onSuccess: after,
        onError: (error) => {
          const why = words(error, act === 'confirm' || act === 'not_now' ? 'confirmation' : 'person', person.display)
          setSaid((now) => saidAfterRefusal(now, { personId: person.id, words: why }))
        },
        onSettled: () => {
          setBusy(null)
          settled()
        },
      })
    })
  }

  function onOperator(person: PersonOut, to: boolean) {
    // A change to your own Operator role waits for a second Admin, so it has no Undo (ADR 0069, section 3).
    const own = me?.id === person.id
    const n8nEnded = !to && person.n8n_access
    const send = (done: Settled) => {
      if (!to) closeQuestion({ personId: person.id, removal: 'operator' })
      setOperator.mutate({ personId: person.id, operator: to }, done)
    }
    change(person, 'operator', to, send, () => {
      if (own) {
        tell({ personId: person.id, words: askedRoleWords(person.display, 'operator', to, true), undo: null })
        focus(NOTICE_ID)
        return
      }
      tell({ personId: person.id, words: operatorChangeWords(person.display, to, n8nEnded), undo: { name: person.display, operator: !to, n8nEnded } })
    })
  }

  function onN8nAccess(person: PersonOut, to: boolean) {
    const send = (done: Settled) => {
      if (!to) closeQuestion({ personId: person.id, removal: 'n8n' })
      setN8nAccess.mutate({ personId: person.id, n8nAccess: to }, done)
    }
    change(person, 'n8n', to, send, () => tell({ personId: person.id, words: n8nAccessWords(person.display, to), undo: null }))
  }

  function onUndo(person: PersonOut, undo: NonNullable<PeopleNotice['undo']>) {
    change(person, 'undo', undefined, (done) => setOperator.mutate({ personId: person.id, operator: undo.operator }, done), () => {
      tell({ personId: person.id, words: undoneWords(undo.name, undo.operator, undo.n8nEnded), undo: null })
      focus(operatorBoxId(person.id))
    })
  }

  function closeQuestion(closed: Asking) {
    setAsking(null)
    focus(boxOfRemoval(closed))
  }

  /** Giving an Approver's or an Admin's role, and ending your own, waits for a second Admin. Ending someone else's is at once. */
  function onRole(person: PersonOut, role: 'approver' | 'admin', to: boolean) {
    const own = me?.id === person.id
    const send = (done: Settled) => {
      if (!to) closeQuestion({ personId: person.id, removal: role })
      changeRole.mutate({ personId: person.id, role, on: to }, done)
    }
    change(person, role, to, send, () => {
      const waits = to || own
      tell({ personId: person.id, words: waits ? askedRoleWords(person.display, role, to, own) : roleRemovedWords(person.display, role), undo: null })
      // The box is disabled while the request waits, so focus would otherwise fall to the page.
      focus(NOTICE_ID)
    })
  }

  function onDecide(person: PersonOut, confirmation: ConfirmationOut, pending: PendingRole, verdict: 'confirm' | 'not_now') {
    const send = (done: Settled) => decide.mutate({ confirmationId: confirmation.confirmation_id, verdict, digest: confirmation.digest }, done)
    const after = () => {
      tell({ personId: person.id, words: decidedRoleWords(person.display, pending.role, pending.on, verdict === 'confirm'), undo: null })
      focus(NOTICE_ID)
    }
    change(person, verdict, undefined, send, after, confirmation.confirmation_id)
  }

  function onAdded(person: PersonOut, asked: readonly Role[]) {
    tell({ personId: person.id, words: addedWords(person.display, asked), undo: null })
    focus(NOTICE_ID)
  }

  function noticeFor(person: PersonOut | null) {
    if (!notice) return null
    const undo = notice.undo
    return (
      <div id={NOTICE_ID} tabIndex={-1} className={styles['said']}>
        <span>{notice.words}</span>
        {undo && person && admin ? (
          <Button loading={busy?.act === 'undo'} onClick={() => onUndo(person, undo)}>
            {undoLabel(undo)}
          </Button>
        ) : null}
      </div>
    )
  }

  return (
    <section className={styles['panel']} aria-labelledby="people-heading">
      <h2 id="people-heading" className={styles['sectionTitle']}>
        People
      </h2>
      <p className={styles['note']}>{PEOPLE_LEAD}</p>
      {admin ? null : <p className={styles['note']}>{ONLY_ADMINS_WORDS}</p>}
      <p className="visually-hidden" role="status">
        {problem?.words ?? notice?.words ?? ''}
      </p>
      <p className="visually-hidden" role="status">
        {left?.words ?? ''}
      </p>
      {left ? (
        <div id={LEFT_ID} tabIndex={-1} className={styles['said']}>
          <span>{left.words}</span>
        </div>
      ) : null}
      {notice && !noticeHasRow ? noticeFor(null) : null}
      {problemLostRow ? (
        <div id={PROBLEM_ID} tabIndex={-1}>
          <FieldError id={rowErrorId(problem.personId)} words={problem.words} />
        </div>
      ) : null}
      <ul className={styles['people']} aria-label="People on the list">
        {people.map((person) => (
          <PersonRow
            key={person.id}
            person={person}
            me={me}
            admin={admin}
            confirmations={waiting}
            names={names}
            busy={busy?.personId === person.id ? busy : null}
            changeInFlight={busy !== null}
            problem={problem?.personId === person.id ? problem.words : null}
            notice={notice?.personId === person.id ? noticeFor(person) : null}
            asking={asking?.personId === person.id ? asking.removal : null}
            onOperator={(to) => onOperator(person, to)}
            onRole={(role, to) => onRole(person, role, to)}
            onAsk={(removal) => setAsking({ personId: person.id, removal })}
            onKeep={(removal) => closeQuestion({ personId: person.id, removal })}
            onN8nAccess={(to) => onN8nAccess(person, to)}
            onDecide={(confirmation, pending, verdict) => onDecide(person, confirmation, pending, verdict)}
          />
        ))}
      </ul>
      {admin ? <AddPerson onAdded={onAdded} /> : null}
      <Rules title={ROLE_RULES_TITLE} rules={ROLE_RULES} />
      <History area="people" />
    </section>
  )
}

export interface RowProps {
  person: PersonOut
  me: Me | undefined
  admin: boolean
  confirmations: ReadonlyMap<string, ConfirmationOut>
  names: ReadonlyMap<string, string>
  busy: Busy | null
  changeInFlight: boolean
  problem: string | null
  notice: ReactNode
  asking: Removal | null
  onOperator: (to: boolean) => void
  onRole: (role: 'approver' | 'admin', to: boolean) => void
  onN8nAccess: (to: boolean) => void
  onDecide: (confirmation: ConfirmationOut, pending: PendingRole, verdict: 'confirm' | 'not_now') => void
  onAsk: (removal: Removal) => void
  onKeep: (removal: Removal) => void
}

/** A box shows the change that waits, so a waiting grant is ticked and a waiting end is not, and it can't be changed until it is decided. */
function tickedNow(busy: Busy | null, act: Busy['act'], held: boolean, pending: PendingRole | null): boolean {
  if (busy?.act === act && busy.to !== undefined) return busy.to
  return pending ? pending.on : held
}

export function PersonRow({ person, me, admin, confirmations, names, busy, changeInFlight, problem, notice, asking, onOperator, onRole, onN8nAccess, onDecide, onAsk, onKeep }: RowProps) {
  const tone = personTone(person.display)
  const own = me?.id === person.id
  // n8n's sign-in stays the real person's under Act as (ADR 0069, section 5), so the chosen person's row speaks of them, not to you.
  const actedAs = own && me?.real_person != null
  const status = personStatusWords(person, own && !actedAs)
  const waiting = { operator: pendingRole(person, 'operator'), approver: pendingRole(person, 'approver'), admin: pendingRole(person, 'admin') }
  const n8nTicked = busy?.act === 'n8n' && busy.to !== undefined ? busy.to : person.n8n_access
  const n8nAllowed = canChangeN8nAccess(person)
  const describedBy = problem ? rowErrorId(person.id) : undefined
  const roleBox = (role: 'approver' | 'admin', id: string) => (
    <label className={`${styles['check']} ${styles['roleSlot']}`}>
      <input
        type="checkbox"
        id={id}
        checked={tickedNow(busy, role, person[role], waiting[role])}
        disabled={waiting[role] !== null}
        aria-describedby={describedBy}
        onChange={(event) => (event.target.checked ? onRole(role, true) : onAsk(role))}
      />
      {ROLE_NAMES[role]}
      <span className="visually-hidden"> for {person.display}</span>
    </label>
  )

  return (
    <li className={styles['person']}>
      <span className={styles['initial']} style={{ background: tone.bg, color: tone.ink }} aria-hidden="true">
        {person.display.charAt(0)}
      </span>
      <div className={styles['who']}>
        <b>
          {person.display}
          {own ? <span className={styles['tag']}>You</span> : null}
        </b>
        <span className={styles['small']}>{person.email}</span>
        {status ? <span className={styles['small']}>{status}</span> : null}
      </div>
      {admin ? (
        <div className={styles['roles']}>
          <label className={`${styles['check']} ${styles['roleSlot']}`}>
            <input
              type="checkbox"
              id={operatorBoxId(person.id)}
              checked={tickedNow(busy, 'operator', person.operator, waiting.operator)}
              disabled={waiting.operator !== null}
              aria-describedby={describedBy}
              onChange={(event) => (event.target.checked || own || !person.n8n_access ? onOperator(event.target.checked) : onAsk('operator'))}
            />
            Operator<span className="visually-hidden"> for {person.display}</span>
          </label>
          {roleBox('approver', approverBoxId(person.id))}
          {roleBox('admin', adminBoxId(person.id))}
          {n8nAllowed ? (
            <label className={`${styles['check']} ${styles['roleSlot']}`}>
              <input
                type="checkbox"
                id={n8nBoxId(person.id)}
                checked={n8nTicked}
                aria-describedby={describedBy}
                onChange={(event) => (event.target.checked ? onN8nAccess(true) : onAsk('n8n'))}
              />
              n8n access<span className="visually-hidden"> for {person.display}</span>
            </label>
          ) : (
            <span className={styles['roleSlot']} aria-hidden="true" />
          )}
        </div>
      ) : (
        <p className={styles['rolesText']}>{rolesWords(person)}</p>
      )}
      {(me?.real_person?.id ?? me?.id) === person.id && person.n8n_access ? <MyN8nLine /> : null}
      {/* Under Act as, the password link is the chosen person's alone, so the row says so in a note that is hard to miss, where the link would be. */}
      {actedAs && person.n8n_access && person.n8n_account === 'invited' ? (
        <div className={styles['rowNote']}>
          <SettingsNote tone="info" data-acted-as-password>
            {actedAsPasswordWords(person.display)}
          </SettingsNote>
        </div>
      ) : null}
      {asking ? (
        <div className={styles['rowNote']}>
          <ConfirmLine
            {...removalQuestion(person, asking, own)}
            keep="Keep it"
            busy={changeInFlight}
            onKeep={() => onKeep(asking)}
            onYes={() => (asking === 'n8n' ? onN8nAccess(false) : asking === 'operator' ? onOperator(false) : onRole(asking, false))}
          />
        </div>
      ) : null}
      {person.pending_roles.map((pending) => (
        <WaitingRole
          key={pending.confirmation_id}
          person={person}
          pending={pending}
          confirmation={confirmations.get(pending.confirmation_id)}
          me={me}
          askedByName={names.get(pending.asked_by) ?? 'an Admin'}
          busy={busy?.confirmationId === pending.confirmation_id ? busy : null}
          onDecide={onDecide}
        />
      ))}
      {problem ? (
        <div className={styles['rowNote']}>
          <FieldError id={rowErrorId(person.id)} words={problem} />
        </div>
      ) : null}
      {notice ? <div className={styles['rowNote']}>{notice}</div> : null}
    </li>
  )
}

interface WaitingRoleProps {
  person: PersonOut
  pending: PendingRole
  confirmation: ConfirmationOut | undefined
  me: Me | undefined
  askedByName: string
  busy: Busy | null
  onDecide: RowProps['onDecide']
}

/** One role change that waits for a second Admin, with Confirm and Not now for an Admin who may decide it. */
export function WaitingRole({ person, pending, confirmation, me, askedByName, busy, onDecide }: WaitingRoleProps) {
  const can = pendingDecisionFor(confirmation, pending, me, confirmation?.asked_by_name ?? askedByName)
  const role = ROLE_NAMES[pending.role]
  const what = pending.on ? `${person.display} as an ${role}` : `the end of ${person.display}’s ${role} role`
  return (
    <div className={styles['rowNote']}>
      <Pill tone="wait">{pendingRoleWords(pending)}</Pill>
      {can.can !== 'decide' ? <span className={styles['small']}>{can.words}</span> : null}
      {confirmation && (can.can === 'decide' || can.can === 'not_now_only') ? (
        <span className={styles['buttons']}>
          <Button loading={busy?.act === 'not_now'} onClick={() => onDecide(confirmation, pending, 'not_now')}>
            Not now<span className="visually-hidden"> to {what}</span>
          </Button>
          {can.can === 'decide' ? (
            <Button variant="approve" loading={busy?.act === 'confirm'} onClick={() => onDecide(confirmation, pending, 'confirm')}>
              Confirm<span className="visually-hidden"> {what}</span>
            </Button>
          ) : null}
        </span>
      ) : null}
    </div>
  )
}

function MyN8nLine() {
  const mine = useMyN8n(true)
  const link = mine.data?.set_password_url ?? null
  const whyNot = mine.data?.why_not ?? null
  if (link) {
    return (
      <div className={styles['rowNote']}>
        <a href={link} target="_blank" rel="noopener noreferrer">
          Set your n8n password
        </a>
      </div>
    )
  }
  return whyNot ? (
    <div className={styles['rowNote']}>
      <span className={styles['small']}>{whyNot}</span>
    </div>
  ) : null
}

type AddField = 'email' | 'display' | 'roles' | 'form'

const ADD_IDS: Record<AddField, string> = { email: 'add-email', display: 'add-name', roles: 'add-operator', form: 'add-submit' }
const addErrorId = (field: AddField) => `add-${field}-error`

function AddPerson({ onAdded }: { onAdded: (person: PersonOut, asked: readonly Role[]) => void }) {
  const words = useSettingsWords()
  const add = useAddPerson()
  const latch = useLatch()
  const focus = useFocusOnNextRender()
  const [email, setEmail] = useState('')
  const [display, setDisplay] = useState('')
  const [operator, setOperator] = useState(true)
  const [approver, setApprover] = useState(false)
  const [adminRole, setAdminRole] = useState(false)
  const [errors, setErrors] = useState<Partial<Record<AddField, string>>>({})

  function fail(next: Partial<Record<AddField, string>>) {
    setErrors(next)
    const first = (['email', 'display', 'roles', 'form'] as const).find((field) => next[field])
    if (first) focus(ADD_IDS[first])
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    const problems: Partial<Record<AddField, string>> = {}
    if (!email.trim()) problems.email = 'Type the person’s work email.'
    else if (!emailLooksRight(email.trim())) problems.email = BAD_EMAIL_WORDS
    if (!display.trim()) problems.display = 'Type the person’s name.'
    if (!operator && !approver && !adminRole) problems.roles = 'Choose at least one role.'
    if (Object.keys(problems).length > 0) {
      fail(problems)
      return
    }
    latch.run((settled) => {
      setErrors({})
      add.mutate(
        { email: email.trim(), display: display.trim(), operator, approver, admin: adminRole },
        {
          onSuccess: (person) => {
            setEmail('')
            setDisplay('')
            setOperator(true)
            setApprover(false)
            setAdminRole(false)
            onAdded(person, person.pending_roles.filter((pending) => pending.on).map((pending) => pending.role))
          },
          onError: (error) => {
            const refusal = peopleRefusalOf(error)
            const said = words(error)
            if (refusal === 'bad_email' || refusal === 'already_on_the_list') fail({ email: said })
            else if (refusal === 'no_role') fail({ roles: said })
            else fail({ form: said })
          },
          onSettled: settled,
        },
      )
    })
  }

  const describe = (field: AddField) => (errors[field] ? addErrorId(field) : undefined)

  return (
    <form className={styles['form']} onSubmit={onSubmit} noValidate aria-labelledby="add-heading">
      <h3 id="add-heading">Add a person</h3>
      <div className={styles['grid']}>
        <div className={styles['field']}>
          <label htmlFor={ADD_IDS.email}>Work email</label>
          <input
            id={ADD_IDS.email}
            className={styles['input']}
            type="email"
            inputMode="email"
            autoComplete="off"
            spellCheck={false}
            maxLength={254}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            aria-invalid={errors.email ? true : undefined}
            aria-describedby={['add-email-help', describe('email')].filter(Boolean).join(' ')}
          />
          <span className={styles['help']} id="add-email-help">
            {EMAIL_EXAMPLE_WORDS}
          </span>
          <FieldError id={addErrorId('email')} words={errors.email} />
        </div>
        <div className={styles['field']}>
          <label htmlFor={ADD_IDS.display}>Name</label>
          <input
            id={ADD_IDS.display}
            className={styles['input']}
            type="text"
            autoComplete="off"
            maxLength={120}
            value={display}
            onChange={(event) => setDisplay(event.target.value)}
            aria-invalid={errors.display ? true : undefined}
            aria-describedby={describe('display')}
          />
          <FieldError id={addErrorId('display')} words={errors.display} />
        </div>
      </div>
      <fieldset className={styles['fieldset']} aria-describedby={['add-roles-help', describe('roles')].filter(Boolean).join(' ')}>
        <legend>Roles</legend>
        <div className={styles['roles']}>
          <label className={styles['check']}>
            <input id={ADD_IDS.roles} type="checkbox" checked={operator} onChange={(event) => setOperator(event.target.checked)} />
            Operator
          </label>
          <label className={styles['check']}>
            <input type="checkbox" checked={approver} onChange={(event) => setApprover(event.target.checked)} />
            Approver
          </label>
          <label className={styles['check']}>
            <input type="checkbox" checked={adminRole} onChange={(event) => setAdminRole(event.target.checked)} />
            Admin
          </label>
        </div>
        <span className={styles['help']} id="add-roles-help">
          The Approver and Admin roles start once a second Admin confirms them.
        </span>
        <FieldError id={addErrorId('roles')} words={errors.roles} />
      </fieldset>
      <div className={styles['buttons']}>
        <Button id={ADD_IDS.form} type="submit" variant="primary" loading={add.isPending}>
          Add
        </Button>
      </div>
      <FieldError id={addErrorId('form')} words={errors.form} />
    </form>
  )
}
