import { beforeEach, describe, expect, it, vi } from 'vitest'
import confirmationsBob from '../../../../contracts/fixtures/people/confirmations.bob.json'
import list from '../../../../contracts/fixtures/people/list.json'
import pendingBob from '../../../../contracts/fixtures/settings/model.pending.bob.json'
import type { ConfirmationOut, Me, PendingModelOut, PersonOut } from '../../api/types'
import { Button } from '../../ui/Button'
import { ConfirmLine } from '../../ui/ConfirmLine'
import { testHooks } from '../../ui/testHooks'
import { buttonIn, elementsOf, press, pressKey, wordsOf, type Drawn } from '../../ui/testing'
import { WaitingAddress } from './ModelTab'
import { PeoplePanel, PersonRow, WaitingRole, type RowProps } from './PeopleTab'
import { confirmationsById } from './settings'

vi.mock('react', async (importOriginal) => (await import('../../ui/testHooks')).withTestHooks(await importOriginal<object>()))

interface Answers {
  readonly onSuccess?: () => void
  readonly onError?: (error: unknown) => void
  readonly onSettled?: () => void
}

/** What the panel asked the platform for, in order, and how to answer each. */
const platform = vi.hoisted(() => ({ sent: [] as string[], answers: [] as Answers[], focused: [] as string[] }))

vi.mock('../../api/settingsQueries', async (importOriginal) => {
  const mutation = (name: string) => () => ({
    isPending: false,
    mutate: (input: unknown, answers: Answers) => {
      platform.sent.push(`${name} ${JSON.stringify(input)}`)
      platform.answers.push(answers)
    },
  })
  return {
    ...(await importOriginal<object>()),
    useSetOperator: mutation('operator'),
    useChangeRole: mutation('role'),
    useSetN8nAccess: mutation('n8n access'),
    useDecideConfirmation: mutation('decide'),
  }
})

vi.mock('./SettingsParts', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  useFocusOnNextRender: () => (id: string) => platform.focused.push(id),
  useSettingsWords: () => () => 'The platform said no.',
}))

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver', 'admin'], on_list: true }
const BOB_ME: Me = { id: 'bob', display: 'Bob', roles: ['approver', 'admin'], on_list: true }
const CAROL_ME: Me = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true }
const PEOPLE = list.people as PersonOut[]
const person = (id: string) => {
  const found = PEOPLE.find((one) => one.id === id)
  if (!found) throw new Error(`the people fixture has ${id}`)
  return found
}
const DAVE = person('per_01JD4VE')
const withBob = (change: Partial<PersonOut>) => PEOPLE.map((one) => (one.id === 'bob' ? { ...one, ...change } : one))

const QUESTION = 'Remove Bob as an Approver? It ends now. Making them an Approver again needs a second Admin.'
const BOB_BOX = 'person-bob-approver'
const DRAWN_OUT = [PersonRow, WaitingRole, ConfirmLine, Button]
const REMOVE_BOB = 'role {"personId":"bob","role":"approver","on":false}'

function panel(people: readonly PersonOut[] = PEOPLE, me: Me = ALICE, confirmations: readonly ConfirmationOut[] = []): Drawn[] {
  return elementsOf(
    testHooks.draw(() => PeoplePanel({ people, confirmations, me })),
    DRAWN_OUT,
  )
}

function rowOf(elements: readonly Drawn[], name: string): Drawn[] {
  const row = elements.find((element) => element.type === PersonRow && (element.props['person'] as PersonOut).display === name)
  if (!row) throw new Error(`no row for ${name}`)
  return elementsOf(row, DRAWN_OUT)
}

function box(elements: readonly Drawn[], id: string) {
  const found = elements.find((element) => element.type === 'input' && element.props['id'] === id)
  if (!found) throw new Error(`no box ${id}`)
  return {
    checked: found.props['checked'],
    change: (checked: boolean) => (found.props['onChange'] as (event: { target: { checked: boolean } }) => void)({ target: { checked } }),
  }
}

const questionIn = (elements: readonly Drawn[]) => elements.find((element) => element.props['role'] === 'group')
const untickBob = () => box(panel(), BOB_BOX).change(false)

beforeEach(() => {
  testHooks.reset()
  platform.sent.length = 0
  platform.answers.length = 0
  platform.focused.length = 0
})

