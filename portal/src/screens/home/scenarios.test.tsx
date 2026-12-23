import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import newerRevision from '@contracts/fixtures/builder/drafted.newer-revision.json'
import ready from '@contracts/fixtures/builder/drafted.ready.json'
import tooSlow from '@contracts/fixtures/planner/answer.offline.too_slow.json'
import reportCard from '@contracts/fixtures/planner/answer.setup_card.json'
import trouble from '@contracts/fixtures/planner/answer.offline.trouble.json'
import { createActAs, withActAs } from '../../api/actAs'
import { ApiProvider } from '../../api/context'
import { createDevSession, type Session } from '../../api/session'
import type { DraftedWorkflowView, Me, NewerRevisionOut, OfflineReply, PlannerReply } from '../../api/types'
import { draftedKey } from '../../api/draftedQueries'
import { ANY_BLOCK } from '../drafted/drafted'
import { EDIT_FIRST, TRY_AGAIN, type Page } from './AnswerCards'
import { changedSince, ChatProvider, NEWEST_NOT_SHOWN, SEND_FAILED, useChat, type Chat } from './ChatProvider'
import { deskOf, desksReducer, EMPTY_DESK, type Changing, type Desk, type DeskAction, type Desks } from './chatState'
import { Thread } from './Thread'
import { askOf, EMPTY, threadReducer, type Thread as ThreadState } from './threadState'

/*
 * Baseline for the Portal side of the Planner acceptance scenarios in docs/handover/planner-development-plan.md.
 * A plain `it` holds today. An `it.fails` states what the scenario requires, so it fails until that is built
 * and then shows up as a test to switch back to `it`.
 *
 * ChatProvider keeps its desks in useReducer. A page drawn on the server never draws again, so the mock below
 * writes down every action the provider dispatches, and each test folds them into the desks with desksReducer.
 */
const world = vi.hoisted(() => ({ dispatched: [] as unknown[] }))

vi.mock('react', async (importOriginal) => {
  const real = await importOriginal<{ useReducer: (...args: unknown[]) => [unknown, (action: unknown) => void] }>()
  return {
    ...real,
    useReducer: (...args: unknown[]) => {
      const [state, dispatch] = real.useReducer(...args)
      return [
        state,
        (action: unknown) => {
          world.dispatched.push(action)
          dispatch(action)
        },
      ]
    },
  }
})

const ORIGIN = 'http://portal.test'
const ALICE = 'alice'
const CHAT_A = '0b5c2f0e-6a8e-4c1e-9d0a-1f2e3d4c5b6a'
const READY = ready as DraftedWorkflowView
const DRAFTED_ID = READY.drafted_id
const REVISION_3: DraftedWorkflowView = { ...READY, revision: 3, card_revision: 3 }
const CHANGING: Changing = { draftedId: DRAFTED_ID, name: 'Release check', revision: 2 }
const NEWER_BELOW = 'A newer revision is below.'
/** The platform's 409 for a change of revision 2 once revision 3 exists. */
const NEWER_REVISION: NewerRevisionOut = newerRevision
const STILL_DRAFTING = 'It’s still drafting.'

const TASK = 'Draft one Jira ticket for KAN when I press Run now. Ask before creating it. Never post to Teams.'
const TITLE = 'Call it Weekly review.'
const CHANGE = 'Make it 10 am instead.'
const B_TASK = 'Summarise open bugs in KAN'
const B_MORE = 'and send it to me'

const CLARIFY: PlannerReply = { trace_id: null, answer: 'reply', form: 'clarify', text: 'What should the ticket be called?', choices: ['Weekly review', 'Release check'], offer: null, looked_at: [], about: [], offered: [], software: null, parts: [] }
const ANSWER: PlannerReply = { trace_id: null, answer: 'reply', form: 'answer', text: 'An Approver who is not a party approves it.', choices: [], offer: null, looked_at: [], about: [], offered: [], software: null, parts: [] }
const DRAFT_STARTED: PlannerReply = { trace_id: null, answer: 'draft_started', drafted_id: DRAFTED_ID, refused: null, parts: [] }
const TOO_SLOW = tooSlow as OfflineReply
const TROUBLE = trouble as OfflineReply

interface Seen {
  readonly method: string
  readonly path: string
  readonly key: string | null
  readonly body: unknown
}

interface Dispatched {
  readonly user: string
  readonly action: DeskAction
}

interface Held {
  readonly promise: Promise<Response>
  readonly settle: (outcome: Response | Error) => void
}

const isDispatched = (value: unknown): value is Dispatched => typeof value === 'object' && value !== null && 'user' in value && 'action' in value

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

/** A platform answer the test hands over when it chooses, to play a reply that comes back late. */
function later(): Held {
  let settle: Held['settle'] = () => undefined
  const promise = new Promise<Response>((resolve, reject) => {
    settle = (outcome) => (outcome instanceof Error ? reject(outcome) : resolve(outcome))
  })
  return { promise, settle }
}

const lost = () => Promise.reject(new TypeError('fetch failed'))

async function settle(): Promise<void> {
  for (let turn = 0; turn < 10; turn += 1) await new Promise((resolve) => setTimeout(resolve, 0))
}

const signedIn = (user: string): Session => createDevSession({ getItem: () => user, setItem: () => undefined })

const isChange = (seen: Pick<Seen, 'method' | 'path'>) => seen.method === 'POST' && seen.path === `/api/v1/drafted-workflows/${DRAFTED_ID}/changes`
const isPlanner = (seen: Pick<Seen, 'method' | 'path'>) => seen.method === 'POST' && seen.path === '/api/v1/planner/answer'
const isDraftWrite = (seen: Seen) => seen.method === 'POST' && /^\/api\/v1\/drafted-workflows\/[^/]+\/(changes|deploy|answers)$/.test(seen.path)
const pathOf = (request: Request) => ({ method: request.method, path: new URL(request.url).pathname })

function Grab({ onChat }: { onChat: (chat: Chat) => void }) {
  onChat(useChat())
  return null
}

/**
 * One person's Home with a fake platform. `chat` draws ChatProvider from the desks as they stand and hands back
 * what the page would call. `act` plays something the person does that needs no provider, such as typing.
 */
function harness(start: Desks, platform: (request: Request) => Response | Promise<Response>, discovery = false, recoverDrafts = false) {
  world.dispatched.length = 0
  const queryClient = new QueryClient()
  const seen: Seen[] = []
  const platformFetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const request = input instanceof Request ? input : new Request(input, init)
    const raw = await request.clone().text()
    const body: unknown = raw === '' ? null : JSON.parse(raw)
    seen.push({ ...pathOf(request), key: request.headers.get('Idempotency-Key'), body })
    return platform(request)
  }
  const desks = (): Desks => world.dispatched.filter(isDispatched).reduce<Desks>(desksReducer, start)
  return {
    seen,
    queryClient,
    desk: (user: string): Desk => deskOf(desks(), user),
    act: (user: string, action: DeskAction) => void world.dispatched.push({ user, action }),
    chat: (session: Session): Chat => {
      const drawn: Chat[] = []
      renderToStaticMarkup(
        <QueryClientProvider client={queryClient}>
          <ApiProvider session={session} platformFetch={platformFetch} origin={ORIGIN} baseUrl={ORIGIN}>
            <ChatProvider initial={desks()} discovery={discovery} recoverDrafts={recoverDrafts}>
              <Grab onChat={(chat) => drawn.push(chat)} />
            </ChatProvider>
          </ApiProvider>
        </QueryClientProvider>,
      )
      const [chat] = drawn
      if (chat === undefined) throw new Error('the chat was not drawn')
      return chat
    },
  }
}

const answeredIn = (thread: ThreadState, typed: string, reply: PlannerReply, chat = CHAT_A): ThreadState =>
  threadReducer(threadReducer(thread, { type: 'sent', text: typed, chat }), { type: 'answered', reply, typed, chat })

/** A chat where the Planner started a draft and the person pressed Ask for a change on it. */
const changingDesk = (text: string): Desk => ({ ...EMPTY_DESK, thread: answeredIn(EMPTY, TASK, DRAFT_STARTED), text, changing: CHANGING })

const shown = (desk: Desk): string[] =>
  desk.thread.messages.map((m) => {
    if (m.kind === 'me') return `me:${m.text}`
    if (m.kind === 'reply') return `reply:${m.typed}`
    if (m.kind === 'drafted') return `drafted:${String(m.revision)}`
    return m.kind
  })

/** Chat A is still waiting on something when they press New chat, then send B and start typing more. */
async function moveOnToChatB(h: ReturnType<typeof harness>): Promise<void> {
  h.chat(signedIn(ALICE)).newChat()
  h.act(ALICE, { type: 'typed', text: B_TASK })
  h.chat(signedIn(ALICE)).sendText()
  await settle()
  h.act(ALICE, { type: 'typed', text: B_MORE })
}

