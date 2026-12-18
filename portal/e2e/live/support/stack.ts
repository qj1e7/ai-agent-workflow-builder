import { expect, request, type APIRequestContext } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { connectMockModel } from './settings'

export const MOCK_GITHUB_URL = process.env['MOCK_GITHUB_URL'] ?? 'http://mock-github:8200'
/** platform-api waits this long before it re-runs a failed leg (operator_retry_delay in orchestration/dispatch.py). */
export const PLATFORM_RETRY_DELAY_MS = 3_000

type Json = Record<string, unknown>

export interface RunSnapshot {
  run_id: string
  use_case_id: string
  state: string
  use_case_name: string
  started_by: string
  test: boolean
  reason?: string | null
  retryable?: boolean | null
  stage?: string | null
  outcome?: string | null
}

export interface Ticket {
  key: string
  title: string
  body: string
  run_id: string
}

export interface TeamsMessage {
  id: string
  text: string
  link: string
  channel: string
  run_id: string
  approval_id: string
}

export type Proof = Readonly<Record<string, string>>

export interface Software {
  readonly name: string
  readonly repo: string
  readonly our_version: string
}

/** The mock GitHub has newer releases for both, so a check of either proposes a ticket. */
export const LANGGRAPH: Software = { name: 'LangGraph', repo: 'langchain-ai/langgraph', our_version: '1.2.14' }
export const REDIS: Software = { name: 'Redis', repo: 'redis/redis', our_version: '8.2.0' }

interface Listed {
  readonly use_case_id: string
  readonly state: string
  readonly schedule: unknown
}

export interface Answer<T> {
  readonly status: number
  readonly body: T
}

export interface WaitingRun {
  readonly runId: string
  readonly approvalId: string
}

/** The backend as the Portal sees it: through the Portal's own address, so the nginx proxy is part of the check. */
export class Backend {
  private readonly http: APIRequestContext
  private readonly proofs = new Map<string, Proof>()

  private readonly baseURL: string

  private constructor(http: APIRequestContext, baseURL: string) {
    this.http = http
    this.baseURL = baseURL
  }

  proofOf(user: string): Proof {
    return this.proofs.get(user) ?? { 'X-Dev-User': user }
  }

  signedIn(user: string, proof: Proof): void {
    this.proofs.set(user, proof)
  }

  static async connect(baseURL: string): Promise<Backend> {
    return new Backend(await request.newContext({ baseURL }), baseURL)
  }

  async dispose(): Promise<void> {
    await this.http.dispose()
  }

  async get<T = Json>(user: string, path: string): Promise<T> {
    const response = await this.http.get(path, { headers: this.proofOf(user) })
    expect(response.status(), `GET ${path} as ${user}`).toBe(200)
    return (await response.json()) as T
  }