describe('removing an Approver on People and permissions', () => {
  it('sends nothing when the Approver box is unticked, and asks in the row with the box still ticked', () => {
    untickBob()
    expect(platform.sent).toEqual([])
    const bob = rowOf(panel(), 'Bob')
    expect(wordsOf(questionIn(bob))).toContain(QUESTION)
    expect(box(bob, BOB_BOX).checked).toBe(true)
  })

  it('draws the question as a group described by its sentence, Keep it first with focus, and the destructive Yes last', () => {
    untickBob()
    const bob = rowOf(panel(), 'Bob')
    const group = questionIn(bob)
    expect(group?.props['aria-label']).toBe('Remove Bob as an Approver')
    const sentence = bob.find((element) => element.props['id'] === group?.props['aria-describedby'])
    expect(wordsOf(sentence)).toBe(QUESTION)
    const labels = bob.filter((element) => element.type === 'button').map((element) => wordsOf(element))
    expect(labels.slice(-2)).toEqual(['Keep it', 'Yes, remove Approver'])
    expect(buttonIn(bob, 'Yes, remove Approver').props['className']).toMatch(/dangerOutline/)
    const keep = { focus: vi.fn() }
    ;(buttonIn(bob, 'Keep it').props['ref'] as (button: typeof keep) => void)(keep)
    expect(keep.focus).toHaveBeenCalledOnce()
  })

  it('changes nothing on Keep it, and gives focus back to the box', () => {
    untickBob()
    press(buttonIn(rowOf(panel(), 'Bob'), 'Keep it'))
    expect(platform.sent).toEqual([])
    expect(platform.focused).toEqual([BOB_BOX])
    expect(questionIn(rowOf(panel(), 'Bob'))).toBeUndefined()
  })

  it('changes nothing on Escape, from either button', () => {
    for (const label of ['Keep it', 'Yes, remove Approver']) {
      untickBob()
      expect(pressKey(buttonIn(rowOf(panel(), 'Bob'), label), 'Escape').prevented).toBe(true)
      expect(questionIn(rowOf(panel(), 'Bob'))).toBeUndefined()
    }
    expect(platform.sent).toEqual([])
  })

  it('removes the role once on Yes, even pressed twice, with focus back on the box while it is sent', () => {
    untickBob()
    const yes = buttonIn(rowOf(panel(), 'Bob'), 'Yes, remove Approver')
    press(yes)
    press(yes)
    expect(platform.sent).toEqual([REMOVE_BOB])
    expect(platform.focused).toEqual([BOB_BOX])
    const bob = rowOf(panel(), 'Bob')
    expect(questionIn(bob)).toBeUndefined()
    expect(box(bob, BOB_BOX).checked).toBe(false)
  })

  it('closes the question when a read shows they are no longer an Approver, and keeps it closed after', () => {
    untickBob()
    expect(questionIn(rowOf(panel(withBob({ approver: false })), 'Bob'))).toBeUndefined()
    expect(questionIn(rowOf(panel(withBob({ approver: true })), 'Bob'))).toBeUndefined()
  })

  it('holds Yes as busy while another row’s change is on its way, and sends it once that one settles', () => {
    box(panel(), 'person-carol-operator').change(false)
    untickBob()
    const busy = buttonIn(rowOf(panel(), 'Bob'), 'Yes, remove Approver')
    expect(busy.props['aria-busy']).toBe(true)
    press(busy)
    expect(platform.sent).toEqual(['operator {"personId":"carol","operator":false}'])
    expect(questionIn(rowOf(panel(), 'Bob'))).toBeDefined()

    platform.answers[0]?.onSuccess?.()
    platform.answers[0]?.onSettled?.()
    press(buttonIn(rowOf(panel(), 'Bob'), 'Yes, remove Approver'))
    expect(platform.sent).toEqual(['operator {"personId":"carol","operator":false}', REMOVE_BOB])
  })

  it('still asks for a new Approver at once when the box is ticked', () => {
    box(panel(), 'person-carol-approver').change(true)
    expect(platform.sent).toEqual(['role {"personId":"carol","role":"approver","on":true}'])
    expect(questionIn(rowOf(panel(), 'Carol'))).toBeUndefined()
  })
})