describe('a conversation before a draft exists', () => {
  const plan = {
    answer: 'discovery', plan_id: 'plan-1', revision: 1, review_id: null, name: 'Release check',
    message: 'I found Kubernetes on GitHub.', question: 'What should happen next?', why: 'You choose what changes.',
    field: 'outcome', blocked: false, allow_notice: false, can_pause: false,
    facts: [{ field: 'source', label: 'GitHub', value: 'kubernetes/kubernetes', note: null }],
    choices: [], day: null, at: null, zone: 'Asia/Singapore', parts: [], trace_id: null,
  } as const
  const reviewed = { ...plan, revision: 2, review_id: 'review-2', question: null, field: null, why: null }
  const created = { answer: 'discovery_created', use_case_id: 'uc_123', name: 'Release check', parts: [], trace_id: null }
  const operator = signedIn(ALICE)
  const initial = { [ALICE]: { ...EMPTY_DESK, text: TASK, thread: { ...EMPTY, chat: CHAT_A } } }
  const drafts = '/api/v1/planner/drafts'
  const answer = '/api/v1/planner/answer'
  const type = (h: ReturnType<typeof harness>, text: string) => h.act(ALICE, { type: 'typed', text })

  it('asks in the same chat and only creates the reviewed revision on an explicit press', async () => {
    const replies = [plan, reviewed, reviewed, created]
    const h = harness(initial, () => json(replies.shift()), true)
    h.chat(operator).sendText()
    await settle()
    type(h, 'Open a Jira ticket.')
    h.chat(operator).sendText()
    await settle()
    expect(h.desk(ALICE).panel?.stack).toEqual([{ kind: 'plan', id: plan.plan_id }])
    type(h, 'yes')
    h.chat(operator).planner?.create()
    h.chat(operator).sendText()
    await settle()
    expect(h.seen.map(({ path }) => path)).toEqual([answer, answer, answer])
    expect(h.seen[0]?.body).toEqual({ text: TASK, chat: CHAT_A, discovery: { action: 'message' } })
    expect(h.seen[1]?.body).toEqual({ text: 'Open a Jira ticket.', chat: CHAT_A, discovery: { action: 'message', plan_id: plan.plan_id, revision: 1 } })
    expect(h.seen[2]?.body).toMatchObject({ text: 'yes', discovery: { action: 'message', revision: 2 } })
    const chat = h.chat(operator)
    chat.planner?.create()
    chat.planner?.create()
    await settle()
    expect(h.seen.slice(3)).toMatchObject([{ path: drafts, method: 'POST', body: { chat: CHAT_A, plan_id: plan.plan_id, revision: 2, review_id: reviewed.review_id } }])
    expect(h.seen[3]?.key).toBeTruthy()
    expect(h.chat(operator).planner?.plan).toBeNull()
    expect(h.desk(ALICE).panel).toBeNull()
    expect(h.desk(ALICE).thread.messages.at(-1)).toMatchObject({ kind: 'reply', reply: created })
  })

  it('does not add discovery to an intent, a known draft or an unenrolled chat', async () => {
    const ordinary = harness(initial, () => json(ANSWER))
    ordinary.chat(operator).sendText()
    await settle()
    expect(ordinary.seen[0]?.body).not.toHaveProperty('discovery')
    const h = harness(initial, () => json(ANSWER), true)
    h.chat(operator).send({ intent: 'abilities' }, 'What can you do?', null)
    await settle()
    h.chat(operator).send({ drafted_id: DRAFTED_ID, text: 'When does it run?' }, 'When does it run?', null)
    await settle()
    expect(h.seen).toHaveLength(2)
    for (const sent of h.seen) expect(sent.body).not.toHaveProperty('discovery')
  })

  it('does not mix a fresh request with the release of a previous draft', async () => {
    const draft = { ...DRAFT_STARTED, draft_focus: { drafted_id: DRAFTED_ID, revision: 1 } }
    const previous = answeredIn(EMPTY, TASK, draft)
    const h = harness({ [ALICE]: { ...EMPTY_DESK, thread: previous, text: B_TASK } }, () => json(plan), true)
    h.chat(operator).openPanel({ kind: 'draft', id: DRAFTED_ID }, null)
    h.chat(operator).closePanel()
    h.chat(operator).sendText()
    await settle()
    expect(h.seen[0]?.body).toMatchObject({ text: B_TASK, discovery: { action: 'message' } })
    expect(h.seen[0]?.body).not.toHaveProperty('release_plan')
  })

  it('can refresh after a first message conflicts without a local plan', async () => {
    const responses = [json({}, 409), json(reviewed)]
    const h = harness(initial, () => responses.shift() ?? json({}, 500), true)
    h.chat(operator).sendText()
    await settle()
    expect(h.chat(operator).planner?.review?.kind).toBe('stale')
    expect(h.chat(operator).planner?.plan).toBeNull()
    h.chat(operator).planner?.tell('refresh', 'Refresh my plan.')
    await settle()
    expect(h.seen[1]?.body).toEqual({ text: 'Refresh my plan.', chat: CHAT_A, discovery: { action: 'refresh' } })
    expect(h.chat(operator).text).toBe(TASK)
    expect(h.chat(operator).planner?.canCreate).toBe(false)
  })

  it('preserves unsent words through a helper, a stale review and a refresh', async () => {
    const responses = [
      json(plan), json(reviewed), json({}, 409),
      json({ ...reviewed, revision: 3, review_id: 'review-3' }),
      json({ ...reviewed, revision: 4, review_id: 'review-4' }), json(created),
    ]
    const h = harness(initial, () => responses.shift() ?? json({}, 500), true)
    h.chat(operator).sendText()
    await settle()
    type(h, 'I also need a change.')
    h.chat(operator).planner?.tell('project', 'OPS')
    await settle()
    h.chat(operator).planner?.create()
    expect(h.seen).toHaveLength(2)
    expect(h.seen[1]?.body).toMatchObject({ text: 'OPS', discovery: { action: 'project', revision: 1 } })
    expect(h.chat(operator).text).toBe('I also need a change.')
    h.chat(operator).sendText()
    await settle()
    expect(h.chat(operator).planner?.review?.kind).toBe('stale')
    expect(h.chat(operator).text).toBe('I also need a change.')
    h.chat(operator).planner?.create()
    h.chat(operator).sendText()
    expect(h.seen).toHaveLength(3)
    h.chat(operator).planner?.tell('refresh', 'Refresh my plan.')
    await settle()
    expect(h.seen[3]?.body).toMatchObject({ discovery: { action: 'refresh', revision: 2 } })
    expect(h.chat(operator).text).toBe('I also need a change.')
    h.chat(operator).sendText()
    await settle()
    h.chat(operator).planner?.create()
    await settle()
    expect(h.seen.filter(request => request.path === drafts).map(request => request.body)).toEqual([
      { chat: CHAT_A, plan_id: plan.plan_id, revision: 4, review_id: 'review-4' },
    ])
  })

  it('holds the same operation after a lost draft receipt and ignores a second press', async () => {
    const receipt = later()
    const responses = [() => json(reviewed), lost, () => receipt.promise]
    const h = harness(initial, () => responses.shift()?.() ?? json({}, 500), true)
    h.chat(operator).sendText()
    await settle()
    h.chat(operator).planner?.create()
    await settle()
    expect(h.chat(operator).planner?.review?.kind).toBe('unknown')
    h.chat(operator).closePanel()
    h.chat(operator).openPanel({ kind: 'plan', id: plan.plan_id }, null)
    const retry = h.chat(operator)
    retry.planner?.create()
    retry.planner?.create()
    await settle()
    expect(h.seen).toHaveLength(3)
    expect(h.seen[2]).toEqual(h.seen[1])
    expect(h.seen[2]?.key).toBeTruthy()
    expect(h.chat(operator).planner?.review?.kind).toBe('creating')
    receipt.settle(json(created))
    await settle()
    expect(h.chat(operator).planner?.plan).toBeNull()
    expect(h.desk(ALICE).thread.messages.filter(m => m.kind === 'reply' && m.reply.answer === 'discovery_created')).toHaveLength(1)
  })

  it('offers to resume after reload, then refreshes by chat only when asked', async () => {
    const h = harness({}, () => json(reviewed), true)
    h.act(ALICE, { type: 'recover_plan', reference: { chat: CHAT_A, press: null } })
    expect(h.chat(operator).planner?.review?.kind).toBe('resume')
    h.chat(operator).planner?.create()
    await settle()
    expect(h.seen).toHaveLength(0)
    h.chat(operator).planner?.tell('refresh', 'Refresh my plan.')
    await settle()
    expect(h.seen[0]?.body).toEqual({ chat: CHAT_A, text: 'Refresh my plan.', discovery: { action: 'refresh' } })
    expect(h.chat(operator).planner?.plan?.revision).toBe(2)
    expect(h.chat(operator).planner?.canCreate).toBe(true)
  })

  it('checks a lost receipt after reload with the original operation, never automatically', async () => {
    const h = harness({}, () => json(created), true)
    const press = {
      scope: ALICE, key: 'original-press',
      body: { chat: CHAT_A, plan_id: plan.plan_id, revision: 2, review_id: reviewed.review_id },
    }
    h.act(ALICE, { type: 'recover_plan', reference: { chat: CHAT_A, press } })
    expect(h.chat(operator).planner?.review?.kind).toBe('unknown')
    h.chat(operator).planner?.tell('refresh', 'Refresh my plan.')
    await settle()
    expect(h.seen).toHaveLength(0)
    h.chat(operator).planner?.create()
    await settle()
    expect(h.seen).toEqual([{ path: drafts, method: 'POST', key: press.key, body: press.body }])
    expect(h.chat(operator).planner?.review).toBeNull()
    expect(h.chat(operator).thread.messages.at(-1)).toMatchObject({ kind: 'reply', reply: created })
  })

  it('can recover an endorsed draft when enrollment stops without enabling another plan', async () => {
    const h = harness({}, () => json(created), false, true)
    const press = {
      scope: ALICE, key: 'original-press',
      body: { chat: CHAT_A, plan_id: plan.plan_id, revision: 2, review_id: reviewed.review_id },
    }
    h.act(ALICE, { type: 'recover_plan', reference: { chat: CHAT_A, press } })
    const chat = h.chat(operator)
    expect(chat.planner?.review?.kind).toBe('unknown')
    expect(chat.planner?.canCreate).toBe(false)
    chat.planner?.tell('refresh', 'Refresh my plan.')
    await settle()
    expect(h.seen).toHaveLength(0)
    chat.planner?.create()
    await settle()
    expect(h.seen).toEqual([{ path: drafts, method: 'POST', key: press.key, body: press.body }])
    expect(h.chat(operator).thread.messages.at(-1)).toMatchObject({ kind: 'reply', reply: created })
    expect(h.chat(operator).planner).toBeNull()
  })

  it('never resumes ordinary planning or offers a new endorsement in recovery only mode', async () => {
    const h = harness({}, () => json({}, 409), false, true)
    h.act(ALICE, { type: 'recover_plan', reference: { chat: CHAT_A, press: null } })
    expect(h.chat(operator).planner).toBeNull()
    const press = {
      scope: ALICE, key: 'original-press',
      body: { chat: CHAT_A, plan_id: plan.plan_id, revision: 2, review_id: reviewed.review_id },
    }
    h.act(ALICE, { type: 'review', chat: CHAT_A, review: { kind: 'unknown', press } })
    h.chat(operator).planner?.create()
    await settle()
    const chat = h.chat(operator)
    expect(chat.planner?.review?.kind).toBe('unavailable')
    chat.planner?.tell('refresh', 'Refresh my plan.')
    chat.planner?.create()
    await settle()
    expect(h.seen).toHaveLength(1)
    chat.newChat()
    expect(h.chat(operator).planner).toBeNull()
  })

  it.each(['created', 'stale', 'unknown'])('keeps a late %s draft receipt with the original person after Act as changes', async outcome => {
    const actAs = createActAs(null)
    const session = withActAs(signedIn(ALICE), actAs)
    const receipt = later()
    const h = harness(initial, request => pathOf(request).path === drafts ? receipt.promise : json(reviewed), true)
    h.chat(session).sendText()
    await settle()
    h.chat(session).planner?.create()
    await settle()
    expect(h.chat(session).planner?.review?.kind).toBe('creating')
    actAs.choose('carol')
    expect(h.chat(session).planner).toMatchObject({ plan: null, review: null, canCreate: false })
    receipt.settle(outcome === 'created' ? json(created) : outcome === 'stale' ? json({}, 409) : new TypeError('Connection lost'))
    await settle()
    expect(h.desk(session.cacheScope())).toEqual(EMPTY_DESK)
    expect(h.chat(session).planner).toMatchObject({ plan: null, review: null, canCreate: false })
    actAs.choose(null)
    if (outcome === 'created') expect(h.chat(session).thread.messages.at(-1)).toMatchObject({ kind: 'reply', reply: created })
    else expect(h.chat(session).planner?.review?.kind).toBe(outcome)
  })

  it('rejects a queued endorsement if the account changed before dispatch', async () => {
    const actAs = createActAs(null)
    const session = withActAs(signedIn(ALICE), actAs)
    const h = harness(initial, () => json(reviewed), true)
    h.chat(session).sendText()
    await settle()
    const original = h.chat(session)
    actAs.choose('carol')
    original.planner?.create()
    await settle()
    expect(h.seen.map(entry => entry.path)).toEqual([answer])
    expect(h.chat(session).planner).toMatchObject({ plan: null, review: null, canCreate: false })
    actAs.choose(null)
    expect(h.chat(session).planner?.review?.kind).toBe('stale')
  })

  it('reopens a changed prerequisite without endorsing the previous version again', async () => {
    const h = harness(initial, request => json(pathOf(request).path === drafts ? { ...plan, revision: 3, field: 'project', blocked: true } : reviewed), true)
    h.chat(operator).sendText()
    await settle()
    h.chat(operator).planner?.create()
    await settle()
    expect(h.chat(operator).planner?.plan?.field).toBe('project')
    h.chat(operator).planner?.create()
    await settle()
    expect(h.seen.filter(request => request.path === drafts)).toHaveLength(1)
  })

  it('allows a correction, notice permission or cancellation only as a turn on the current plan', async () => {
    const replies = [{ ...plan, field: 'notice' }, { ...reviewed, allow_notice: true }, { ...plan, revision: 3, field: 'notice' }, ANSWER]
    const h = harness(initial, () => json(replies.shift()), true)
    h.chat(operator).sendText()
    await settle()
    h.chat(operator).planner?.tell('allow_notice', 'Only the Teams approval notice.')
    await settle()
    h.chat(operator).planner?.edit('Schedule', 'schedule')
    h.chat(operator).planner?.create()
    h.chat(operator).planner?.tell('schedule', 'Every Monday at 09:00')
    await settle()
    expect(h.chat(operator).planner?.plan?.allow_notice).toBe(false)
    h.chat(operator).planner?.tell('cancel', 'Discard this plan.')
    await settle()
    expect(h.chat(operator).planner?.plan).toBeNull()
    expect(h.seen.map(request => request.path)).toEqual([answer, answer, answer, answer])
    expect(h.seen[1]?.body).toMatchObject({ discovery: { action: 'allow_notice', revision: 1 } })
    expect(h.seen[2]?.body).toMatchObject({ discovery: { action: 'schedule', revision: 2 } })
    expect(h.seen[3]?.body).toMatchObject({ discovery: { action: 'cancel', revision: 3 } })
  })

  it('keeps words typed while waiting and leaves old reviews behind on a change of target', async () => {
    const reply = later()
    const h = harness(initial, () => reply.promise, true)
    h.chat(operator).sendText()
    type(h, 'Actually, Mondays.')
    reply.settle(json(reviewed))
    await settle()
    expect(h.chat(operator).text).toBe('Actually, Mondays.')
    expect(h.chat(operator).planner?.canCreate).toBe(false)
    type(h, '')
    h.chat(operator).openPanel({ kind: 'workflow', id: 'existing' }, null)
    h.chat(operator).closePanel()
    expect(h.chat(operator).planner?.plan).toBeNull()
    h.chat(operator).planner?.create()
    await settle()
    expect(h.seen).toHaveLength(1)
  })

  it('does not restore a stale review when an outstanding creation resolves in a new chat', async () => {
    const receipt = later()
    const h = harness(initial, request => pathOf(request).path === drafts ? receipt.promise : json(reviewed), true)
    h.chat(operator).sendText()
    await settle()
    h.chat(operator).planner?.create()
    h.chat(operator).newChat()
    type(h, B_TASK)
    receipt.settle(json(reviewed))
    await settle()
    expect(h.chat(operator).text).toBe(B_TASK)
    expect(h.chat(operator).thread.messages).toEqual([])
    expect(h.chat(operator).planner?.plan).toBeNull()
  })
})

