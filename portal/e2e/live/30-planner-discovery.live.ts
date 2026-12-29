import path from 'node:path'
import type { Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { connectMockModel } from './support/settings'
import { expect, test } from './support/test'
import { OUT, shot } from './support/ui'

const composer = (page: Page) => page.getByLabel('Ask, or describe a task')
const create = (page: Page) => page.getByRole('button', { name: 'Create draft', exact: true })
const answer = '/api/v1/planner/answer'
const drafts = '/api/v1/planner/drafts'

interface Plan {
  answer: 'discovery'
  plan_id: string
  review_id: string | null
  revision: number
  field: string | null
  question: string | null
  message: string
  similar?: { name: string; use_case_id: string }
  facts: { field: string; value: string }[]
  day: string | null
  at: string | null
  schedule_preview?: { day: string; at: string }
}

async function turn(page: Page, send: () => Promise<unknown>): Promise<Plan> {
  const [reply] = await Promise.all([
    page.waitForResponse(response => new URL(response.url()).pathname === answer),
    send(),
  ])
  expect(reply.status()).toBe(200)
  const plan = await reply.json() as Plan
  expect(plan.answer, JSON.stringify(plan)).toBe('discovery')
  if (plan.question) await expect(page.getByText(plan.question, { exact: true }).last()).toBeVisible()
  return plan
}

async function say(page: Page, text: string): Promise<Plan> {
  return turn(page, async () => {
    await composer(page).fill(text)
    await composer(page).press('Enter')
  })
}

test.beforeEach(async ({ page, baseURL }) => {
  await connectMockModel(String(baseURL))
  await page.addInitScript(() => window.localStorage.setItem('portal.dev-user', 'carol'))
  await page.goto('/')
  await expect(composer(page)).toBeVisible()
})

test('a correction retires the review and a lost response recovers one inactive draft', async ({ page, backend }, info) => {
  const before = await backend.workflowIds()
  const tickets = await backend.tickets()
  const messages = await backend.teamsMessages()
  const writes: string[] = []
  page.on('request', request => {
    const path = new URL(request.url()).pathname
    if (request.method() !== 'GET' && path.startsWith('/api/')) writes.push(path)
  })
  const goal = await say(page, 'Check Kubernetes releases.')
  expect(goal.field).toBe('outcome')
  expect(goal.review_id).toBeNull()
  await page.getByRole('button', { name: 'Why ask?' }).click()
  await shot(page, info, 'discovery-question')
  const ambiguous = await say(page, 'Create a Jira ticket in MOCK after approval every weekday at 9.')
  expect(ambiguous.field).toBe('half')
  expect(ambiguous.at).toBeNull()
  const first = await say(page, '9 am')
  expect(first.review_id).toBeTruthy()
  expect(first.at).toBe('09:00')
  await expect(create(page)).toBeEnabled()
  const changed = await say(page, 'Every Monday instead.')
  expect(changed).toMatchObject({ plan_id: goal.plan_id, day: 'monday', at: '09:00' })
  expect(changed.review_id).not.toBe(first.review_id)
  expect(changed.facts.some(row => row.value.includes('kubernetes/kubernetes'))).toBeTruthy()
  const yes = await say(page, 'Yes, go ahead.')
  expect(yes.review_id).toBe(changed.review_id)
  expect(await backend.workflowIds()).toEqual(before)
  expect(writes.filter(path => path !== answer)).toEqual([])
  await expect(create(page)).toBeEnabled()
  await composer(page).fill('Wait, change that')
  await expect(create(page)).toBeDisabled()
  await composer(page).fill('')
  await expect(create(page)).toBeEnabled()
  await shot(page, info, 'discovery-review')
  await expectAccessible(page, path.join(OUT, 'axe'), 'discovery-review')

  const submitted: { key: string | undefined; body: unknown }[] = []
  await page.route('**' + drafts, async route => {
    const request = route.request()
    submitted.push({ key: request.headers()['idempotency-key'], body: request.postDataJSON() })
    if (submitted.length !== 1) return route.continue()
    // Commit at the real server, then lose just the response on its way to the browser.
    const lost = await route.fetch()
    expect(lost.status()).toBe(200)
    return route.abort('failed')
  })
  await create(page).click()
  const recover = page.getByRole('button', { name: 'Check draft status' })
  await expect(recover).toBeVisible()
  await page.reload()
  await expect(recover).toBeVisible()
  // The API tests exercise the stop switch. Replay its disabled /me response here
  // without taking the practice stack away from other browser cases.
  await page.route('**/api/v1/me', async route => {
    const response = await route.fetch()
    const me = await response.json() as Record<string, unknown>
    await route.fulfill({ response, json: { ...me, planner_discovery: false } })
  })
  await page.reload()
  await expect(recover).toBeVisible()
  await expect(create(page)).toHaveCount(0)
  expect(submitted).toHaveLength(1)
  await recover.click()
  await expect(page.getByRole('link', { name: 'Open draft' })).toBeVisible()
  expect(submitted).toHaveLength(2)
  expect(submitted[0]?.key).toBeTruthy()
  expect(submitted[1]).toEqual(submitted[0])
  expect(submitted[0]?.body).toMatchObject({ plan_id: goal.plan_id, review_id: changed.review_id })
  const ids = [...(await backend.workflowIds()) ?? []].filter(id => !before?.has(id))
  expect(ids).toHaveLength(1)
  const workflow = await backend.get('carol', '/api/v1/use-cases/' + ids[0])
  expect(workflow).toMatchObject({ state: 'draft', schedule: { day: 'monday', at: '09:00' }, next_run_at: null })
  expect(await backend.tickets()).toEqual(tickets)
  expect(await backend.teamsMessages()).toEqual(messages)
  await shot(page, info, 'discovery-recovered')
})

test('the optional helpers keep unsent words, keyboard focus and a narrow review', async ({ page, backend }, info) => {
  const before = await backend.workflowIds()
  const project = await say(page, 'Watch Kubernetes releases. Open a Jira ticket. Ask an Approver before creating it.')
  expect(project.field).toBe('project')
  const find = page.getByRole('button', { name: 'Find project' })
  await composer(page).fill('Please also check the time.')
  await find.click()
  const picker = page.getByRole('dialog', { name: 'Find a Jira project' })
  await expect(picker).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(composer(page)).toBeFocused()
  await expect(composer(page)).toHaveValue('Please also check the time.')
  await composer(page).fill('')
  await find.click()
  const when = await turn(page, () => picker.getByRole('button', { name: /MOCK/ }).click())
  expect(when.field).toBe('schedule')
  await page.getByRole('button', { name: 'Set schedule' }).click()
  const schedule = page.getByRole('dialog', { name: 'Set schedule' })
  await schedule.getByRole('combobox').selectOption('weekdays')
  const time = schedule.locator('input[type="time"]')
  await expect(time).toHaveValue('')
  await time.fill('09:00')
  const plan = await turn(page, () => schedule.getByRole('button', { name: 'Use schedule' }).click())
  expect(plan).toMatchObject({ day: 'weekdays', at: '09:00', question: null })
  await expect(create(page)).toBeEnabled()
  const requests: string[] = []
  page.on('request', req => {
    if (req.method() === 'POST' && [answer, drafts].includes(new URL(req.url()).pathname)) requests.push(req.url())
  })
  await page.reload()
  const resume = page.getByRole('button', { name: 'Resume planning' })
  await expect(resume).toBeVisible()
  expect(requests).toHaveLength(0)
  const resumed = await turn(page, () => resume.click())
  expect(resumed).toMatchObject({ plan_id: plan.plan_id, review_id: plan.review_id, revision: plan.revision })
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.getByRole('heading', { name: 'Review your plan' })).toBeVisible()
  await expect(create(page)).toBeEnabled()
  await expect(create(page)).toBeInViewport({ ratio: 1 })
  await expectAccessible(page, path.join(OUT, 'axe'), 'discovery-narrow')
  await shot(page, info, 'discovery-narrow')
  await page.getByRole('button', { name: 'Change in chat' }).click()
  await expect(composer(page)).toBeFocused()
  await expect(page.locator('body')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  expect(await backend.workflowIds()).toEqual(before)
})

test('one answer can resolve both approval and timing after a conversational opening', async ({ page, backend }, info) => {
  const before = await backend.workflowIds()
  const goal = await say(page, 'Can you help me set up a workflow to monitor Kubernetes releases?')
  expect(goal.field).toBe('outcome')
  const ticket = await say(page, 'I’d like a ticket in the MOCK project.')
  expect(ticket.field).toBe('approval')
  expect(ticket.review_id).toBeNull()
  const review = await say(page, 'Yes please, and run it every weekday at 9 am.')
  expect(review).toMatchObject({ plan_id: goal.plan_id, day: 'weekdays', at: '09:00' })
  expect(review.facts.some(f => f.field === 'approval' && f.value.includes('Teams'))).toBeTruthy()
  expect(review.facts.some(f => f.field === 'project' && f.value.includes('MOCK'))).toBeTruthy()
  await expect(create(page)).toBeEnabled()
  const changed = await say(page, 'Change it to Friday at the same time.')
  expect(changed).toMatchObject({ plan_id: goal.plan_id, day: 'friday', at: '09:00' })
  expect(changed.review_id).not.toBe(review.review_id)
  expect(changed.facts.some(f => f.field === 'approval' && f.value.includes('Teams'))).toBeTruthy()
  await expect(create(page)).toBeEnabled()
  await shot(page, info, 'discovery-combined-answer')
  expect(await backend.workflowIds()).toEqual(before)
})

test('a polite request, a recap and a manual correction keep the same Jira decision', async ({ page, backend }, info) => {
  const before = await backend.workflowIds()
  const goal = await say(page, 'Can you monitor Kubernetes releases?')
  expect(goal.field).toBe('outcome')
  const ticket = await say(page, 'Can you open a ticket for me in MOCK?')
  expect(ticket.field).toBe('approval')
  const when = await say(page, 'Yes please.')
  expect(when.field).toBe('schedule')
  const ready = await say(page, 'Weekdays at 9 am.')
  expect(ready.review_id).toBeTruthy()
  const recap = await say(page, 'Can you explain what this workflow does?')
  expect(recap.review_id).toBe(ready.review_id)
  expect(recap.message).toContain('kubernetes/kubernetes')
  expect(recap.message).toContain('09:00')
  const manual = await say(page, 'No, make it manual.')
  expect(manual).toMatchObject({ day: 'manual', at: null, field: null })
  expect(manual.review_id).toBeTruthy()
  expect(manual.review_id).not.toBe(ready.review_id)
  expect(manual.facts.some(fact => fact.field === 'approval' && fact.value.includes('Teams'))).toBe(true)
  if (manual.similar) {
    const existing = page.getByRole('link', { name: manual.similar.name, exact: true })
    await expect(existing).toHaveAttribute('href', '/workflows/' + manual.similar.use_case_id)
    await expect(page.getByText(/creating a separate draft/)).toBeVisible()
  }
  await expect(create(page)).toBeEnabled()
  await shot(page, info, 'discovery-manual')
  expect(await backend.workflowIds()).toEqual(before)
})

test('only a deliberate notice exception permits review, and a correction clears it', async ({ page, backend }, info) => {
  const before = await backend.workflowIds()
  const goal = await say(page, 'Check Kubernetes releases every weekday at 9 am. Create a Jira ticket in MOCK after approval. No Teams posts.')
  expect(goal.field).toBe('notice')
  const checkbox = page.getByRole('checkbox', { name: /Allow only the approval notice/ })
  await expect(checkbox).not.toBeChecked()
  expect((await say(page, 'Yes.')).review_id).toBeNull()
  await shot(page, info, 'discovery-notice')
  const reviewed = await turn(page, () => checkbox.check())
  expect(reviewed.review_id).toBeTruthy()
  await expect(create(page)).toBeEnabled()
  const corrected = await say(page, 'Make that Mondays instead.')
  expect(corrected).toMatchObject({ review_id: null, field: 'notice', day: 'monday' })
  await expect(checkbox).not.toBeChecked()
  await expect(create(page)).toHaveCount(0)
  expect(await backend.workflowIds()).toEqual(before)
})

test('a timing preview keeps the review, an actual correction retires its notice exception', async ({ page, backend }, info) => {
  const before = await backend.workflowIds()
  const tickets = await backend.tickets()
  const messages = await backend.teamsMessages()
  const plan = await say(page, 'Check Kubernetes releases every Monday at 9 am. Create a Jira ticket in MOCK after approval. No Teams posts.')
  expect(plan).toMatchObject({ field: 'notice', day: 'monday', at: '09:00' })
  const checkbox = page.getByRole('checkbox', { name: /Allow only the approval notice/ })
  const notice = await say(page, 'Will you post to Teams?')
  expect(notice).toMatchObject({ revision: plan.revision, review_id: null, field: 'notice' })
  expect(notice.message).toContain('Teams notice')
  await expect(checkbox).not.toBeChecked()
  const reviewed = await turn(page, () => checkbox.check())
  expect(reviewed.review_id).toBeTruthy()
  for (const [question, expected] of [
    ['What if we moved that an hour later?', '10:00'],
    ['Three minutes earlier.', 'five-minute interval'],
    ['Friday instead of Tuesday.', 'doesn’t match'],
    ['Remind me what we decided.', '09:00'],
  ] as const) {
    const answer = await say(page, question)
    expect(answer).toMatchObject({ plan_id: reviewed.plan_id, review_id: reviewed.review_id, revision: reviewed.revision, day: 'monday', at: '09:00' })
    expect(answer.message).toContain(expected)
    await expect(page.getByText(answer.message, { exact: true }).last()).toBeVisible()
    await expect(create(page)).toBeEnabled()
  }
  const friday = await say(page, 'Friday, not Monday.')
  expect(friday).toMatchObject({ review_id: null, revision: reviewed.revision + 1, day: 'friday', at: '09:00', field: 'notice' })
  await expect(checkbox).not.toBeChecked()
  const earlier = await say(page, 'Move it 15 minutes earlier.')
  expect(earlier).toMatchObject({ review_id: null, day: 'friday', at: '08:45', field: 'notice' })
  const monday = await say(page, 'No, Mondays. Keep everything else.')
  expect(monday).toMatchObject({ review_id: null, day: 'monday', at: '08:45', field: 'notice' })
  await expect(checkbox).not.toBeChecked()
  await expect(create(page)).toHaveCount(0)
  await shot(page, info, 'reviewed-correction')
  expect(await backend.workflowIds()).toEqual(before)
  expect(await backend.tickets()).toEqual(tickets)
  expect(await backend.teamsMessages()).toEqual(messages)
})

test('only the latest schedule preview can be picked, and a lost answer retries the same choice', async ({ page, backend }, info) => {
  const before = await backend.workflowIds()
  const tickets = await backend.tickets()
  const messages = await backend.teamsMessages()
  await say(page, 'Check Kubernetes releases every Monday at 9 am. Create a Jira ticket in MOCK after approval. No Teams posts.')
  const checkbox = page.getByRole('checkbox', { name: /Allow only the approval notice/ })
  const review = await turn(page, () => checkbox.check())
  const first = await say(page, 'What if we moved it an hour later?')
  expect(first.schedule_preview).toEqual({ day: 'monday', at: '10:00' })
  const old = page.getByRole('button', { name: 'Use every Monday at 10:00' })
  await expect(old).toBeVisible()
  const next = await say(page, 'Could it run fifteen minutes earlier?')
  expect(next.schedule_preview).toEqual({ day: 'monday', at: '08:45' })
  expect(next.message.match(/08:45/g)).toHaveLength(1)
  expect(next.message).toContain('09:00')
  expect(next).toMatchObject({ revision: review.revision, review_id: review.review_id, at: '09:00' })
  await expect(old).toHaveCount(0)
  const choice = page.getByRole('button', { name: 'Use every Monday at 08:45' })
  await expect(choice).toBeVisible()
  await shot(page, info, 'review-schedule-choice')
  await expectAccessible(page, path.join(OUT, 'axe'), 'review-schedule-choice')

  const sent: { key: string | undefined; body: unknown }[] = []
  await page.route('**' + answer, async route => {
    const request = route.request()
    sent.push({ key: request.headers()['idempotency-key'], body: request.postDataJSON() })
    if (sent.length !== 1) return route.continue()
    const lost = await route.fetch()
    expect(lost.status()).toBe(200)
    return route.abort('failed')
  })
  await composer(page).fill('Use that schedule.')
  await composer(page).press('Enter')
  await expect(page.getByRole('alert')).toHaveText('I couldn’t confirm that reply. Send it again to check.')
  await expect(composer(page)).toHaveValue('Use that schedule.')
  await expect(create(page)).toBeDisabled()
  const picked = await turn(page, () => composer(page).press('Enter'))
  expect(sent).toHaveLength(2)
  expect(sent[0]?.key).toBeTruthy()
  expect(sent[0]).toEqual(sent[1])
  expect(sent[0]?.body).toMatchObject({
    text: 'Every Monday at 08:45',
    discovery: { action: 'schedule', plan_id: review.plan_id, revision: review.revision },
  })
  const typed = page.getByRole('list', { name: 'Conversation with the Planner' })
    .getByRole('listitem').filter({ hasText: /^You:\s*Use that schedule\.$/ })
  await expect(typed).toBeVisible()
  expect(picked).toMatchObject({ day: 'monday', at: '08:45', revision: review.revision + 1, review_id: null, field: 'notice' })
  expect(picked.message).toContain('Monday at 08:45')
  expect(picked.message).not.toContain('09:00')
  expect(picked.schedule_preview).toBeUndefined()
  await expect(choice).toHaveCount(0)
  await expect(checkbox).not.toBeChecked()

  const later = await say(page, 'What if we changed Monday to Friday?')
  expect(later.schedule_preview).toEqual({ day: 'friday', at: '08:45' })
  const button = page.getByRole('button', { name: 'Use every Friday at 08:45' })
  const friday = await turn(page, () => button.click())
  expect(friday).toMatchObject({ day: 'friday', at: '08:45', revision: picked.revision + 1, field: 'notice' })
  await expect(button).toHaveCount(0)
  const vague = await say(page, 'Use that time.')
  expect(vague).toMatchObject({ revision: friday.revision, day: 'friday', at: '08:45', field: 'notice' })
  expect(vague.message).toContain('day and time')
  await expect(checkbox).not.toBeChecked()
  await expect(create(page)).toHaveCount(0)
  expect(await backend.workflowIds()).toEqual(before)
  expect(await backend.tickets()).toEqual(tickets)
  expect(await backend.teamsMessages()).toEqual(messages)
})

test('resuming shows the saved time and restrictions before asking about a notice', async ({ page, backend }, info) => {
  const before = await backend.workflowIds()
  const tickets = await backend.tickets()
  const messages = await backend.teamsMessages()
  const first = await say(page, 'Check Kubernetes releases every Monday at 9 am. Create a Jira ticket in MOCK after approval. No Teams posts.')
  const offer = await say(page, 'Can we run this on Friday instead of Monday?')
  expect(offer.schedule_preview).toEqual({ day: 'friday', at: '09:00' })
  const requests: string[] = []
  page.on('request', req => {
    if (req.method() === 'POST' && [answer, drafts].includes(new URL(req.url()).pathname)) requests.push(req.url())
  })
  await page.reload()
  const resume = page.getByRole('button', { name: 'Resume planning' })
  await expect(resume).toBeVisible()
  expect(requests).toHaveLength(0)
  const resumed = await turn(page, () => resume.click())
  expect(resumed).toMatchObject({
    plan_id: first.plan_id, revision: first.revision, review_id: null,
    day: 'monday', at: '09:00', field: 'notice', question: first.question,
  })
  expect(resumed.schedule_preview).toBeUndefined()
  expect(resumed.message).toContain('Monday at 09:00')
  expect(resumed.message).toContain('MOCK')
  expect(resumed.message).toContain('No Teams posts')
  expect(resumed.message).not.toContain('Friday')
  await expect(page.getByText(resumed.message, { exact: true })).toBeVisible()
  await expect(page.getByRole('checkbox', { name: /Allow only the approval notice/ })).not.toBeChecked()
  await expect(create(page)).toHaveCount(0)
  await shot(page, info, 'resume-before-notice')
  expect(requests).toHaveLength(1)
  expect(await backend.workflowIds()).toEqual(before)
  expect(await backend.tickets()).toEqual(tickets)
  expect(await backend.teamsMessages()).toEqual(messages)
})

test('a filter stays open through a correction and a side question until explicitly removed', async ({ page, backend }, info) => {
  const before = await backend.workflowIds()
  const filtered = await say(page, 'Check only major Kubernetes releases daily at 9 am. Create a Jira ticket in MOCK after approval.')
  expect(filtered).toMatchObject({ field: 'filter', review_id: null, at: '09:00' })
  const changed = await say(page, 'Mondays instead.')
  expect(changed).toMatchObject({ field: 'filter', review_id: null, day: 'monday', at: '09:00' })
  await expect(create(page)).toHaveCount(0)
  const question = await say(page, 'Who approves?')
  expect(question.revision).toBe(changed.revision)
  await shot(page, info, 'discovery-filter')
  const review = await say(page, 'Use the latest release without a filter.')
  expect(review.review_id).toBeTruthy()
  expect(review).toMatchObject({ day: 'monday', at: '09:00', field: null })
  await expect(create(page)).toBeEnabled()
  expect(await backend.workflowIds()).toEqual(before)
})

test('a recurring Jira reminder goes to the drafter once after review, without searching for a release', async ({ page, backend }, info) => {
  const tickets = await backend.tickets()
  const notices = await backend.teamsMessages()
  const waiting = await say(page, 'Every Monday at 10 am, create a Jira reminder ticket in MOCK. Ask for approval first.')
  expect(waiting).toMatchObject({ field: 'title', review_id: null, day: 'monday', at: '10:00' })
  const review = await say(page, 'Call it “Weekly patch review”.')
  expect(review.review_id).toBeTruthy()
  expect(review.facts.some(row => row.field === 'source')).toBe(false)
  await expect(create(page)).toBeEnabled()
  await shot(page, info, 'discovery-reminder')
  const [response] = await Promise.all([
    page.waitForResponse(r => new URL(r.url()).pathname === drafts),
    create(page).click(),
  ])
  expect(response.status()).toBe(200)
  const started = await response.json() as { answer: string; drafted_id: string }
  expect(started.answer).toBe('draft_started')
  expect(started.drafted_id).toBeTruthy()
  const outcome = () => backend.get<{ state: string; said: string | null }>('carol', '/api/v1/drafted-workflows/' + started.drafted_id)
  await expect.poll(async () => (await outcome()).state, { timeout: 90_000 }).not.toBe('drafting')
  const made = await outcome()
  expect(made.state, made.said ?? 'The checked reminder becomes an inactive draft').toBe('draft')
  await expect(page.locator('[data-draft-pill]').last()).toHaveText('Draft')
  await shot(page, info, 'discovery-reminder-draft')
  expect(await backend.tickets()).toEqual(tickets)
  expect(await backend.teamsMessages()).toEqual(notices)
})