describe('the Admin role and your own roles (ADR 0069, section 3)', () => {
  it('asks a second Admin when the Admin box is ticked, and asks first before ending someone else’s', () => {
    box(panel(), 'person-alice-admin').change(true)
    expect(platform.sent).toEqual(['role {"personId":"alice","role":"admin","on":true}'])
    platform.answers[0]?.onSettled?.()
    box(panel(), 'person-bob-admin').change(false)
    const bob = rowOf(panel(), 'Bob')
    expect(wordsOf(questionIn(bob))).toContain('Remove Bob as an Admin? It ends now. Making them an Admin again needs a second Admin.')
    press(buttonIn(bob, 'Yes, remove Admin'))
    expect(platform.sent.at(-1)).toBe('role {"personId":"bob","role":"admin","on":false}')
  })

  it('asks before you give up your own Approver role, and says a second Admin must confirm it', () => {
    box(panel(), 'person-alice-approver').change(false)
    const alice = rowOf(panel(), 'Alice')
    expect(wordsOf(questionIn(alice))).toContain('Ask to give up your Approver role? A second Admin has to confirm it.')
    press(buttonIn(alice, 'Yes, ask'))
    expect(platform.sent).toEqual(['role {"personId":"alice","role":"approver","on":false}'])
    platform.answers[0]?.onSuccess?.()
    expect(wordsOf(rowOf(panel(), 'Alice'))).toContain('A second Admin must confirm before you give up the Approver role.')
  })

  it('sends your own Operator change at once but says it waits, with no Undo', () => {
    box(panel(), 'person-alice-operator').change(false)
    expect(platform.sent).toEqual(['operator {"personId":"alice","operator":false}'])
    platform.answers[0]?.onSuccess?.()
    const alice = rowOf(panel(), 'Alice')
    expect(wordsOf(alice)).toContain('A second Admin must confirm before you give up the Operator role.')
    expect(alice.some((element) => element.type === 'button' && wordsOf(element) === 'Undo')).toBe(false)
  })

  it('keeps Undo on someone else’s Operator change, which is at once', () => {
    box(panel(), 'person-carol-operator').change(false)
    platform.answers[0]?.onSuccess?.()
    expect(rowOf(panel(), 'Carol').some((element) => element.type === 'button' && wordsOf(element) === 'Undo')).toBe(true)
  })

  it('shows a waiting change on its box, which can’t be changed until it is decided', () => {
    const carol = rowOf(panel(), 'Carol')
    expect(box(carol, 'person-carol-admin').checked).toBe(true)
    const admin = carol.find((element) => element.type === 'input' && element.props['id'] === 'person-carol-admin')
    expect(admin?.props['disabled']).toBe(true)
    expect(wordsOf(carol)).toContain('Admin: waiting for a second Admin to confirm')
    const ending = PEOPLE.map((one) => (one.id === 'bob' ? { ...one, pending_roles: [{ role: 'admin' as const, on: false, confirmation_id: 'cfm_x', asked_by: 'bob', asked_at: '2026-11-09T03:41:00Z' }] } : one))
    const bob = rowOf(panel(ending), 'Bob')
    expect(box(bob, 'person-bob-admin').checked).toBe(false)
    expect(wordsOf(bob)).toContain('Ending Admin: waiting for a second Admin to confirm')
  })

  it('shows roles as words, with no boxes, to an Operator who is no Admin', () => {
    const carol = panel(PEOPLE, CAROL_ME)
    expect(carol.some((element) => element.type === 'input')).toBe(false)
    expect(wordsOf(rowOf(carol, 'Alice'))).toContain('Operator, Approver and Admin')
    expect(carol.some((element) => wordsOf(element) === 'Only Admins change settings.')).toBe(true)
  })

  it('lets an Admin who did not ask confirm a waiting change, and names the change', () => {
    const confirmations = confirmationsBob.confirmations as ConfirmationOut[]
    const dave = rowOf(panel(PEOPLE, BOB_ME, confirmations), 'Dave')
    press(buttonIn(dave, 'Confirm Dave as an Approver'))
    expect(platform.sent).toEqual([`decide {"confirmationId":"cfm_01JD4VE","verdict":"confirm","digest":"${confirmations[0]?.digest ?? ''}"}`])
    platform.answers[0]?.onSuccess?.()
    expect(wordsOf(rowOf(panel(PEOPLE, BOB_ME, confirmations), 'Dave'))).toContain('Dave is now an Approver.')
  })
})