describe('C04: a question while a draft is open for changes', () => {
  it.each([
    'Who would approve this?',
    'Will I need an approver for this?',
    'Do I need approval to go live?',
    'Would I need to ask somebody first?',
    'Can we skip approval?',
    'Is there a way to see who approved this?',
    'What would happen if we moved it to Friday?',
    'If this ran on Friday, who would be notified?',
    'Can I preview this without running it?',
    'Can you show me a preview?',
    'Could you walk me through the steps?',
    'Does that create a ticket now?',
    'What day is it set for?',
    'Can I change this later?',
    'Will I get a Teams message when this runs?',
    'Will this post to Teams or just make a ticket?',
    'What have we decided so far?',
    'Explain this to a new teammate.',
    'Could you give me a quick recap?',
    'I am just curious, does it send a message?',
  ])('P01: keeps “%s” read-only, even with Ask for a change open', async (text) => {
    const h = harness({ [ALICE]: changingDesk(text) }, () => json(ANSWER))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isDraftWrite)).toEqual([])
    expect(h.seen.filter(isPlanner).map((seen) => seen.body)).toEqual([expect.objectContaining({ text, drafted_id: DRAFTED_ID })])
    expect(h.desk(ALICE).changing).toEqual(CHANGING)
  })

  it.each([
    'Make it 10 am instead.',
    'Move it to 10 am.',
    'Change the name to QA report.',
    'Could you move it to Friday?',
    'Use MOCK for the ticket.',
    'Change the schedule to Mondays.',
    'Only run it manually.',
    'Set the project to MOCK.',
  ])('P01: applies an explicit edit “%s” to the selected revision only', async (words) => {
    const h = harness({ [ALICE]: changingDesk(words) }, () => json(REVISION_3, 202))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isChange).map((seen) => seen.body)).toEqual([{ words, revision: CHANGING.revision }])
    expect(h.seen.filter(isPlanner)).toEqual([])
  })

  it('P01: preserves an edit after a pending approval blocks it without offering to resend', async () => {
    const detail = 'The approval request changed. Check the latest approval before editing. I haven’t changed the draft.'
    const h = harness({ [ALICE]: changingDesk(CHANGE) }, () => json({ detail }, 409))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isChange).map((seen) => seen.body)).toEqual([{ words: CHANGE, revision: CHANGING.revision }])
    expect(h.desk(ALICE)).toMatchObject({ text: CHANGE, problem: detail })
    expect(shown(h.desk(ALICE))).toEqual([`me:${TASK}`, `reply:${TASK}`])
  })

  it('P01: asks for the intended change instead of creating a revision from an unclear fragment', async () => {
    const text = 'The other thing'
    const h = harness({ [ALICE]: changingDesk(text) }, () => json(REVISION_3, 202))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen).toEqual([])
    expect(h.desk(ALICE)).toMatchObject({ text, changing: CHANGING })
    expect(h.desk(ALICE).problem).toMatch(/what should I change/i)
  })

  it('C04: "Who would approve this?" and "Does that create a ticket now?" read the draft and make no new revision', async () => {
    const h = harness({ [ALICE]: changingDesk('') }, (request) => (isChange(pathOf(request)) ? json(REVISION_3, 202) : json(ANSWER)))
    for (const question of ['Who would approve this?', 'Does that create a ticket now?']) {
      h.act(ALICE, { type: 'typed', text: question })
      h.chat(signedIn(ALICE)).sendText()
      await settle()
      expect(h.seen.some((seen) => JSON.stringify(seen.body).includes(question)), `"${question}" was never asked`).toBe(true)
    }
    expect(h.seen.filter(isDraftWrite)).toEqual([])
    expect(h.desk(ALICE).thread.messages.filter((m) => m.kind === 'drafted')).toEqual([])
  })

  it('C04: a question names the draft it is about, and the draft stays open for a change', async () => {
    const h = harness({ [ALICE]: changingDesk('') }, (request) => (isChange(pathOf(request)) ? json(REVISION_3, 202) : json(ANSWER)))
    h.act(ALICE, { type: 'typed', text: 'Who would approve this?' })
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isPlanner).map((seen) => seen.body)).toEqual([expect.objectContaining({ text: 'Who would approve this?', drafted_id: DRAFTED_ID })])
    expect(h.desk(ALICE).changing).toEqual(CHANGING)
  })

  it('C04: a change typed in the same box still goes to the draft as a change', async () => {
    const h = harness({ [ALICE]: changingDesk('') }, (request) => (isChange(pathOf(request)) ? json(REVISION_3, 202) : json(ANSWER)))
    h.act(ALICE, { type: 'typed', text: CHANGE })
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isChange).map((seen) => seen.body)).toEqual([expect.objectContaining({ words: CHANGE })])
    expect(h.seen.filter(isPlanner)).toEqual([])
  })
})

