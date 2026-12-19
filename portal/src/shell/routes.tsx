import { lazy, Suspense, type ReactNode } from 'react'
import { Navigate, Route, Routes, useLocation, useParams, useSearchParams } from 'react-router'
import { HomePage } from '../screens/home/HomePage'
import { SettingsPage } from '../screens/settings/SettingsPage'
import type { Icon } from '../ui/icons'
import { ActivityPage } from '../screens/activity/ActivityPage'
import { ApprovalsPage } from '../screens/approvals/ApprovalsPage'
import { WorkflowRoute } from '../screens/workflows/WorkflowPage'
import { WorkflowsPage } from '../screens/workflows/WorkflowsPage'
import { useWatchlist } from '../api/queries'
import type { FromPage } from '../ui/fromList'
import { WATCHLIST_PATH } from '../screens/software/software'
import { WhatItCanDoPage } from '../screens/agents/WhatItCanDoPage'
import { WHAT_IT_CAN_DO_PATH, whatItCanDoPath } from '../screens/agents/agents'
import { JIRA_PATH } from '../screens/jira/tickets'
import { ActivityIcon, ApprovalsIcon, HomeIcon, SettingsIcon, TicketIcon, WorkflowsIcon } from './icons'
import { NotFoundPage } from './NotFoundPage'
import { PRODUCT } from './product'
import { PageHead } from './PageHead'
import { greeting, today } from './today'

export interface PageContext {
  readonly name: string | null
  readonly now: Date
  readonly operator: boolean
}

type Words = string | ((context: PageContext) => string)

export interface PageEntry {
  readonly path: string
  readonly railLabel: string
  readonly icon: Icon
  readonly heading: Words
  readonly lead: Words
  readonly inRail: boolean
}

export const PAGE_IDS = ['home', 'workflows', 'activity', 'approvals', 'jira', 'settings'] as const
export type PageId = (typeof PAGE_IDS)[number]

export const PAGES: Readonly<Record<PageId, PageEntry>> = {
  home: {
    path: '/',
    railLabel: 'Home',
    icon: HomeIcon,
    heading: ({ name, now }) => (name ? `${greeting(now)}, ${name}` : greeting(now)),
    lead: ({ now }) => `${today(now)}.`,
    inRail: true,
  },
  workflows: {
    path: '/workflows',
    railLabel: 'Workflows',
    icon: WorkflowsIcon,
    heading: 'Workflows',
    lead: '',
    inRail: true,
  },
  activity: {
    path: '/activity',
    railLabel: 'Activity',
    icon: ActivityIcon,
    heading: 'Activity',
    lead: 'The runs of every workflow, newest first.',
    inRail: true,
  },
  approvals: {
    path: '/approvals',
    railLabel: 'Approvals',
    icon: ApprovalsIcon,
    heading: 'Approvals',
    lead: 'Requests that wait for a decision.',
    inRail: true,
  },
  jira: {
    path: JIRA_PATH,
    railLabel: 'Practice Jira',
    icon: TicketIcon,
    heading: 'Practice Jira',
    lead: 'Practice copy. Nothing reaches a real Jira.',
    inRail: false,
  },
  settings: {
    path: '/settings',
    railLabel: 'Settings',
    icon: SettingsIcon,
    heading: 'Settings',
    lead: '',
    inRail: false,
  },
}

const RunRoute = lazy(() => import('../screens/run/RunPage').then((module) => ({ default: module.RunRoute })))
const JiraRoute = lazy(() => import('../screens/jira/JiraPage').then((module) => ({ default: module.JiraRoute })))
const DeployApprovalRoute = lazy(() => import('../screens/drafted/DeployApprovalPage').then((module) => ({ default: module.DeployApprovalRoute })))
const ApprovalRoute = lazy(() => import('../screens/run/RunPage').then((module) => ({ default: module.ApprovalRoute })))

function Lazy({ children }: { children: ReactNode }) {
  return (
    <Suspense
      fallback={
        <p className="muted" role="status">
          Loading
        </p>
      }
    >
      {children}
    </Suspense>
  )
}

export const RAIL_PAGE_IDS: readonly PageId[] = PAGE_IDS.filter((id) => PAGES[id].inRail)

const under = (pathname: string, base: string) => pathname === base || pathname.startsWith(`${base}/`)

/** The rail pages that have pages under them, each address prefix with the rail page it belongs to. The first prefix a path is under wins. */
const SECTIONS: readonly (readonly [prefix: string, page: FromPage])[] = [
  [PAGES.workflows.path, 'workflows'],
  [PAGES.activity.path, 'activity'],
  ['/runs', 'activity'],
  [PAGES.approvals.path, 'approvals'],
  ['/deploy-approvals', 'approvals'],
]

