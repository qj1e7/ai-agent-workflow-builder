import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import type { Page } from '@playwright/test'

/**
 * The decision card's stories (contracts/fixtures/decision-cards), each behind the page that shows it, with every answer of the platform
 * made here. A real stack can't be put in some of the states: nobody waits two days for a request to expire.
 */
const FIXTURES = path.join(path.dirname(fileURLToPath(import.meta.url)), '../../../../contracts/fixtures')
type Json = Record<string, unknown>
const read = <T = Json>(file: string): T => JSON.parse(readFileSync(path.join(FIXTURES, file), 'utf8')) as T

type Piece = { readonly text: string; readonly ours: boolean }
export interface Card {
  readonly title: readonly Piece[]
  readonly state: 'waiting' | 'approved' | 'declined' | 'ended' | 'invalid'
  readonly tag: string
  readonly rows: readonly { readonly about: string; readonly label: string; readonly lines: readonly (readonly Piece[])[] }[]
  readonly ai_summary: { readonly label: string; readonly text: string } | null
  readonly stands: readonly Piece[]
  readonly late_press: readonly Piece[] | null
}

export const KINDS = ['draft', 'change', 'fix', 'again', 'run'] as const
export const STATES = ['waiting', 'one-of-two', 'approved', 'declined', 'expired', 'ended', 'invalid'] as const
export type Kind = (typeof KINDS)[number]
export type State = (typeof STATES)[number]

export const said = (line: readonly Piece[]): string => line.map((piece) => piece.text).join('')

/** A request whose recorded answers can't count has no story, so it is the waiting one in the words ADR 0075 gives that state. */
const CANT: Partial<Card> = {
  state: 'invalid',
  tag: 'Can’t be approved',
  stands: [{ text: 'It can’t be approved. The same person answered twice. Ask an Admin to contact whoever runs the platform.', ours: true }],
}

export function cardOf(kind: Kind, state: State): Card {
  const card = read<Card>(`decision-cards/${kind}.${state === 'invalid' ? 'waiting' : state}.json`)
  return state === 'invalid' ? { ...card, ...CANT } : card
}

/** The sketch's change, where GitLab moved, the filter before the delete changed and one delete is new (ADR 0074). */
export const sinceApproved = (): Json & { card: Card } => read('builder/deploy-approval.since-approved.json')

const STATUS: Readonly<Record<State, string>> = { waiting: 'waiting', 'one-of-two': 'waiting', approved: 'approved', declined: 'declined', expired: 'expired', ended: 'withdrawn', invalid: 'waiting' }
const open = (state: State) => state === 'waiting' || state === 'one-of-two'

const FIX = {
  fix_id: 'fix_01FIRST',
  run_id: 'run_01JB9',
  use_case_id: 'uc_01JB9',
  asked_by: 'Alice',
  answered_by: null,
  made_by: 'fix_drafter',
  cause: 'Jira has no project OLD.',
  failure_text: '“Make the ticket” failed in n8n: project OLD was not found.',
  failed_part: ['Make the ticket'],
  changes: ['“Make the ticket”: the project is MOCK, not OLD.'],
  approvers: [],
  scenarios: [
    { name: 'replay_the_stop', kind: 'replay_the_stop', verdict: 'passed', step: null, why: null },
    { name: 'A newer release', kind: 'newer', verdict: 'passed', step: null, why: null },
  ],
  checks: [{ check: 'inside_the_failed_part', passed: true, words: 'The change stays inside the blocks where the run stopped.' }],
  read_list: null,
}

function deployView(kind: Exclude<Kind, 'run'>, state: State, card: Card): Json {
  const base = read<Json & { approval: Json }>(`builder/deploy-approval.${kind === 'change' || kind === 'again' ? `${kind}.` : ''}bob.json`)
  const decided = state === 'approved' || state === 'declined'
  return {
    ...base,
    ...(kind === 'fix' ? { fix: FIX } : {}),
    card,
    approval: { ...base.approval, status: STATUS[state], ...(decided ? { decided_by: 'Bob', approved_by: state === 'approved' ? ['Bob'] : [] } : {}) },
    you_can_decide: open(state),
    why_not: open(state) ? null : 'It’s not waiting for approval any more.',
    needs: { approvers: state === 'one-of-two' ? 2 : 1, choice: 'always_ask', level: state === 'one-of-two' ? 'high' : 'normal', reasons: [], too_few: false },
    ...(state === 'approved' && (kind === 'fix' || kind === 'change') ? { after_yes: { state: 'live', words: 'Version 2 is live.' } } : {}),
  }
}

/** The activity a run in this state has, under the one run the page opens. */
const RUN_EVENTS: Readonly<Record<State, readonly [file: string, upTo: number]>> = {
  waiting: ['success', 15],
  'one-of-two': ['success', 15],
  approved: ['success', 99],
  declined: ['rejected', 99],
  expired: ['expired', 99],
  ended: ['expired', 99],
  invalid: ['success', 15],
}
const STEP: Readonly<Record<State, string>> = { waiting: 'open', 'one-of-two': 'open', approved: 'approved', declined: 'declined', expired: 'expired', ended: 'cancelled', invalid: 'open' }
const RUN_VIEW: Readonly<Record<State, string>> = { waiting: 'success.awaiting_approval', 'one-of-two': 'success.awaiting_approval', approved: 'success.final', declined: 'rejected.final', expired: 'success.awaiting_approval', ended: 'success.awaiting_approval', invalid: 'success.awaiting_approval' }