describe('C05: "Who would approve this?" then "Make it 10 am instead." with the draft open for a change', () => {
  it('C05: the question only reads, then the change goes to the draft in the words typed, against the revision shown, with a key', async () => {
    const h = harness({ [ALICE]: changingDesk('') }, (request) => (isChange(pathOf(request)) ? json(REVISION_3, 202) : json(ANSWER)))
    for (const typed of ['Who would approve this?', CHANGE]) {
      h.act(ALICE, { type: 'typed', text: typed })
      h.chat(signedIn(ALICE)).sendText()
      await settle()
    }
    expect(h.seen.filter(isPlanner).map((seen) => seen.body)).toEqual([expect.objectContaining({ text: 'Who would approve this?', drafted_id: DRAFTED_ID })])
    const changes = h.seen.filter(isChange)
    expect(changes.map((seen) => seen.body)).toEqual([{ words: CHANGE, revision: 2 }])
    expect(changes.map((seen) => seen.key)).toEqual([expect.any(String)])
    expect(shown(h.desk(ALICE)).filter((line) => line.startsWith('drafted:'))).toEqual(['drafted:3'])
    expect(h.desk(ALICE).changing).toBeNull()
  })
})

describe('C06: two similar drafts and "The second one."', () => {
  const WHICH: PlannerReply = { ...CLARIFY, text: 'Which workflow do you mean? Tap one, then say what to change.', choices: ['Weekly KAN bug list', 'Weekly OPS bug list'], offered: ['uc_kan', 'uc_ops'] }
  const listed = (): Desk => ({ ...EMPTY_DESK, thread: answeredIn(EMPTY, 'Change the other one.', WHICH) })

  it('C06: "The second one." goes with the ids of the drafts listed before, in the order they were shown', async () => {
    const h = harness({ [ALICE]: listed() }, () => json(ANSWER))
    h.act(ALICE, { type: 'typed', text: 'The second one.' })
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    const [body] = h.seen.filter(isPlanner).map((seen) => seen.body as { text: string; previous: Record<string, unknown> })
    expect(body?.text).toBe('The second one.')
    expect(body?.previous).toMatchObject({ kind: 'reply_clarify', offered: ['uc_kan', 'uc_ops'] })
  })

  it('C06: a tapped choice goes with the same ids', async () => {
    const h = harness({ [ALICE]: listed() }, () => json(ANSWER))
    h.chat(signedIn(ALICE)).sendWords('Weekly OPS bug list')
    await settle()
    const [body] = h.seen.filter(isPlanner).map((seen) => seen.body as { previous: Record<string, unknown> })
    expect(body?.previous).toMatchObject({ offered: ['uc_kan', 'uc_ops'] })
  })

  it('C06: a reply that listed nothing to pick sends no ids', async () => {
    const h = harness({ [ALICE]: { ...EMPTY_DESK, thread: answeredIn(EMPTY, TASK, CLARIFY) } }, () => json(ANSWER))
    h.act(ALICE, { type: 'typed', text: 'The second one.' })
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    const [body] = h.seen.filter(isPlanner).map((seen) => seen.body as { previous: Record<string, unknown> })
    expect(body?.previous).not.toHaveProperty('offered')
  })
})

describe('C10: Try again after an offline reply', () => {
  /** The task, the Planner's follow-up question, their answer, and an HTTP 200 offline reply to that answer. */
  const timedOut = answeredIn(answeredIn(EMPTY, TASK, CLARIFY), TITLE, TOO_SLOW)

  it('C10: Try again sends the same words in the same chat', async () => {
    const h = harness({ [ALICE]: { ...EMPTY_DESK, thread: timedOut } }, () => json(ANSWER))
    h.chat(signedIn(ALICE)).sendWords(TITLE)
    await settle()
    expect(h.seen.filter(isPlanner).map((seen) => seen.body)).toEqual([expect.objectContaining({ text: TITLE, chat: CHAT_A })])
  })

  it('C10: the retried answer still carries the task and the question it answers', () => {
    expect(askOf(TITLE, timedOut)).toMatchObject({ text: TITLE, previous: { request: TASK, answer: CLARIFY.text } })
  })

  it('C10: the request Try again sends keeps the task and the earlier answer', async () => {
    const h = harness({ [ALICE]: { ...EMPTY_DESK, thread: timedOut } }, () => json(ANSWER))
    h.chat(signedIn(ALICE)).sendWords(TITLE)
    await settle()
    const bodies = h.seen.filter(isPlanner).map((seen) => seen.body)
    expect(bodies).toHaveLength(1)
    expect(bodies[0]).toMatchObject({ text: TITLE, previous: { request: TASK, answer: CLARIFY.text } })
  })
})