/**
 * The rail item marked current: Home only at Home, and on a page under Workflows, Activity or Approvals that rail page. A run page
 * belongs to Activity and an approval page to Approvals, unless it was opened from another rail page, which then wins: a run opened
 * from a workflow's page marks Workflows.
 */
export function railCurrent(pathname: string, from: FromPage | null = null): PageId | null {
  if (pathname === PAGES.home.path) return 'home'
  const section = SECTIONS.find(([prefix]) => under(pathname, prefix))
  return section ? (from ?? section[1]) : null
}

/** The rail page a page leads one level up to: the one marked current, for a page under it. None for the rail page itself, and for every page outside the three. */
export function upFrom(pathname: string, from: FromPage | null = null): FromPage | null {
  const current = railCurrent(pathname, from)
  if (current !== 'workflows' && current !== 'activity' && current !== 'approvals') return null
  return pathname === PAGES[current].path ? null : current
}

/** What the header calls an address under a rail page, by what it is. */
const TITLES: readonly (readonly [prefix: string, title: string])[] = [
  [PAGES.workflows.path, 'Workflow'],
  ['/runs', 'Run'],
  [PAGES.approvals.path, 'Approval'],
  ['/deploy-approvals', 'Approval'],
  ['/setup-approvals', 'Approval'],
  [WHAT_IT_CAN_DO_PATH, 'What it can do'],
]

/** What the header names the page: a rail page by its label, and any other by what it is. */
export function headerTitle(pathname: string): string {
  const pages = PAGE_IDS.map((id) => PAGES[id])
  const own = pages.find((page) => page.path === pathname) ?? TITLES.flatMap(([prefix, title]) => (under(pathname, prefix) ? [{ railLabel: title }] : []))[0] ?? pages.find((page) => page.path !== PAGES.home.path && under(pathname, page.path))
  return own?.railLabel ?? PRODUCT
}

/** What the rail counts: Needs you on Home's item and what the person may decide on Approvals' (ADR 0081). */
export interface RailCounts {
  /** Needs you's count, from `needsTotal`, the same as Home's Needs you. */
  readonly needs?: number | undefined
  /** What the person may decide, from `approvalsTotal`, the same as Approvals' Waiting for you. */
  readonly approvals?: number | undefined
}

const COUNTED: Partial<Record<PageId, keyof RailCounts>> = { home: 'needs', approvals: 'approvals' }

/** Home's count is the Needs you count and Approvals' is what waits for the person. None shows for nothing, or before the number has loaded, and no other item has one. */
export function railCountFor(id: PageId, counts: RailCounts): number | null {
  const which = COUNTED[id]
  const count = which === undefined ? undefined : counts[which]
  return count !== undefined && count > 0 ? count : null
}

/** The item's name with its count: "Home, 2 things need you", "Approvals, 1 thing waits for you". */
export function railNameFor(id: PageId, count: number | null): string | undefined {
  if (count === null) return undefined
  if (id === 'home') return `${PAGES[id].railLabel}, ${count === 1 ? '1 thing needs' : `${String(count)} things need`} you`
  if (id === 'approvals') return `${PAGES[id].railLabel}, ${count === 1 ? '1 thing waits' : `${String(count)} things wait`} for you`
  return undefined
}

export function wordsOf(words: Words, context: PageContext): string {
  return typeof words === 'function' ? words(context) : words
}

/** Where an old /software address leads: the watchlist's workflow page, with the software it named, or Workflows when there is no watchlist. */
export function softwareDestination(pathname: string, watchlistId: string | null, search = ''): string {
  if (watchlistId === null) return PAGES.workflows.path
  const page = `${PAGES.workflows.path}/${watchlistId}`
  const asked = new URLSearchParams(search)
  const rest = pathname.slice(WATCHLIST_PATH.length).replace(/^\/+|\/+$/g, '')
  const kept = new URLSearchParams()
  // An old ?row= address names a software too, and the tab the address asks for stays.
  const software = rest === '' ? asked.get('row') : decodeURIComponent(rest)
  if (software) kept.set('software', software)
  const view = asked.get('view')
  if (view) kept.set('view', view)
  const query = kept.toString()
  return query === '' ? page : `${page}?${query}`
}

