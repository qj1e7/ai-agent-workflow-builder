import { readFileSync } from 'node:fs'
import type { Page } from '@playwright/test'

/** The shared fixtures. run.sh mounts them at this same place beside the specs. */
const fixture = (name: string): unknown => JSON.parse(readFileSync(new URL(`../../../../contracts/fixtures/${name}`, import.meta.url), 'utf8'))

export interface MockApi {
  /** Every request that was not a read, such as "POST /api/v1/runs". */
  readonly writes: string[]
}

type Answers = Readonly<Record<string, unknown>>

const WORKFLOW = fixture('builder/use-case.turned-on.json') as { use_case_id: string }

const COMMON: Answers = {
  '/stub/users': fixture('stubs/dev-users.json'),
  '/teams-stub/messages': fixture('stubs/teams-messages.json'),
  '/capabilities': fixture('planner/capabilities.json'),
  '/use-cases': { use_cases: [WORKFLOW] },
  [`/use-cases/${WORKFLOW.use_case_id}`]: WORKFLOW,
  [`/use-cases/${WORKFLOW.use_case_id}/versions`]: fixture('builder/versions.json'),
  '/runs': { runs: [] },
  '/runs/run_01JB8': fixture('views/success.awaiting_approval.json'),
  '/runs/run_01JB8/events': { events: (fixture('runs/success.json') as readonly { seq: number }[]).filter(({ seq }) => seq <= 15) },
  '/watchlist': { watchlist: fixture('watchlist/statuses.json') },
  '/drafts': { drafts: [] },
  '/team-requests': { requests: [] },
  '/drafted-workflows': { drafted: [] },
  [`/use-cases/${WORKFLOW.use_case_id}/change`]: { ...(fixture('builder/workflow-change.json') as object), use_case_id: WORKFLOW.use_case_id },
  '/approvals/apr_01JB8': fixture('approvals/apr_01JB8.bob.json'),
  '/deploy-approvals/apr_01JDRAFTRELEASE': fixture('builder/deploy-approval.bob.json'),
  '/agent-cards': fixture('cards/list.json'),
  '/tools': fixture('cards/tools.json'),
  '/templates': fixture('builder/templates.json'),
  '/people': fixture('people/list.json'),
  '/confirmations': { confirmations: [] },
  '/me/n8n': fixture('people/me-n8n.ready.json'),
  '/settings/model': fixture('settings/model.active.json'),
  '/settings/systems': fixture('settings/systems.alice.json'),
  '/settings/connections': fixture('settings/connections.json'),
  '/settings/history': fixture('settings/history.json'),
  '/settings/team-defaults': fixture('settings/team-defaults.alice.json'),
  '/settings/approval': fixture('settings/approval.always.carol.json'),
}

/** Answers every API call of one page from the shared fixtures, so nothing reaches a real platform, and records what was asked of it. */
export async function mockApi(page: Page, answers: Answers): Promise<MockApi> {
  const api: MockApi = { writes: [] }
  const all: Answers = { ...COMMON, ...answers }
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request()
    const { pathname } = new URL(request.url())
    const asked = pathname.replace(/^\/api\/v1/, '')
    if (request.method() !== 'GET') api.writes.push(`${request.method()} ${pathname}`)
    if (request.method() === 'GET' && asked in all) await route.fulfill({ json: all[asked] })
    else await route.fulfill({ status: 404, json: { detail: 'Not found.' } })
  })
  return api
}

export const homeOf = (name: 'alice' | 'bob' | 'day-one'): unknown => fixture(`builder/home.${name}.json`)
export const NO_MODEL: unknown = fixture('settings/model.empty.json')

/** Both steps and their shared project matter when a card is reused for a Jira report. */
export function jiraReportPlan(project: string) {
  const card = {
    card_id: 'test', name: 'TEST - please ignore',
    inputs: [{ name: 'Project', kind: 'jira_project', what: 'Where to look and write.', example: 'MOCK' }],
    blocks: [
      { tool: 'jira.search', say: 'Find the requested tickets.' },
      { tool: 'jira.create_ticket', say: 'Propose one ticket with the results.' },
    ],
    approvals: [{ tool: 'jira.create_ticket', approvers: 1 }],
  }
  return { decision: 'use_one', reason: '', questions: [], agents: [{ card, values: { Project: project }, part: 'Write the report.', missing: [] }] }
}