describe('C11: the reply to a send is lost', () => {
  it('C11: a lost reply says the outcome is unknown and offers to check again', async () => {
    const h = harness({ [ALICE]: { ...EMPTY_DESK, text: TASK } }, lost)
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    const { problem } = h.desk(ALICE)
    expect(problem).not.toBe(SEND_FAILED)
    expect(problem ?? '').not.toMatch(/didn.t send/i)
    expect(problem ?? '').toMatch(/check/i)
  })

  it('C11: sending again twice after lost replies names one operation, so the platform keeps one record', async () => {
    const h = harness({ [ALICE]: { ...EMPTY_DESK, text: TASK } }, lost)
    for (let press = 0; press < 3; press += 1) {
      h.chat(signedIn(ALICE)).sendText()
      await settle()
    }
    const keys = h.seen.filter(isPlanner).map((seen) => seen.key)
    expect(keys.length).toBeGreaterThan(0)
    expect(keys[0]).toBeTruthy()
    for (const key of keys) expect(key).toBe(keys[0])
  })

  it('P09: the same lost question reuses its key only while it addresses the same draft', async () => {
    const h = harness({ [ALICE]: changingDesk('What will it do?') }, lost)
    for (const id of [DRAFTED_ID, DRAFTED_ID, 'dw_other']) {
      h.chat(signedIn(ALICE)).openPanel({ kind: 'draft', id }, null)
      h.chat(signedIn(ALICE)).sendText()
      await settle()
    }
    const reads = h.seen.filter(isPlanner)
    expect(reads.map(seen => seen.body)).toMatchObject([DRAFTED_ID, DRAFTED_ID, 'dw_other'].map(drafted_id => ({ drafted_id })))
    expect(reads[0]?.key).toBeTruthy()
    expect(reads[1]?.key).toBe(reads[0]?.key)
    expect(reads[2]?.key).not.toBe(reads[0]?.key)
    expect(h.seen.filter(isDraftWrite)).toEqual([])
  })
})

describe('C12: chat A finishes after New chat', () => {
  it('C12: the provider tags a late Planner answer and a late failure with chat A, so chat B keeps its request, box and line', async () => {
    for (const outcome of ['answers', 'fails'] as const) {
      const held: Held[] = []
      const h = harness({ [ALICE]: { ...EMPTY_DESK, text: TASK } }, () => {
        const one = later()
        held.push(one)
        return one.promise
      })
      h.chat(signedIn(ALICE)).sendText()
      await settle()
      await moveOnToChatB(h)
      held[0]?.settle(outcome === 'answers' ? json(ANSWER) : new TypeError('fetch failed'))
      await settle()
      expect(held, outcome).toHaveLength(2)
      expect(shown(h.desk(ALICE)), outcome).toEqual([`me:${B_TASK}`, 'thinking'])
      expect(h.desk(ALICE), outcome).toMatchObject({ text: B_MORE, problem: null, changing: null })
    }
  })

  it('C12: a change saved late for chat A never lands in chat B', async () => {
    const change = later()
    const h = harness({ [ALICE]: changingDesk(CHANGE) }, (request) => (isChange(pathOf(request)) ? change.promise : later().promise))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    await moveOnToChatB(h)
    change.settle(json(REVISION_3, 202))
    await settle()
    expect(shown(h.desk(ALICE))).toEqual([`me:${B_TASK}`, 'thinking'])
    expect(h.desk(ALICE)).toMatchObject({ text: B_MORE, problem: null, changing: null })
  })

  it('C12: a change refused late for chat A leaves chat B with no problem line', async () => {
    for (const refusal of [{ detail: STILL_DRAFTING }, NEWER_REVISION]) {
      const change = later()
      const h = harness({ [ALICE]: changingDesk(CHANGE) }, (request) => {
        const { method, path } = pathOf(request)
        if (isChange({ method, path })) return change.promise
        return method === 'GET' && path === `/api/v1/drafted-workflows/${DRAFTED_ID}` ? json(REVISION_3) : later().promise
      })
      h.chat(signedIn(ALICE)).sendText()
      await settle()
      await moveOnToChatB(h)
      change.settle(json(refusal, 409))
      await settle()
      expect(shown(h.desk(ALICE)), refusal.detail).toEqual([`me:${B_TASK}`, 'thinking'])
      expect(h.desk(ALICE), refusal.detail).toMatchObject({ text: B_MORE, problem: null, changing: null })
    }
  })

  // The approval step row on a draft card keeps the arriveRevision it was drawn with and calls it through whenAnswered, which
  // runs even after New chat took the card away.
  it('C12: a new revision card for chat A never lands in chat B', async () => {
    const h = harness({ [ALICE]: changingDesk('') }, () => later().promise)
    const showRevision = h.chat(signedIn(ALICE)).arriveRevision
    await moveOnToChatB(h)
    showRevision(DRAFTED_ID, 3)
    expect(shown(h.desk(ALICE))).toEqual([`me:${B_TASK}`, 'thinking'])
  })
})

describe('C13: the draft changed on the server before the edit', () => {
  const conflict = (request: Request) => {
    const { method, path } = pathOf(request)
    if (isChange({ method, path })) return json(NEWER_REVISION, 409)
    if (method === 'GET' && path === `/api/v1/drafted-workflows/${DRAFTED_ID}`) return json(REVISION_3)
    return json({})
  }

  it('C13: a conflict shows a problem, keeps the proposed change in the box and claims no new revision', async () => {
    const h = harness({ [ALICE]: changingDesk(CHANGE) }, conflict)
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    const desk = h.desk(ALICE)
    expect(h.seen.filter(isChange).map((seen) => seen.body)).toEqual([{ words: CHANGE, revision: 2 }])
    expect(desk.problem).toBeTruthy()
    expect(desk.problem).toMatch(/nothing was changed/i)
    expect(desk.problem).not.toMatch(/saved|below/i)
    expect(desk.text).toBe(CHANGE)
    expect(desk.changing?.draftedId).toBe(DRAFTED_ID)
    // Only the newest revision someone else made joins the chat: the change itself is never shown as sent.
    expect(shown(desk)).toEqual([`me:${TASK}`, `reply:${TASK}`, 'drafted:3'])
    expect(desk.note).toBeNull()
  })

  it('C13: after a conflict the chat shows the current revision before the change is applied again', async () => {
    const h = harness({ [ALICE]: changingDesk(CHANGE) }, conflict)
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.desk(ALICE).thread.messages).toContainEqual(expect.objectContaining({ kind: 'drafted', draftedId: DRAFTED_ID, revision: 3 }))
    expect(h.desk(ALICE).text).toBe(CHANGE)
    expect(h.desk(ALICE).problem).toBe(changedSince(3))
    expect(h.desk(ALICE).changing).toEqual({ ...CHANGING, revision: 3 })
  })

  it('C13: Send again after a conflict never repeats the stale revision', async () => {
    const h = harness({ [ALICE]: changingDesk(CHANGE) }, conflict)
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    const revisions = h.seen.filter(isChange).map((seen) => (seen.body as { revision?: number }).revision)
    expect(revisions[0]).toBe(2)
    expect(revisions.slice(1)).not.toContain(2)
    expect(shown(h.desk(ALICE)).filter((one) => one === 'drafted:3'), 'the same card is shown once').toHaveLength(1)
  })

  it('C13: a conflict whose newest revision doesn’t load keeps the target, says so and claims nothing', async () => {
    const h = harness({ [ALICE]: changingDesk(CHANGE) }, (request) => (isChange(pathOf(request)) ? json(NEWER_REVISION, 409) : lost()))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.desk(ALICE)).toMatchObject({ text: CHANGE, problem: NEWEST_NOT_SHOWN, changing: CHANGING })
    expect(shown(h.desk(ALICE))).toEqual([`me:${TASK}`, `reply:${TASK}`])
  })
})

describe('A change sent again after its answer was lost', () => {
  it('names the same Idempotency-Key, so the platform answers the revision it made and never makes a second', async () => {
    const h = harness({ [ALICE]: changingDesk(CHANGE) }, (request) => (isChange(pathOf(request)) ? lost() : json({})))
    const chat = h.chat(signedIn(ALICE))
    chat.sendText()
    await settle()
    chat.sendText()
    await settle()
    const sent = h.seen.filter(isChange)
    expect(sent.map((seen) => seen.body)).toEqual([
      { words: CHANGE, revision: 2 },
      { words: CHANGE, revision: 2 },
    ])
    expect(sent[0]?.key).toBeTruthy()
    expect(sent[1]?.key).toBe(sent[0]?.key)
    expect(h.desk(ALICE)).toMatchObject({ text: CHANGE, changing: CHANGING })
  })
})