describe('ending n8n access on People and permissions', () => {
  const CAROL_BOX = 'person-carol-n8n'
  const withCarol = (change: Partial<PersonOut>) => PEOPLE.map((one) => (one.id === 'carol' ? { ...one, n8n_access: true, n8n_account: 'ready' as const, ...change } : one))
  const HOLDS = withCarol({})
  const untickCarol = () => box(panel(HOLDS), CAROL_BOX).change(false)

  it('sends nothing when the box is unticked, and asks in the row with the box still ticked and the destructive Yes last', () => {
    untickCarol()
    expect(platform.sent).toEqual([])
    const carol = rowOf(panel(HOLDS), 'Carol')
    const group = questionIn(carol)
    expect(group?.props['aria-label']).toBe('End Carol’s n8n access')
    expect(wordsOf(group)).toContain('End Carol’s n8n access? Their n8n account ends too.')
    expect(box(carol, CAROL_BOX).checked).toBe(true)
    const labels = carol.filter((element) => element.type === 'button').map((element) => wordsOf(element))
    expect(labels.slice(-2)).toEqual(['Keep it', 'Yes, end n8n access'])
    expect(buttonIn(carol, 'Yes, end n8n access').props['className']).toMatch(/dangerOutline/)
  })

  it('says nothing of an account where there is none', () => {
    const none = withCarol({ n8n_account: 'none' })
    box(panel(none), CAROL_BOX).change(false)
    expect(wordsOf(questionIn(rowOf(panel(none), 'Carol')))).not.toContain('account')
  })

  it('changes nothing on Keep it, and gives focus back to the box', () => {
    untickCarol()
    press(buttonIn(rowOf(panel(HOLDS), 'Carol'), 'Keep it'))
    expect(platform.sent).toEqual([])
    expect(platform.focused).toEqual([CAROL_BOX])
    expect(questionIn(rowOf(panel(HOLDS), 'Carol'))).toBeUndefined()
  })

  it('ends it once on Yes, even pressed twice, with focus back on the box while it is sent', () => {
    untickCarol()
    const yes = buttonIn(rowOf(panel(HOLDS), 'Carol'), 'Yes, end n8n access')
    press(yes)
    press(yes)
    expect(platform.sent).toEqual(['n8n access {"personId":"carol","n8nAccess":false}'])
    expect(platform.focused).toEqual([CAROL_BOX])
    expect(questionIn(rowOf(panel(HOLDS), 'Carol'))).toBeUndefined()
  })

  it('closes the question when a read shows the access already ended', () => {
    untickCarol()
    expect(questionIn(rowOf(panel(withCarol({ n8n_access: false })), 'Carol'))).toBeUndefined()
  })

  it('still gives n8n access at once when the box is ticked', () => {
    box(panel(), CAROL_BOX).change(true)
    expect(platform.sent).toEqual(['n8n access {"personId":"carol","n8nAccess":true}'])
    expect(questionIn(rowOf(panel(), 'Carol'))).toBeUndefined()
  })
})

describe('Not now', () => {
  const variantOf = (drawn: Drawn[], label: string) => {
    const button = drawn.find((element) => element.type === Button && wordsOf(element) === label)
    if (!button) throw new Error(`no ${label} button`)
    return button.props['variant'] ?? 'secondary'
  }

  it('is the plain secondary button beside the green Confirm on a waiting Approver', () => {
    const props: RowProps = {
      person: DAVE,
      me: BOB_ME,
      admin: true,
      confirmations: confirmationsById(confirmationsBob.confirmations as ConfirmationOut[]),
      names: new Map([['alice', 'Alice']]),
      busy: null,
      changeInFlight: false,
      problem: null,
      notice: null,
      asking: null,
      onOperator: vi.fn(),
      onRole: vi.fn(),
      onN8nAccess: vi.fn(),
      onDecide: vi.fn(),
      onAsk: vi.fn(),
      onKeep: vi.fn(),
    }
    const drawn = elementsOf(PersonRow(props), [WaitingRole])
    expect(variantOf(drawn, 'Not now to Dave as an Approver')).toBe('secondary')
    expect(variantOf(drawn, 'Confirm Dave as an Approver')).toBe('approve')
  })

  it('is the plain secondary button beside Confirm address on a waiting model address', () => {
    const drawn = elementsOf(WaitingAddress({ pending: pendingBob.pending as PendingModelOut, active: null, pressed: null, problem: null, onDecide: vi.fn() }), [])
    expect(variantOf(drawn, 'Not now')).toBe('secondary')
    expect(variantOf(drawn, 'Confirm address')).toBe('approve')
  })
})
