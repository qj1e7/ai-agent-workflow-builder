import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import approvalOfBob from '../../../contracts/fixtures/builder/deploy-approval.bob.json'
import aliceHome from '../../../contracts/fixtures/builder/home.alice.json'
import bobHome from '../../../contracts/fixtures/builder/home.bob.json'
import dayOne from '../../../contracts/fixtures/builder/home.day-one.json'
import liveUseCase from '../../../contracts/fixtures/builder/use-case.turned-on.json'
import modelActive from '../../../contracts/fixtures/settings/model.active.json'
import modelEmpty from '../../../contracts/fixtures/settings/model.empty.json'
import { App } from '../App'
import { ApiProvider } from '../api/context'
import { createDevSession } from '../api/session'
import type { DeployApprovalView, HomeOut, Me, UseCaseView } from '../api/types'
import { DeployApproval } from '../screens/drafted/DeployApprovalPage'
import { SettingsTabs } from '../screens/settings/SettingsTabs'
import { Header } from '../shell/Header'
import { PersonMenu } from '../shell/PersonChip'
import { PLACES, type TourPlace } from './places'
import { stepsFor, STEPS } from './steps'
import { TourCard } from './Tour'
import { FRESH, parseTour, type TourProgress } from './kept'
import { lookOf, moveTour, NOT_HERE, stepNow } from './progress'
import { spotFor, type Around } from './spot'
import { hasTour } from './TourProvider'

const NOW = new Date('2026-11-03T15:00:00+08:00')
const CAROL: Me = { id: 'carol', display: 'Carol', roles: ['operator'] }
const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver'] }
const ERIN: Me = { id: 'erin', display: 'Erin', roles: ['admin'] }
const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'admin'], can_act_as: true }
const WORKFLOW = liveUseCase as UseCaseView

interface Seeds {
  readonly me?: Me
  readonly home?: HomeOut
  readonly model?: unknown
  readonly useCases?: readonly UseCaseView[]
}