describe('C15: switching identity mid-conversation', () => {
  it('C15: a late answer to a request made before Act as lands only in the desk of the person who asked', async () => {
    const answer = later()
    const actAs = createActAs(null)
    const session = withActAs(signedIn(ALICE), actAs)
    const h = harness({ [ALICE]: { ...EMPTY_DESK, text: TASK } }, () => answer.promise)
    h.chat(session).sendText()
    await settle()
    actAs.choose('carol')
    const carol = session.cacheScope()
    expect(carol).not.toBe(ALICE)
    answer.settle(json(CLARIFY))
    await settle()
    expect(shown(h.desk(carol))).toEqual([])
    expect(shown(h.desk(ALICE))).toEqual([`me:${TASK}`, `reply:${TASK}`])
    expect(h.chat(session)).toMatchObject({ thread: EMPTY, text: '', problem: null, changing: null })
  })

  it('C15: a change saved or refused after the switch lands only with the person who asked, and the edit target stays with them', async () => {
    for (const outcome of ['saved', 'refused'] as const) {
      const change = later()
      const actAs = createActAs(null)
      const session = withActAs(signedIn(ALICE), actAs)
      const h = harness({ [ALICE]: changingDesk(CHANGE) }, () => change.promise)
      h.chat(session).sendText()
      await settle()
      actAs.choose('carol')
      const carol = session.cacheScope()
      expect(h.chat(session).changing, outcome).toBeNull()
      change.settle(outcome === 'saved' ? json(REVISION_3, 202) : json({ detail: NEWER_BELOW }, 409))
      await settle()
      expect(h.desk(carol), outcome).toEqual(EMPTY_DESK)
      expect(h.chat(session), outcome).toMatchObject({ thread: EMPTY, text: '', problem: null, changing: null })
      expect(world.dispatched.filter(isDispatched).map((one) => one.user), outcome).not.toContain(carol)
      if (outcome === 'saved') expect(shown(h.desk(ALICE)).at(-1)).toBe('drafted:3')
      else expect(h.desk(ALICE).problem).toBe(NEWER_BELOW)
    }
  })

  it('C15: the first request as another person carries none of the last person’s answers', async () => {
    const h = harness({ [ALICE]: { ...EMPTY_DESK, thread: answeredIn(EMPTY, TASK, CLARIFY) }, bob: { ...EMPTY_DESK, text: TITLE } }, () => json(ANSWER))
    h.chat(signedIn('bob')).sendText()
    await settle()
    const [body] = h.seen.filter(isPlanner).map((seen) => seen.body)
    expect(body).toMatchObject({ text: TITLE })
    expect(body).not.toHaveProperty('previous')
  })
})