  async send<T = Json>(method: 'POST' | 'PUT' | 'DELETE', user: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<Answer<T>> {
    const response = await this.http.fetch(path, { method, headers: { ...this.proofOf(user), ...headers }, ...(body === undefined ? {} : { data: body }) })
    const text = await response.text()
    return { status: response.status(), body: (text ? JSON.parse(text) : null) as T }
  }

  async post<T = Json>(user: string, path: string, body?: unknown, headers?: Record<string, string>, expected: readonly number[] = [200, 201]): Promise<T> {
    const answer = await this.send<T>('POST', user, path, body, headers)
    expect(expected, `POST ${path} as ${user} answered ${answer.status}: ${JSON.stringify(answer.body)}`).toContain(answer.status)
    return answer.body
  }

  /**
   * A Planner layout set up and deployed to live (ADR 0061): pressed by `user`, approved by Bob when an Approver is asked, then
   * followed until the deploy turns it on. The deploy's test run asks the model, so one is connected first when none is.
   */
  async setUpLive(user: string, body: Json): Promise<string> {
    await connectMockModel(this.baseURL)
    const made = await this.post<{ use_case_id: string }>(user, '/api/v1/agent-use-cases', body, undefined, [201])
    const path = `/api/v1/use-cases/${made.use_case_id}/deploy`
    const pressed = await this.post<{ approval_link: string | null }>(user, path)
    if (pressed.approval_link !== null) {
      const approvalId = pressed.approval_link.split('/').pop() ?? ''
      const { digest } = await this.get<{ digest: string }>('bob', `/api/v1/deploy-approvals/${approvalId}`)
      await this.post('bob', `/api/v1/deploy-approvals/${approvalId}/decisions`, { verdict: 'approve', digest }, undefined, [201])
    }
    await expect
      .poll(
        async () => {
          const { deploy } = await this.get<{ deploy: { state: string; words: string | null } | null }>(user, path)
          return deploy?.words ? `${deploy.state}: ${deploy.words}` : deploy?.state
        },
        { message: `${made.use_case_id} is deployed to live`, timeout: 60_000 },
      )
      .toBe('on')
    return made.use_case_id
  }

  /** Every workflow there is, or null where the stack doesn't take a dev sign-in. */
  private async workflows(): Promise<readonly Listed[] | null> {
    const response = await this.http.get('/api/v1/use-cases', { headers: this.proofOf('alice') })
    return response.ok() ? ((await response.json()) as { use_cases: Listed[] }).use_cases : null
  }

  async workflowIds(): Promise<ReadonlySet<string> | null> {
    const all = await this.workflows()
    return all && new Set(all.map((workflow) => workflow.use_case_id))
  }

  /**
   * Pauses each workflow on a schedule that wasn't there `before`, however the test made it. Left on, it runs at its time during
   * a later test, and when that test has Jira or GitHub off the run stops and joins Alice's Needs you while the test counts it
   * (run 50185675624, at 8:00 in Singapore). The watchlist keeps its own schedule, which its tests turn off.
   */
  async pauseSchedulesSince(before: ReadonlySet<string> | null): Promise<void> {
    const made = (await this.workflows())?.filter((workflow) => !before?.has(workflow.use_case_id) && workflow.state === 'on' && workflow.schedule !== null) ?? []
    if (before === null || made.length === 0) return
    const { watchlist } = await this.get<{ watchlist: { use_case_id: string } | null }>('alice', '/api/v1/watchlist')
    for (const { use_case_id: id } of made) {
      if (id !== watchlist?.use_case_id) await this.post('alice', `/api/v1/use-cases/${id}/pause`, {}, undefined, [200, 404])
    }
  }

  async delete<T = Json>(user: string, path: string, expected: readonly number[] = [200, 204]): Promise<T> {
    const answer = await this.send<T>('DELETE', user, path)
    expect(expected, `DELETE ${path} as ${user} answered ${answer.status}`).toContain(answer.status)
    return answer.body
  }

  /** A schedule change from the version a page has just read, as the Portal sends it. A change with no version is refused. */
  async saveWorkflowSchedule(user: string, useCaseId: string, schedule: { day: string; at: string; via?: string }): Promise<Answer<Json>> {
    const { version } = await this.get<{ version: number }>(user, `/api/v1/use-cases/${useCaseId}`)
    return this.send('PUT', user, `/api/v1/use-cases/${useCaseId}/schedule`, { ...schedule, expected_version: version })
  }

  async saveWatchlistSchedule(user: string, schedule: { day: string; at: string }): Promise<Answer<Json>> {
    const { watchlist } = await this.get<{ watchlist: { version: number } | null }>(user, '/api/v1/watchlist')
    return this.send('PUT', user, '/api/v1/watchlist/schedule', { ...schedule, expected_version: watchlist?.version ?? 1 })
  }

  /** Turns the watchlist's schedule off from the version read just now. With no watchlist there is nothing to turn off. */
  async turnOffWatchlistSchedule(user: string): Promise<void> {
    const { watchlist } = await this.get<{ watchlist: { version: number } | null }>(user, '/api/v1/watchlist')
    if (watchlist) await this.delete(user, `/api/v1/watchlist/schedule?expected_version=${String(watchlist.version)}`)
  }

  /** Empties the watchlist, adds the software afresh with no ticket history and turns the schedule off. Answers the check's id. */
  async freshWatchlist(user = 'alice', software: readonly Software[] = [LANGGRAPH]): Promise<string> {
    const { watchlist } = await this.get<{ watchlist: { use_case_id: string; software: { id: string }[] } | null }>(user, '/api/v1/watchlist')
    if (watchlist) await this.declineWaitingChecks(watchlist.use_case_id)
    for (const item of watchlist?.software ?? []) await this.delete(user, `/api/v1/watchlist/software/${item.id}`)
    let useCaseId = ''
    for (const item of software) useCaseId = (await this.post<{ use_case_id: string }>(user, '/api/v1/watchlist/software', item, {}, [201])).use_case_id
    await this.turnOffWatchlistSchedule(user)
    return useCaseId
  }

  /**
   * On its own n8n workflow the watchlist has at most one check waiting for a yes, and a check started while one waits is
   * skipped (ADR 0026). Specs leave checks waiting on purpose, so Bob declines any that still wait, which writes nothing.
   */
  async declineWaitingChecks(useCaseId: string): Promise<void> {
    for (const run of await this.runs()) {
      if (run.use_case_id !== useCaseId || run.state !== 'awaiting_approval') continue
      const approvalId = await this.approvalIdOf(run.run_id)
      // A request already decided can still show its run waiting until n8n takes the answer.
      const { digest, steps } = await this.get<{ digest: string; steps: { status: string }[] }>('bob', `/api/v1/approvals/${approvalId}`)
      if (!steps.some((step) => step.status === 'open')) continue
      await this.post('bob', `/api/v1/approvals/${approvalId}/decisions`, { step: 0, verdict: 'decline', digest }, undefined, [201, 409])
    }
  }

  async startCheck(user = 'alice', software: readonly Software[] = [LANGGRAPH]): Promise<string> {
    return this.checkNow(user, await this.freshWatchlist(user, software))
  }

  /** Adds one more software to the watchlist as it is, so a second check proposes it while the first still waits. */
  async addAndCheck(user: string, software: Software): Promise<string> {
    const { use_case_id: useCaseId } = await this.post<{ use_case_id: string }>(user, '/api/v1/watchlist/software', software, {}, [201])
    await this.turnOffWatchlistSchedule(user)
    return this.checkNow(user, useCaseId)
  }

  async checkNow(user: string, useCaseId: string): Promise<string> {
    const started = await this.post<{ run_id: string }>(user, `/api/v1/use-cases/${useCaseId}/runs`, undefined, { 'Idempotency-Key': randomUUID() }, [201])
    return started.run_id
  }

  async waitingRun(user = 'alice', software: readonly Software[] = [LANGGRAPH]): Promise<WaitingRun> {
    const runId = await this.startCheck(user, software)
    await this.waitForState(runId, ['awaiting_approval'])
    return { runId, approvalId: await this.approvalIdOf(runId) }
  }

  /** A check of LangGraph and Redis while GitHub has no Redis, so the request waits with one ticket and Redis not checked. */
  async waitingRunWithUnread(user = 'alice'): Promise<WaitingRun> {
    const useCaseId = await this.freshWatchlist(user, [LANGGRAPH, REDIS])
    await setMockGithubMode('not_found', REDIS.repo)
    try {
      const runId = await this.checkNow(user, useCaseId)
      await this.waitForState(runId, ['awaiting_approval'])
      return { runId, approvalId: await this.approvalIdOf(runId) }
    } finally {
      await setMockGithubMode('ok', REDIS.repo)
    }
  }

  async runs(user = 'alice'): Promise<RunSnapshot[]> {
    return (await this.get<{ runs: RunSnapshot[] }>(user, '/api/v1/runs')).runs
  }

  run(runId: string, user = 'alice'): Promise<RunSnapshot> {
    return this.get<RunSnapshot>(user, `/api/v1/runs/${runId}`)
  }

  async tickets(): Promise<Ticket[]> {
    return (await this.get<{ tickets: Ticket[] }>('alice', '/api/v1/mock-jira/tickets')).tickets
  }

  async teamsMessages(): Promise<TeamsMessage[]> {
    return (await this.get<{ messages: TeamsMessage[] }>('alice', '/api/v1/teams-stub/messages')).messages
  }

  async approvalIdOf(runId: string): Promise<string> {
    const { events } = await this.get<{ events: { kind: string; data: { approval_id?: string } }[] }>(
      'alice',
      `/api/v1/runs/${runId}/events?after=0`,
    )
    const requested = events.find((event) => event.kind === 'approval_requested')
    expect(requested, `run ${runId} has asked for an approval`).toBeDefined()
    return requested?.data.approval_id ?? ''
  }

  /** Polls until the run has left a state, for the moment between a click on Retry and the platform acting on it. */
  async waitToLeave(runId: string, state: string, timeoutMs = 15_000): Promise<void> {
    await expect
      .poll(async () => (await this.run(runId)).state, { message: `run ${runId} leaves ${state}`, timeout: timeoutMs, intervals: [250] })
      .not.toBe(state)
  }

  /** Polls the run until it is in one of the states, and fails early if it ends somewhere else. */
  async waitForState(runId: string, states: readonly string[], timeoutMs = 90_000): Promise<RunSnapshot> {
    const ended = ['succeeded', 'rejected', 'failed']
    let last: RunSnapshot | undefined
    await expect
      .poll(
        async () => {
          last = await this.run(runId)
          if (!states.includes(last.state) && ended.includes(last.state)) {
            throw new Error(`run ${runId} ended as ${last.state} (${last.reason ?? 'no failure reason'}), wanted ${states.join(' or ')}`)
          }
          return states.includes(last.state)
        },
        { message: `run ${runId} reaches ${states.join(' or ')}`, timeout: timeoutMs, intervals: [500] },
      )
      .toBe(true)
    return last as RunSnapshot
  }
}

/** Sets how the mock GitHub answers, for every repository or for one. */
export async function setMockGithubMode(mode: 'ok' | 'unavailable' | 'not_found', repo?: string): Promise<void> {
  const http = await request.newContext()
  try {
    const response = await http.post(`${MOCK_GITHUB_URL}/_admin/mode`, { data: repo === undefined ? { mode } : { mode, repo } })
    expect(response.status(), `mock-github accepts mode ${mode}${repo === undefined ? '' : ` for ${repo}`}`).toBe(200)
  } finally {
    await http.dispose()
  }
}