function draw(node: ReactNode, path: string, { me = ALICE, home = aliceHome as HomeOut, model = modelActive, useCases = [WORKFLOW] }: Seeds = {}): string {
  const session = createDevSession(null)
  const scope = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', scope], me)
  queryClient.setQueryData(['home', scope], home)
  queryClient.setQueryData(['model-settings', scope], model)
  queryClient.setQueryData(['use-cases', scope], useCases)
  queryClient.setQueryData(['use-case', scope, WORKFLOW.use_case_id], WORKFLOW)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const page = (path: string, seeds?: Seeds) => draw(<App now={() => NOW} />, path, seeds)
const ids = (me: Me) => stepsFor(me).map((step) => step.id)
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()

describe('who gets which steps', () => {
  it('gives each role its own short tour', () => {
    expect(ids(CAROL)).toEqual(['describe', 'needs-you', 'open-workflow', 'history', 'what-it-can-do'])
    expect(ids(BOB)).toEqual(['needs-you', 'read-approval', 'teams', 'open-workflow', 'history'])
    expect(ids({ ...ERIN, can_act_as: true })).toEqual(['needs-you', 'settings', 'people', 'advanced', 'act-as'])
  })

  it('gives a person with two roles both tours, with no step twice', () => {
    const both = ids({ ...ALICE, roles: ['operator', 'approver'] })
    expect(both).toEqual(['describe', 'needs-you', 'read-approval', 'teams', 'open-workflow', 'history', 'what-it-can-do'])
    expect(new Set(both).size).toBe(both.length)
    expect(new Set(ids(ALICE))).toEqual(new Set([...ids(CAROL), ...ids({ ...ERIN, can_act_as: true })]))
  })

  it('shows Act as only where the platform offers it, and not while already acting as someone', () => {
    expect(ids(ERIN)).not.toContain('act-as')
    expect(ids({ ...ALICE, real_person: { id: 'dan', display: 'Dan' } })).not.toContain('act-as')
  })

  it('has nothing for someone with no role, or not on the People list', () => {
    expect(ids({ ...CAROL, roles: [] })).toEqual([])
    expect(ids({ ...CAROL, on_list: false })).toEqual([])
  })

  it('offers the tour to exactly the people it has steps for', () => {
    const people: readonly Me[] = [CAROL, BOB, ERIN, ALICE, { ...CAROL, roles: [] }, { ...CAROL, on_list: false }]
    for (const person of people) expect(hasTour(person)).toBe(ids(person).length > 0)
  })
})

describe('the step table', () => {
  it('names each step once, and never asks anyone to send, approve, delete or change something', () => {
    expect(new Set(STEPS.map((step) => step.id)).size).toBe(STEPS.length)
    const asks = STEPS.flatMap((step) => step.looks.map((look) => look.say)).flatMap((say) => say.match(/\b(?:Press|Open|Type|Try)\b[^.]*/g) ?? [])
    expect(asks.length).toBeGreaterThan(STEPS.length)
    for (const ask of asks) expect(ask).not.toMatch(/\b(Send|Approve|Decline|Deploy|Delete|Discard|Save|Add|Retry|Run now|Pause|Change)\b/)
  })

  /** Where each place is drawn, by the app's own components. A place that is renamed or removed there fails here. */
  const DRAWN: Record<TourPlace, () => [html: string, drawnAs: RegExp]> = {
    home: () => [page('/'), /data-tour="home"/],
    'planner-box': () => [page('/'), /data-tour="planner-box"[^>]*>[\s\S]*?<textarea/],
    'needs-you': () => [page('/'), /data-tour="needs-you"[^>]*>[\s\S]*?<a [^>]*href=/],
    'needs-deploy': () => [page('/', { me: BOB, home: bobHome as HomeOut }), /data-home-item="[^"]*" data-kind="deploy"[^>]*><a [^>]*href="\/deploy-approvals\//],
    'rail-home': () => [page('/'), /<a [^>]*data-tour="rail-home"[^>]*href="\/"/],
    'rail-workflows': () => [page('/'), /<a [^>]*data-tour="rail-workflows"[^>]*href="\/workflows"/],
    'rail-settings': () => [page('/'), /<a [^>]*data-tour="rail-settings"[^>]*href="\/settings"/],
    teams: () => [page('/'), /<button [^>]*data-tour="teams"/],
    help: () => [page('/'), /<button [^>]*data-tour="help"[^>]*>[\s\S]*?Help and tour<\/span><\/button>/],
    menu: () => [draw(<Header drawer canCollapse={false} collapsed={false} onCollapse={() => undefined} onMenu={() => undefined} />, '/'), /<button [^>]*aria-label="Open the menu"[^>]*data-tour="menu"/],
    'person-menu': () => [page('/'), /<button [^>]*aria-haspopup="menu"[^>]*data-tour="person-menu"|<button [^>]*data-tour="person-menu"[^>]*aria-haspopup="menu"/],
    'what-it-can-do': () => [renderToStaticMarkup(<PersonMenu id="m" person={CAROL} people={null} failed={false} onActAs={() => undefined} onWhatItCanDo={() => undefined} onSignOut={null} />), /<button [^>]*data-tour="what-it-can-do"[^>]*>What it can do/],
    workflows: () => [page('/workflows'), /data-tour="workflows"/],
    'workflow-row': () => [page('/workflows'), /<li [^>]*data-tour="workflow-row"[^>]*><a /],
    'workflow-history': () => [page(`/workflows/${WORKFLOW.use_case_id}`), /<div[^>]*data-tour="workflow-history"[^>]*><div[^>]*aria-label="Workflow sections"[^>]*><button[^>]*aria-pressed="true">Overview/],
    'approval-details': () => [draw(<DeployApproval view={approvalOfBob as DeployApprovalView} />, '/'), /data-details="true"[^>]*><details[^>]*><summary[^>]*>Details/],
    'settings-people': () => [draw(<SettingsTabs />, '/settings'), /aria-label="Settings sections"><button[^>]*>Connections[\s\S]*?<\/button><button[^>]*>People/],
    'settings-advanced': () => [draw(<SettingsTabs />, '/settings'), /aria-label="Settings sections">[\s\S]*<button[^>]*data-tab="advanced"[^>]*>Advanced/],
  }

  it.each(Object.keys(PLACES) as TourPlace[])('points at something the app draws: %s', (place) => {
    const [html, drawnAs] = DRAWN[place]()
    expect(html).toMatch(drawnAs)
  })

  it('marks Approve and deploy and Decline, so the card can keep clear of them', () => {
    expect(draw(<DeployApproval view={approvalOfBob as DeployApprovalView} />, '/')).toMatch(/data-tour="decision"[^>]*>[\s\S]*?Approve and deploy[\s\S]*?Decline/)
  })

  it('points only at places the table of places holds', () => {
    for (const step of STEPS) for (const look of step.looks) expect(PLACES).toHaveProperty(look.place)
  })
})

describe('what a step says', () => {
  const step = (id: string) => STEPS.find((one) => one.id === id)!
  const on = (html: string) => (place: TourPlace) => html.includes(`data-tour="${place}"`) || (place === 'needs-deploy' && /data-kind="deploy"/.test(html))
  const said = (id: string, html: string, pathname = '/') => lookOf(step(id), on(html), pathname)

  it('points at the thing itself when it is on the page', () => {
    expect(said('describe', page('/'))).toMatchObject({ place: 'planner-box', why: 'What you type is sent only when you press Enter or Send. You don’t need to send it.' })
    expect(said('open-workflow', page('/workflows'), '/workflows')).toMatchObject({ place: 'workflow-row' })
  })

  it('points at the way there from another page', () => {
    expect(said('needs-you', page('/workflows'), '/workflows')).toEqual({ place: 'rail-home', say: 'Press Home in the menu.', why: null, itself: false })
    expect(said('history', page('/workflows'), '/workflows')).toMatchObject({ place: 'workflow-row', say: 'Open a workflow first.' })
    expect(said('history', page('/'))).toMatchObject({ place: 'rail-workflows' })
  })

  it('says in plain words that there is nothing to point at: no need, no deploy, no workflow, no AI model', () => {
    const quiet = { me: BOB, home: dayOne as HomeOut }
    expect(said('needs-you', page('/', quiet))).toMatchObject({ place: null, say: expect.stringContaining('Nothing needs you right now.') as string })
    expect(said('read-approval', page('/', quiet))).toMatchObject({ place: null, say: expect.stringContaining('Nothing waits to go live right now.') as string })
    expect(said('read-approval', page('/', { me: BOB, home: bobHome as HomeOut }))).toMatchObject({ place: 'needs-deploy' })
    const none = page('/workflows', { useCases: [] })
    expect(said('open-workflow', none, '/workflows')).toMatchObject({ place: null, say: expect.stringContaining('There is no workflow to open yet.') as string })
    expect(said('history', none, '/workflows')).toMatchObject({ place: null, say: expect.stringContaining('There is no workflow to open yet') as string })
    expect(said('describe', page('/', { me: CAROL, model: modelEmpty }))).toMatchObject({ place: null, say: expect.stringContaining('no AI model is connected') as string })
  })

  it('never sends someone to the page they are on, so a page that isn’t drawn yet is not a way to itself', () => {
    const railOnly = (place: TourPlace) => place.startsWith('rail-')
    expect(lookOf(step('needs-you'), railOnly, '/')).toEqual({ place: null, say: NOT_HERE, why: null, itself: false })
    expect(lookOf(step('settings'), railOnly, '/settings')).toMatchObject({ place: 'rail-settings', itself: true })
  })
})

describe('how far a person got', () => {
  const steps = stepsFor(CAROL)
  const go = (from: TourProgress, ...actions: Parameters<typeof moveTour>[1][]) => actions.reduce((now, action) => moveTour(now, action, steps), from)

  it('moves on when a step is done or skipped, and is over after the last', () => {
    let now = go(FRESH, { type: 'open' })
    expect(stepNow(steps, now)?.id).toBe('describe')
    now = go(now, { type: 'pass', id: 'describe', how: 'done' }, { type: 'pass', id: 'needs-you', how: 'skipped' })
    expect(stepNow(steps, now)?.id).toBe('open-workflow')
    expect(now.passed).toEqual({ describe: 'done', 'needs-you': 'skipped' })
    for (const step of steps) now = go(now, { type: 'pass', id: step.id, how: 'done' })
    expect(stepNow(steps, now)).toBeNull()
  })

  it('keeps the place on Leave the tour, and Help and tour goes on from it', () => {
    const left = go(FRESH, { type: 'open' }, { type: 'pass', id: 'describe', how: 'done' }, { type: 'leave' })
    expect(left.open).toBe(false)
    const back = go(left, { type: 'open' })
    expect(back.open).toBe(true)
    expect(stepNow(steps, back)?.id).toBe('needs-you')
  })

  it('starts from the first step on Start again, and when it is opened after the last step', () => {
    const done = steps.reduce((now, step) => go(now, { type: 'pass', id: step.id, how: 'done' }), go(FRESH, { type: 'open' }))
    expect(go(done, { type: 'again' })).toEqual({ open: true, passed: {} })
    expect(go(done, { type: 'leave' }, { type: 'open' })).toEqual({ open: true, passed: {} })
  })

  it('keeps a step done when another tab skips it afterwards', () => {
    const done = go(FRESH, { type: 'open' }, { type: 'pass', id: 'describe', how: 'done' })
    expect(go(done, { type: 'pass', id: 'describe', how: 'skipped' }).passed).toEqual({ describe: 'done' })
  })

  it('reads back what it kept, and starts afresh from anything else', () => {
    const kept: TourProgress = { open: true, passed: { describe: 'done', gone: 'skipped' } }
    expect(parseTour(JSON.stringify(kept))).toEqual(kept)
    expect(stepNow(steps, kept)?.id).toBe('needs-you')
    for (const bad of [null, '', '{', '3', 'null', '{"open":1}', '{"open":true,"passed":{"describe":"maybe"}}']) expect(parseTour(bad)).toEqual(FRESH)
  })
})

describe('where the card sits', () => {
  const box = (left: number, top: number, width: number, height: number) => ({ left, top, width, height })
  const wide = { width: 1440, height: 900, left: 92, top: 0, foot: 0 }
  const zoomed = { width: 640, height: 360, left: 0, top: 56, foot: 0 }
  const sizes = { whole: { width: 340, height: 200 }, line: { width: 200, height: 47 } }
  const spot = (view: typeof wide, around: Partial<Around>, now: Parameters<typeof spotFor>[0] = 'bottom-right') => spotFor(now, sizes, view, { clear: [], target: null, focused: null, ...around })

  it('is docked bottom right, and moves only when it would cover what the step points at', () => {
    expect(spot(wide, {})).toEqual({ corner: 'bottom-right', folded: false })
    expect(spot(wide, { target: box(300, 200, 600, 80) })).toEqual({ corner: 'bottom-right', folded: false })
    expect(spot(wide, { target: box(1200, 760, 100, 40) })).toEqual({ corner: 'bottom-left', folded: false })
    expect(spot(wide, { target: box(110, 700, 1300, 60) })).toEqual({ corner: 'top-right', folded: false })
  })

  it('stays where it moved to while that corner is clear, so it never jumps back and forth', () => {
    expect(spot(wide, { target: box(300, 200, 600, 80) }, 'bottom-left')).toEqual({ corner: 'bottom-left', folded: false })
  })

  it('never sits on a decision or an open menu, even when that means covering part of a big target', () => {
    const narrow = { ...wide, width: 700, left: 0, top: 60 }
    expect(spot(narrow, { clear: [box(40, 640, 620, 90)], target: box(0, 60, 700, 840) })).toEqual({ corner: 'top-right', folded: false })
  })

  it('keeps a little away from a decision, so it never touches the ring the keyboard draws round it', () => {
    expect(spot(wide, { clear: [box(1000, 640, 300, 44)] })).toEqual({ corner: 'bottom-left', folded: false })
  })

  it('folds to its line where no corner has room for all of it, and where it would hide what the step points at', () => {
    expect(spot(zoomed, { clear: [box(20, 180, 600, 44)] })).toEqual({ corner: 'bottom-right', folded: true })
    expect(spot(zoomed, { clear: [box(20, 280, 600, 44)], target: box(300, 120, 60, 44) })).toEqual({ corner: 'top-right', folded: true })
    expect(spot({ ...zoomed, foot: 110 }, {})).toEqual({ corner: 'bottom-right', folded: true })
  })

  it('goes out of sight when an open menu leaves no room even for the line', () => {
    expect(spot({ ...zoomed, width: 360 }, { clear: [box(30, 56, 320, 600)] })).toBeNull()
  })
})

describe('the card', () => {
  const steps = stepsFor(CAROL)
  const card = (props: Partial<Parameters<typeof TourCard>[0]> = {}) =>
    renderToStaticMarkup(<TourCard steps={steps} progress={{ open: true, passed: { describe: 'done' } }} look={{ place: 'rail-home', say: 'Press Home in the menu.', why: null, itself: false }} ticked={false} onSkip={() => undefined} onLeave={() => undefined} onAgain={() => undefined} {...props} />)

  /** Show less and Show more are always drawn, and seen only where the card has no room, which the browser test covers. */
  const shown = (html: string) => text(html).replace(/ Show less Show more$/, '')

  it('says which step it is and what to do, and always has Skip this step, Leave the tour and Start again', () => {
    const html = card()
    expect(shown(html)).toBe('Step 2 of 5 See what needs you Press Home in the menu. Skip this step Leave the tour Start again')
    expect(text(html)).not.toContain('Next')
  })

  it('is a named region that announces each step, and can take focus', () => {
    const html = card()
    expect(html).toMatch(/<section[^>]*tabindex="-1"[^>]*aria-labelledby="([^"]+)"[^>]*>/)
    expect(html).toMatch(/aria-live="polite" aria-atomic="true"/)
  })

  it('says Done once the person has done it', () => {
    expect(text(card({ ticked: true }))).toContain('See what needs you Done Skip this step')
  })

  it('ends by saying what was done and what was skipped, and how to open it again', () => {
    const passed = Object.fromEntries(steps.map((step) => [step.id, 'done'] as const))
    expect(shown(card({ progress: { open: true, passed } }))).toBe('Help and tour That’s the tour You did all 5 steps. To open it again, press Help and tour, at the foot of the menu. Leave the tour Start again')
    expect(text(card({ progress: { open: true, passed: { ...passed, describe: 'skipped' } } }))).toContain('You did 4 steps and skipped 1.')
  })
})