describe('C16: a task read fails', () => {
  const OPERATOR: Me = { id: ALICE, display: 'Alice', roles: ['operator'], on_list: true }
  const JIRA = 'Raise a Jira ticket in KAN after an Approver says yes, when I press Run now'
  const PAGE: Page = { ask: () => undefined, edit: () => undefined, box: () => undefined }
  const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
  const buttons = (html: string) => [...html.matchAll(/<(?:button|a)\b[^>]*>([\s\S]*?)<\/(?:button|a)>/g)].map((m) => text(m[1] ?? ''))

  function drawThread(thread: ThreadState): string {
    const queryClient = new QueryClient()
    queryClient.setQueryData(['me', ALICE], OPERATOR)
    return renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <ApiProvider session={signedIn(ALICE)} platformFetch={() => Promise.resolve(json({}))} origin={ORIGIN}>
          <MemoryRouter>
            <ChatProvider>
              <Thread thread={thread} now={new Date('2026-12-21T10:00:00+08:00')} page={PAGE} />
            </ChatProvider>
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
  }

  const draw = (reply: OfflineReply): string => drawThread(answeredIn(EMPTY, JIRA, reply))
  /** The answers in the thread, oldest first, each as its own markup. */
  const answers = (html: string): string[] => [...html.matchAll(/<li\b[^>]*data-answer[^>]*>([\s\S]*?)<\/li>/g)].map((m) => m[1] ?? '')
  const mainButtons = (html: string): string[] => [...html.matchAll(/<button\b[^>]*class="[^"]*_primary_[^"]*"[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))

  it('C16: a slow or failed read of a Jira task keeps the words for Try again, Change it first and the drafter', () => {
    for (const reply of [TOO_SLOW, TROUBLE]) expect(buttons(draw(reply)), reply.why).toEqual(expect.arrayContaining([TRY_AGAIN, EDIT_FIRST, ANY_BLOCK]))
  })

  it('C16: a slow or failed read of a Jira task suggests no unrelated Software watchlist starter', () => {
    for (const reply of [TOO_SLOW, TROUBLE]) {
      const html = draw(reply)
      expect(text(html), reply.why).not.toMatch(/Software watchlist/)
      expect(html, reply.why).not.toContain('href="/software"')
    }
  })

  it('P09: retry after an active card times out names the plan and never drafts the fragment', async () => {
    const setup = {
      ...reportCard, name: 'Monday triage', chat_editable: true, draft_words: null, similar: null,
      request: 'Summarise open bugs in MOCK. Every Monday at 9 am Singapore time.',
    } as PlannerReply
    const first = answeredIn(EMPTY, 'Summarise open bugs in MOCK', setup)
    const h = harness({ [ALICE]: { ...EMPTY_DESK, thread: first, text: 'Can you send it to Teams?' } }, () => json(TOO_SLOW))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    const last = h.desk(ALICE).thread.messages.at(-1)
    if (last?.kind !== 'reply') throw new Error('missing timeout')
    expect(last.retryRead).toMatchObject({ name: 'Monday triage' })
    const html = drawThread(h.desk(ALICE).thread)
    expect(text(html)).toContain('I kept “Monday triage”')
    expect(text(html)).toContain(TRY_AGAIN)
    expect(html).not.toContain(ANY_BLOCK)
    h.chat(signedIn(ALICE)).sendWords(last.typed, last.retryRead)
    await settle()
    expect(h.seen.filter(isPlanner)).toHaveLength(2)
    h.act(ALICE, { type: 'arrived', chat: CHAT_A, reply: { ...setup, name: 'Another report' } as PlannerReply })
    h.chat(signedIn(ALICE)).sendWords(last.typed, last.retryRead)
    await settle()
    expect(h.seen.filter(isPlanner)).toHaveLength(2)
    expect(h.seen.filter(isDraftWrite)).toHaveLength(0)
  })

  it('P09: retrying a timed-out draft question keeps the original target and leaves unfinished typing alone', async () => {
    const question = 'Will I need an approver for this?'
    const h = harness({ [ALICE]: changingDesk(question) }, () => json(TOO_SLOW))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    const last = h.desk(ALICE).thread.messages.at(-1)
    if (last?.kind !== 'reply') throw new Error('the failed read should be in chat')
    h.act(ALICE, { type: 'typed', text: CHANGE })
    h.chat(signedIn(ALICE)).sendWords(last.typed, last.retryRead)
    await settle()
    expect(h.seen.filter(isPlanner).map(s => s.body)).toEqual([
      expect.objectContaining({ text: question, chat: CHAT_A, drafted_id: DRAFTED_ID }),
      expect.objectContaining({ text: question, chat: CHAT_A, drafted_id: DRAFTED_ID }),
    ])
    expect(h.desk(ALICE).text).toBe(CHANGE)
    expect(h.seen.filter(isDraftWrite)).toEqual([])
    const html = drawThread(h.desk(ALICE).thread)
    expect(html).toContain(TRY_AGAIN)
    expect(html).toContain('Try again checks the same draft')
    expect(html).not.toContain(ANY_BLOCK)
  })

  it('P09: an old retry cannot read a different draft or a new chat', async () => {
    const h = harness({ [ALICE]: changingDesk('What will it do?') }, () => json(TOO_SLOW))
    h.chat(signedIn(ALICE)).openPanel({ kind: 'draft', id: DRAFTED_ID }, null)
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    const last = h.desk(ALICE).thread.messages.at(-1)
    if (last?.kind !== 'reply') throw new Error('the failed read should be in chat')
    h.chat(signedIn(ALICE)).openPanel({ kind: 'draft', id: 'dw_other' }, null)
    h.chat(signedIn(ALICE)).sendWords(last.typed, last.retryRead)
    await settle()
    expect(h.desk(ALICE).problem).toMatch(/original draft/i)
    h.chat(signedIn(ALICE)).newChat()
    h.chat(signedIn(ALICE)).openPanel({ kind: 'draft', id: DRAFTED_ID }, null)
    h.chat(signedIn(ALICE)).sendWords(last.typed, last.retryRead)
    await settle()
    expect(h.seen.filter(isPlanner)).toHaveLength(1)
    expect(h.seen.filter(isDraftWrite)).toEqual([])
    expect(h.desk(ALICE).problem).toBeNull()
  })

  it('C16: a slow or failed read says nothing was saved, started or sent, and that Try again sends the same words', () => {
    for (const reply of [TOO_SLOW, TROUBLE]) {
      const said = text(draw(reply))
      expect(said, reply.why).toContain('Nothing was saved, started or sent.')
      expect(said, reply.why).toContain('Try again sends the same words.')
    }
  })

  it('C16: a second failed read in a row of the same words says it failed again and leads with Change it first, still offering Try again', () => {
    for (const [first, second, said] of [
      [TOO_SLOW, TOO_SLOW, 'The Planner took too long again.'],
      [TROUBLE, TOO_SLOW, 'The Planner took too long again.'],
      [TOO_SLOW, TROUBLE, 'The Planner couldn’t read your task again.'],
    ] as const) {
      const [before, again] = answers(drawThread(answeredIn(answeredIn(EMPTY, JIRA, first), JIRA, second)))
      expect(text(before ?? ''), 'the first answer keeps its own words').not.toContain('again.')
      expect(buttons(before ?? '').slice(0, 2)).toEqual([TRY_AGAIN, EDIT_FIRST])
      expect(text(again ?? '')).toContain(said)
      expect(text(again ?? '')).toContain('Nothing was saved, started or sent. You can change your words first, or try them again.')
      expect(buttons(again ?? '')).toEqual(expect.arrayContaining([EDIT_FIRST, TRY_AGAIN, ANY_BLOCK]))
      expect(mainButtons(again ?? ''), 'one main button, Change it first').toEqual([EDIT_FIRST])
      expect(again, 'no starter after a second failure either').not.toContain('href="/software"')
    }
  })

  it('C16: a failed read of other words, or one after another answer, is a first failure', () => {
    const otherWords = answers(drawThread(answeredIn(answeredIn(EMPTY, JIRA, TOO_SLOW), 'Summarise open bugs in KAN', TOO_SLOW)))
    const afterAnAnswer = answers(drawThread(answeredIn(answeredIn(answeredIn(EMPTY, JIRA, TOO_SLOW), TITLE, CLARIFY), JIRA, TOO_SLOW)))
    for (const answer of [otherWords[1], afterAnAnswer[2]]) {
      expect(text(answer ?? '')).toContain(TOO_SLOW.message)
      expect(mainButtons(answer ?? '')).toEqual([TRY_AGAIN])
    }
  })
})


describe('the Planner needs a booking system for a draft', () => {
  const words = 'Book a room for six every Friday at 9 am'
  const draft_focus = { drafted_id: DRAFTED_ID, revision: 1 }
  const started = { ...DRAFT_STARTED, draft_focus }
  const waiting = { ...READY, ...draft_focus, card_revision: 1, state: 'not_drafted', missing: 'booking_system', words } as DraftedWorkflowView
  const session = signedIn(ALICE)
  const key = draftedKey(session.cacheScope(), DRAFTED_ID)
  const reply: PlannerReply = { answer: 'question', text: 'Which system should I use?', looked_at: [], about_software: [], parts: [], trace_id: null, draft_focus }
  const open = (text: string, answer = () => Promise.resolve(json(reply))) => {
    const h = harness({ [ALICE]: { ...EMPTY_DESK, thread: answeredIn(EMPTY, words, started), text } }, request => isChange(pathOf(request)) ? json(REVISION_3) : answer())
    h.queryClient.setQueryData(key, waiting)
    return h
  }

  it.each(['Outlook', 'Use Outlook instead', 'Move it to 10 am', 'Who approves this?', 'What about my watchlist?', 'Never mind'])('lets the Planner interpret “%s” against the exact question', async text => {
    const h = open(text)
    h.chat(session).sendText()
    await settle()
    expect(h.seen.filter(isDraftWrite)).toEqual([])
    expect(h.seen.filter(isPlanner).map(s => s.body)).toMatchObject([{ text, chat: CHAT_A, answering: draft_focus }])
    expect(h.seen[0]?.body).not.toHaveProperty('drafted_id')
  })

  it('keeps the question through a side answer and a lost reply, then closes it when the Planner releases focus', async () => {
    let turn = 0
    const h = open('Who approves it?', async () => {
      turn++
      if (turn === 2) return lost()
      return json(turn === 1 ? reply : ANSWER)
    })
    h.chat(session).sendText()
    await settle()
    h.act(ALICE, { type: 'typed', text: 'Never mind' })
    h.chat(session).sendText()
    await settle()
    h.chat(session).sendText()
    await settle()
    expect(h.seen[1]?.body).toMatchObject({ text: 'Never mind', answering: draft_focus })
    expect(h.seen[2]?.key).toBe(h.seen[1]?.key)
    expect(h.seen[2]?.body).toEqual(h.seen[1]?.body)
    h.act(ALICE, { type: 'typed', text: 'Outlook' })
    h.chat(session).sendText()
    await settle()
    expect(h.seen[3]?.body).not.toHaveProperty('answering')
  })

  it('restores the original words after a follow-up and releases the question on the next send', async () => {
    const h = open('Outlook')
    h.chat(session).sendText()
    await settle()
    h.chat(session).restoreRequest(DRAFTED_ID)
    expect(h.desk(ALICE).text).toBe(words)
    h.chat(session).sendText()
    await settle()
    expect(h.seen[1]?.body).toEqual({ text: words, chat: CHAT_A, release_plan: true })
  })

  it('retries a slow answer only against the original question, leaving other typing in the box', async () => {
    const h = open('Outlook', () => Promise.resolve(json(TOO_SLOW)))
    h.chat(session).sendText()
    await settle()
    const last = h.desk(ALICE).thread.messages.at(-1)
    if (last?.kind !== 'reply') throw new Error('Expected a failed read in chat')
    h.act(ALICE, { type: 'typed', text: 'Other words' })
    h.chat(session).sendWords(last.typed, last.retryRead)
    await settle()
    expect(h.seen[1]?.body).toEqual({ text: 'Outlook', chat: CHAT_A, answering: draft_focus })
    expect(h.desk(ALICE).text).toBe('Other words')
    h.queryClient.setQueryData(key, { ...waiting, revision: 2 })
    h.chat(session).sendWords(last.typed, last.retryRead)
    await settle()
    expect(h.seen).toHaveLength(2)
    expect(h.desk(ALICE).problem).toContain('question is no longer open')
  })

  it('does not revive the question after selecting a different draft for a change', async () => {
    const h = open('Outlook')
    h.chat(session).startChange({ ...CHANGING, draftedId: 'dw_other' })
    h.chat(session).cancelChange()
    h.chat(session).sendText()
    await settle()
    expect(h.seen[0]?.body).toEqual({ text: 'Outlook', chat: CHAT_A, release_plan: true })
  })

  it.each(['close', 'switch'])('releases the question after a panel %s', async how => {
    const h = open('Outlook')
    if (how === 'close') h.chat(session).openPanel({ kind: 'draft', id: DRAFTED_ID }, null)
    else h.chat(session).openPanel({ kind: 'draft', id: 'dw_other' }, null)
    h.chat(session).closePanel()
    h.chat(session).sendText()
    await settle()
    expect(h.seen[0]?.body).toEqual({ text: 'Outlook', chat: CHAT_A, release_plan: true })
  })

  it.each([READY, { ...waiting, revision: 2 }, { ...waiting, missing: null }, { ...waiting, state: 'draft' }])('never answers a different revision, a normal failure or a finished draft', async view => {
    const h = open('Outlook')
    h.queryClient.setQueryData(key, view)
    h.chat(session).sendText()
    await settle()
    expect(h.seen[0]?.body).toMatchObject({ text: 'Outlook' })
    expect(h.seen[0]?.body).not.toHaveProperty('answering')
  })
})

describe('questions and a time change after a draft appears in chat', () => {
  const draft_focus = { drafted_id: DRAFTED_ID, revision: READY.revision }
  const saved = { ...DRAFT_STARTED, draft_focus }
  const reply: PlannerReply = { answer: 'question', text: 'An Approver.', looked_at: ['workflows'], about_software: [], parts: [], trace_id: null, draft_focus }
  const afterDraft = (text: string) => ({ ...EMPTY_DESK, thread: answeredIn(EMPTY, TASK, saved), text })
  const afterQuestion = (text: string) => ({ ...EMPTY_DESK, thread: answeredIn(afterDraft('').thread, 'Who approves this?', reply), text })

  it('restores the failed request locally and sends a correction as a new request, never a change to that draft', async () => {
    const h = harness({ [ALICE]: afterDraft('') }, () => json(ANSWER))
    const session = signedIn(ALICE)
    const failed = { ...READY, state: 'not_drafted', revision: 1, card_revision: 1, words: 'Book a room every Friday' }
    h.queryClient.setQueryData(draftedKey(session.cacheScope(), DRAFTED_ID), failed)
    h.chat(session).restoreRequest(DRAFTED_ID)
    expect(h.desk(ALICE).text).toBe(failed.words)
    expect(h.seen).toEqual([])
    h.act(ALICE, { type: 'typed', text: 'Make it Monday at 11am' })
    h.chat(session).sendText()
    await settle()
    expect(h.seen.filter(isPlanner)).toHaveLength(1)
    expect(h.seen[0]?.body).not.toHaveProperty('drafted_id')
    expect(h.seen.filter(isDraftWrite)).toEqual([])
  })

  it('never restores over new words, a changed draft, or a new chat', () => {
    const h = harness({ [ALICE]: afterDraft('New work') }, () => json(ANSWER))
    const session = signedIn(ALICE)
    const key = draftedKey(session.cacheScope(), DRAFTED_ID)
    const failed = { ...READY, state: 'not_drafted', revision: 1, card_revision: 1, words: 'Book a room every Friday' }
    h.queryClient.setQueryData(key, failed)
    const restore = h.chat(session).restoreRequest
    restore(DRAFTED_ID)
    expect(h.desk(ALICE).text).toBe('New work')
    h.act(ALICE, { type: 'typed', text: '' })
    h.queryClient.setQueryData(key, READY)
    restore(DRAFTED_ID)
    expect(h.desk(ALICE).text).toBe('')
    h.queryClient.setQueryData(key, failed)
    h.act(ALICE, { type: 'new_chat', chat: 'next' })
    restore(DRAFTED_ID)
    expect(h.desk(ALICE).text).toBe('')
    expect(h.seen).toEqual([])
  })

  it('P05: answers every follow-up from the visible draft, then releases it on Close', async () => {
    const questions = ['What have we decided so far?', 'Can you recap this draft?', 'Is it live yet?', 'What are we still missing?']
    const h = harness({ [ALICE]: EMPTY_DESK }, () => json(reply))
    h.chat(signedIn(ALICE)).openPanel({ kind: 'draft', id: DRAFTED_ID }, null)
    for (const text of questions) {
      h.act(ALICE, { type: 'typed', text })
      h.chat(signedIn(ALICE)).sendText()
      await settle()
    }
    expect(h.seen.filter(isDraftWrite)).toEqual([])
    expect(h.seen.filter(isPlanner).map(s => s.body)).toMatchObject(questions.map(text => ({ text, drafted_id: DRAFTED_ID })))
    h.chat(signedIn(ALICE)).closePanel()
    h.act(ALICE, { type: 'typed', text: 'Is it live yet?' })
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.at(-1)?.body).not.toHaveProperty('drafted_id')
  })

  it('P05: closing a draft during a read clears the edit target and a late answer cannot revive it', async () => {
    const waiting = later()
    let reads = 0
    const h = harness({ [ALICE]: changingDesk('Who would approve this?') }, () => ++reads === 1 ? waiting.promise : json(ANSWER))
    h.chat(signedIn(ALICE)).openPanel({ kind: 'draft', id: DRAFTED_ID }, null)
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    h.chat(signedIn(ALICE)).closePanel()
    waiting.settle(json(reply))
    await settle()
    expect(h.desk(ALICE).changing).toBeNull()
    h.act(ALICE, { type: 'typed', text: 'What time does it run?' })
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.at(-1)?.body).not.toHaveProperty('drafted_id')
  })

  it('P05: changing drafts never sends the question to the previous edit target', async () => {
    const h = harness({ [ALICE]: changingDesk('What are we still missing?') }, () => json(ANSWER))
    h.chat(signedIn(ALICE)).openPanel({ kind: 'draft', id: DRAFTED_ID }, null)
    h.chat(signedIn(ALICE)).openPanel({ kind: 'draft', id: 'dw_next' }, null)
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isPlanner).map(s => s.body)).toEqual([expect.objectContaining({ drafted_id: 'dw_next' })])
    expect(h.seen.filter(isDraftWrite)).toEqual([])
    expect(h.desk(ALICE).changing).toBeNull()
  })

  it('P05: a read of an open draft does not authorize an edit after leaving it', async () => {
    const h = harness({ [ALICE]: afterQuestion(CHANGE) }, request => isPlanner(pathOf(request)) ? json(ANSWER) : json(REVISION_3, 202))
    h.chat(signedIn(ALICE)).openPanel({ kind: 'workflows' }, null)
    h.chat(signedIn(ALICE)).pushPanel({ kind: 'draft', id: DRAFTED_ID })
    h.chat(signedIn(ALICE)).backPanel()
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isDraftWrite)).toEqual([])
  })

  it('P05: changing identity keeps the open draft out of another person’s reply', async () => {
    const h = harness({ [ALICE]: afterQuestion(''), bob: { ...EMPTY_DESK, text: 'Can you recap this draft?' } }, () => json(ANSWER))
    h.chat(signedIn(ALICE)).openPanel({ kind: 'draft', id: DRAFTED_ID }, null)
    h.chat(signedIn('bob')).sendText()
    await settle()
    expect(h.seen.filter(isPlanner)[0]?.body).not.toHaveProperty('drafted_id')
  })

  it('uses the draft shown for a read, then sends an explicit hour correction to that revision only', async () => {
    const h = harness({ [ALICE]: afterDraft('Who approves this?') }, request => isPlanner(pathOf(request)) ? json(reply) : json(REVISION_3, 202))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isPlanner)[0]?.body).toMatchObject({ drafted_id: DRAFTED_ID })
    expect(h.seen.filter(isDraftWrite)).toEqual([])
    h.act(ALICE, { type: 'typed', text: CHANGE })
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isChange).map(s => s.body)).toEqual([{ words: CHANGE, revision: READY.revision, from_chat: CHAT_A }])
    expect(h.seen.find(isChange)?.key).toBeTruthy()
    expect(h.desk(ALICE).changing).toBeNull()
    expect(h.desk(ALICE).thread.messages.at(-1)).toMatchObject({ kind: 'reply', reply: { answer: 'question', draft_focus: { revision: 3 } } })
  })

  it.each(['Show me what would happen. Don’t run it.', 'Thanks', 'Can we skip approval?', 'yes', 'Does that create a ticket now?', 'What if we moved it to 10 am instead?'])('keeps “%s” a read', async text => {
    const h = harness({ [ALICE]: afterQuestion(text) }, () => json(reply))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isDraftWrite)).toEqual([])
    expect(h.seen.filter(isPlanner)[0]?.body).toMatchObject({ drafted_id: DRAFTED_ID })
  })

  it.each(['Which workflows have stopped?', 'Draft a second Jira workflow for OPS.', 'Start over.', 'What about my watchlist?'])('leaves the target out of “%s”', async text => {
    const h = harness({ [ALICE]: afterQuestion(text) }, () => json(ANSWER))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isDraftWrite)).toEqual([])
    expect(h.seen.filter(isPlanner)[0]?.body).not.toHaveProperty('drafted_id')
  })

  it.each(['Start over.', 'Start a new plan.'])('releases the open draft and edit target after “%s”', async text => {
    const open: Desk = { ...afterQuestion(text), changing: CHANGING, panel: { from: null, stack: [{ kind: 'draft', id: DRAFTED_ID }] } }
    const h = harness({ [ALICE]: open }, () => json({ ...ANSWER, context: 'reset' }))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.desk(ALICE).changing).toBeNull()
    expect(h.desk(ALICE).panel).toBeNull()
    h.act(ALICE, { type: 'typed', text: 'Who approves this?' })
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isDraftWrite)).toEqual([])
    expect(h.seen.filter(isPlanner).map(s => s.body)).toEqual([expect.not.objectContaining({ drafted_id: DRAFTED_ID }), expect.not.objectContaining({ drafted_id: DRAFTED_ID })])
  })

  it.each(['Make it 10 instead.', 'Move it to 25 am.', 'Change the schedule to 12:92.'])('asks about an unclear clock without a request for “%s”', async text => {
    const h = harness({ [ALICE]: afterQuestion(text) }, () => json(ANSWER))
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen).toEqual([])
    expect(h.desk(ALICE).problem).toMatch(/did you mean/i)
    expect(h.desk(ALICE).text).toBe(text)
  })

  it('keeps the words, revision and key after losing a time change response', async () => {
    let tries = 0
    const h = harness({ [ALICE]: afterQuestion(CHANGE) }, request => {
      if (!isChange(pathOf(request))) return json(READY)
      return ++tries === 1 ? json({}, 503) : json(REVISION_3, 202)
    })
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.desk(ALICE).problem).toContain('couldn’t confirm')
    expect(h.desk(ALICE).text).toBe(CHANGE)
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    const changes = h.seen.filter(isChange)
    expect(changes).toHaveLength(2)
    expect(changes[0]?.key).toBeTruthy()
    expect(changes[1]?.key).toEqual(changes[0]?.key)
    expect(changes[1]?.body).toEqual(changes[0]?.body)
  })

  it('cannot change the last draft after New chat', async () => {
    const h = harness({ [ALICE]: afterQuestion(CHANGE) }, () => json(ANSWER))
    h.act(ALICE, { type: 'new_chat' })
    h.act(ALICE, { type: 'typed', text: CHANGE })
    h.chat(signedIn(ALICE)).sendText()
    await settle()
    expect(h.seen.filter(isDraftWrite)).toEqual([])
  })
})