export interface Told {
  /** What the page under test may be told next, so a press can meet a request that moved on. */
  readonly card: Card
  readonly state: State
}

type Event = Json & { readonly seq: number }

const APPROVAL = 'apr_01JB8'
const RUN = 'run_01JB8'

function runParts({ card, state }: Told): { approval: Json; run: Json; events: Event[] } {
  const base = read<Json & { steps: Json[] }>(state === 'one-of-two' ? 'approvals/access_review.erin.json' : 'approvals/apr_01JB8.bob.json')
  const [file, upTo] = RUN_EVENTS[state]
  const events = read<Event[]>(`runs/${file}.json`).filter((event) => event.seq <= upTo).map((event) => ({ ...event, run_id: RUN }))
  const decided = state === 'approved' || state === 'declined'
  return {
    approval: {
      ...base,
      card,
      you_can_decide: open(state),
      why_not: open(state) ? null : 'not_open',
      steps: state === 'one-of-two' ? base.steps : base.steps.map((step) => ({ ...step, status: STEP[state], ...(decided ? { decided_by: 'bob', decided_at: '2026-11-03T02:20:23Z' } : {}) })),
    },
    run: { ...read(`views/${RUN_VIEW[state]}.json`), run_id: RUN, last_seq: events.length, ...(state === 'expired' || state === 'ended' ? { state: 'expired' } : {}) },
    events: events.map((event) => JSON.parse(JSON.stringify(event).replaceAll(/apr_01[A-Z0-9]+/g, APPROVAL)) as Event),
  }
}

export const pathOf = (kind: Kind): string => (kind === 'run' ? `/runs/${RUN}` : `/deploy-approvals/${APPROVAL}`)

export interface Mocked {
  /** Every decision the page sent. */
  readonly sent: Json[]
  /** What the platform says from now on. */
  tell(next: Told): void
  /** What a press gets: taken by default. */
  answer(status: number, body: unknown): void
}

/** A route can only answer once, so the page's live stream is made from the JSON page of events, and stays open as the platform's does. */
function keepTheStreamOpen(): void {
  const send = window.fetch.bind(window)
  window.fetch = async (input, init) => {
    const asked = new Request(input, init)
    if (asked.headers.get('accept') !== 'text/event-stream') return send(asked)
    const page = await send(`${asked.url}?after=${asked.headers.get('last-event-id') ?? '0'}`, { headers: { accept: 'application/json' } })
    const { events } = (await page.json()) as { events: { seq: number }[] }
    const frames = events.map((event) => `id: ${String(event.seq)}\nevent: activity\ndata: ${JSON.stringify(event)}\n\n`)
    const body = new ReadableStream({ start: (stream) => stream.enqueue(new TextEncoder().encode(frames.join(''))) })
    return new Response(body, { headers: { 'content-type': 'text/event-stream' } })
  }
}

/** Answers every call of the page from the stories. `as` is who reads it: an Approver who may decide unless `change` says otherwise. */
export async function mockPlatform(page: Page, kind: Kind, first: Told, change: (view: Json) => Json = (view) => view, as: 'bob' | 'carol' = 'bob'): Promise<Mocked> {
  let now = first
  let reply: { status: number; body: unknown } = { status: 200, body: read('approvals/decision.approved.json') }
  const sent: Json[] = []
  await page.addInitScript((user) => localStorage.setItem('portal.dev-user', user), as)
  await page.addInitScript(keepTheStreamOpen)
  await page.route(/\/config\.json$/, (route) => route.fulfill({ json: { mode: 'live' } }))
  await page.route(/\/api\/v1\//, async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const at = url.pathname.replace('/api/v1', '')
    if (request.method() === 'POST') {
      if (!at.endsWith('/decisions')) return route.fulfill({ status: 404, json: { detail: 'Not found.' } })
      sent.push(request.postDataJSON() as Json)
      return route.fulfill({ status: reply.status, json: reply.body })
    }
    const answered = ((): Json | undefined => {
      if (at === '/me') return { id: as, display: as === 'bob' ? 'Bob' : 'Carol', roles: as === 'bob' ? ['approver', 'admin'] : ['operator'], on_list: true, n8n_access: false, time_zone: 'Asia/Singapore', approval_off: null, real_person: null, can_act_as: false }
      if (at === '/home') return read(`builder/home.${as === 'bob' ? 'bob' : 'alice'}.json`)
      if (at === '/runs') return { runs: [] }
      if (at === '/use-cases') return { use_cases: [] }
      if (at.startsWith('/deploy-approvals/') && kind !== 'run') return change(deployView(kind, now.state, now.card))
      if (at.startsWith('/approvals/')) return change(runParts(now).approval)
      if (at === `/runs/${RUN}`) return runParts(now).run
      if (/^\/use-cases\/[^/]+$/.test(at)) return { ...read('builder/use-case.json'), use_case_id: at.split('/')[2] }
      return undefined
    })()
    if (at === `/runs/${RUN}/events`) return route.fulfill({ json: { events: runParts(now).events.filter(({ seq }) => seq > Number(url.searchParams.get('after') ?? 0)) } })
    return answered === undefined ? route.fulfill({ status: 404, json: { detail: 'Not found.' } }) : route.fulfill({ json: answered })
  })
  return {
    sent,
    tell: (next) => void (now = next),
    answer: (status, body) => void (reply = { status, body }),
  }
}
