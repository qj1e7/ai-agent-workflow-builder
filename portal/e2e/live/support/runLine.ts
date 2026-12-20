import type { Locator, Page } from '@playwright/test'
import { showHistory } from './ui'

/** The link a step is joined by, from the state it is in, as the run line draws it. The run page's Steps list draws cards, so its links are read from its states. */
const LINK_INTO: Readonly<Record<string, string>> = { todo: 'todo', now: 'flow', wait: 'wait', done: 'solid', err: 'stop', no: 'solid', skip: 'dead', notrun: 'todo' }

/**
 * Each link of the run line, in order: the state it draws, with "+" when it marches. The run page draws its steps as cards, so its
 * links are the states of every card after the first, read in the line's words. The side panel's small line sits in Run history, so this
 * opens the history first when there is one, and reads its links.
 */
export async function runLinks(scope: Page | Locator): Promise<string[]> {
  const cards = scope.locator('[data-run-steps] li[data-state]')
  if ((await cards.count()) > 0) {
    const steps = await cards.evaluateAll((items) => items.map((item) => [item.getAttribute('data-state') ?? '', item.hasAttribute('data-not-asked')] as const))
    return steps.slice(1).map(([state, notAsked]) => (notAsked ? 'solid' : (LINK_INTO[state] ?? state)))
  }
  await showHistory(scope)
  return scope
    .locator('ol[aria-label="Steps of this run"] [data-link]')
    .evaluateAll((links) => links.map((link) => `${link.getAttribute('data-link') ?? ''}${link.hasAttribute('data-march') ? '+' : ''}`))
}

/** The agent at each step of the run page's Steps list, in order: an empty word where a step names nobody. */
export function stepAgents(scope: Page | Locator): Promise<string[]> {
  return scope.locator('[data-run-steps] li[data-state]').evaluateAll((items) => items.map((item) => item.getAttribute('data-agent') ?? ''))
}

/** The hand-offs the run page's Steps list shows, in order, such as "Approver to Writer". */
export function handOffs(scope: Page | Locator): Promise<string[]> {
  return scope.locator('[data-run-steps] li[data-hand]').evaluateAll((items) => items.map((item) => item.getAttribute('data-hand') ?? ''))
}

interface Event {
  readonly seq: number
  readonly kind: string
}

/**
 * Shows a real run as it stood when its first agent started work: the page gets the run's events up to then, and the live
 * stream never answers, so nothing moves the run on.
 */
export async function holdRunAtWork(page: Page, runId: string): Promise<void> {
  await page.route(new RegExp(`/api/v1/runs/${runId}/events`), async (route) => {
    if ((route.request().headers()['accept'] ?? '').includes('text/event-stream')) return
    const response = await route.fetch()
    const body = (await response.json()) as { events: Event[] }
    const atWork = body.events.find((event) => event.kind === 'agent_step_started')?.seq ?? 0
    await route.fulfill({ response, json: { ...body, events: body.events.filter((event) => event.seq <= atWork) } })
  })
}

/** The CSS properties each running animation on the run line's links changes, and on the stage's tokens. The flow arrows change only transform. */
export function linkAnimations(page: Page): Promise<string[][]> {
  return page
    .locator('[data-link], [data-glow]')
    .evaluateAll((links) =>
      links.flatMap((link) =>
        link
          .getAnimations({ subtree: true })
          .filter((animation) => animation.playState === 'running')
          .map((animation) => [...new Set((animation.effect as KeyframeEffect).getKeyframes().flatMap((frame) => Object.keys(frame)))].filter((key) => !['offset', 'computedOffset', 'easing', 'composite'].includes(key))),
      ),
    )
}

/**
 * Starts counting each animation the page starts, by name, from the first paint. A hand-off is a token that rides for under a second
 * and then is gone, so a check that looks afterwards cannot tell it ran. Call this before `page.goto`.
 */
export async function watchGlows(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const started: string[] = []
    Object.assign(window, { animationsStarted: started })
    document.addEventListener('animationstart', (event) => started.push(event.animationName), true)
  })
}

/** How many hand-off tokens (the stage's `ride` animation, which the build names `_ride_` and a hash) the page has started since `watchGlows`. */
export function glowsStarted(page: Page): Promise<number> {
  return page.evaluate(() => ((window as unknown as { animationsStarted?: string[] }).animationsStarted ?? []).filter((name) => /(^|_)ride(_|$)/.test(name)).length)
}

/** The waiting gate's ring: whether its pulse runs now, or is paused (the tab is hidden or the stage is out of view). */
export function ringState(page: Page): Promise<string[]> {
  return page.evaluate(() =>
    document
      .getAnimations()
      .filter((animation) => (animation.effect as KeyframeEffect | null)?.target?.hasAttribute('data-ring') === true)
      .map((animation) => animation.playState),
  )
}