/** The Software page is the watchlist's workflow page now. It takes every address under /software there, once the watchlist is known. */
function OldSoftwareAddress() {
  const { pathname, search } = useLocation()
  const arrivedWith: unknown = useLocation().state
  const watchlist = useWatchlist()
  if (watchlist.isPending) {
    return (
      <p className="muted" role="status">
        Loading
      </p>
    )
  }
  return <Navigate to={softwareDestination(pathname, watchlist.data?.use_case_id ?? null, search)} replace state={arrivedWith} />
}

const OLD_NEW_PATH = '/new'
const OLD_AGENTS_PATH = '/agents'

/** The old New workflow address, and a saved draft's old link: both lead to Home, which reopens the draft as the Planner's card. */
function OldNewAddress() {
  const [search] = useSearchParams()
  const draft = search.get('draft')
  return <Navigate to={draft ? `${PAGES.home.path}?draft=${encodeURIComponent(draft)}` : PAGES.home.path} replace />
}

/** The Agent library is now What it can do. An agent's address and tab carry over for an Operator, and anyone else goes Home. */
export function oldAgentsDestination(operator: boolean, agentId: string | null, tab: string | null): string {
  return operator ? whatItCanDoPath({ show: tab, agent: agentId }) : PAGES.home.path
}

/** Where an old Explain address leads: the workflow's own page, since the Explain page is gone. */
export const oldExplainDestination = (useCaseId: string): string => `${PAGES.workflows.path}/${encodeURIComponent(useCaseId)}`

function OldExplainAddress() {
  const { useCaseId = '' } = useParams()
  return <Navigate to={oldExplainDestination(useCaseId)} replace />
}

/** A set-up approval's old address, which a Teams message or a bookmark may still hold, leads to the same approval as a deploy approval. */
export const oldDeployApprovalDestination = (approvalId: string): string => `/deploy-approvals/${encodeURIComponent(approvalId)}`

function OldDeployApproval() {
  const { approvalId = '' } = useParams()
  return <Navigate to={oldDeployApprovalDestination(approvalId)} replace />
}

function OldAgentsAddress({ operator }: { operator: boolean }) {
  const { agentId = null } = useParams()
  const [search] = useSearchParams()
  return <Navigate to={oldAgentsDestination(operator, agentId, search.get('tab'))} replace />
}

export function AppRoutes({ context }: { context: PageContext }) {
  return (
    <Routes>
      <Route path={`${OLD_AGENTS_PATH}/:agentId?`} element={<OldAgentsAddress operator={context.operator} />} />
      <Route
        path={PAGES.workflows.path}
        element={<WorkflowsPage heading={wordsOf(PAGES.workflows.heading, context)} now={context.now} />}
      />
      <Route path={PAGES.activity.path} element={<ActivityPage heading={wordsOf(PAGES.activity.heading, context)} lead={wordsOf(PAGES.activity.lead, context)} now={context.now} />} />
      <Route path={PAGES.approvals.path} element={<ApprovalsPage heading={wordsOf(PAGES.approvals.heading, context)} lead={wordsOf(PAGES.approvals.lead, context)} now={context.now} />} />
      <Route path={WHAT_IT_CAN_DO_PATH} element={<WhatItCanDoPage now={context.now} />} />
      <Route path={`${PAGES.workflows.path}/:useCaseId`} element={<WorkflowRoute now={context.now} />} />
      <Route path={`${PAGES.workflows.path}/:useCaseId/explain`} element={<OldExplainAddress />} />
      <Route path={PAGES.home.path} element={<HomePage greeting={wordsOf(PAGES.home.heading, context)} today={wordsOf(PAGES.home.lead, context)} now={context.now} />} />
      <Route path={`${WATCHLIST_PATH}/*`} element={<OldSoftwareAddress />} />
      <Route
        path={`${PAGES.jira.path}/:key?`}
        element={
          <>
            <PageHead heading={wordsOf(PAGES.jira.heading, context)} lead={wordsOf(PAGES.jira.lead, context)} />
            <Lazy>
              <JiraRoute />
            </Lazy>
          </>
        }
      />
      <Route path={PAGES.settings.path} element={<SettingsPage heading={wordsOf(PAGES.settings.heading, context)} lead={wordsOf(PAGES.settings.lead, context)} now={context.now} />} />
      <Route path={`${OLD_NEW_PATH}/*`} element={<OldNewAddress />} />
      <Route path="/runs/:runId" element={<Lazy><RunRoute /></Lazy>} />
      <Route path="/approvals/:approvalId" element={<Lazy><ApprovalRoute /></Lazy>} />
      <Route path="/deploy-approvals/:approvalId" element={<Lazy><DeployApprovalRoute /></Lazy>} />
      <Route path="/setup-approvals/:approvalId" element={<OldDeployApproval />} />
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  )
}
