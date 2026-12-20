import type { Page } from '@playwright/test'
import type { Backend } from './support/stack'
import { assertClean, watchPage } from '../support/test'
import { expectAccessible } from '../support/axe'
import { expect, test } from './support/test'
import { decline, devContext, expectReadOnly, OUT, pickFromMore, shot } from './support/ui'
import path from 'node:path'

const countLine = (page: Page) => page.locator('[data-count-line]')

/** A software's own page is its watchlist's workflow page, with ?software={id}. */
async function softwareId(backend: Backend, name: string): Promise<string> {
  const { watchlist } = await backend.get<{ watchlist: { software: { id: string; name: string }[] } }>('alice', '/api/v1/watchlist')
  return watchlist.software.find((item) => item.name === name)?.id ?? ''
}
async function watchlistId(backend: Backend): Promise<string> {
  const { watchlist } = await backend.get<{ watchlist: { use_case_id: string } }>('alice', '/api/v1/watchlist')
  return watchlist.use_case_id
}
const listRow = (page: Page, name: string) => page.locator('li[data-status]').filter({ hasText: name })

// A moved or missing repository stays in Operators' Needs you on Home, so these tests leave no software behind for the lanes after them.
test.afterEach(async ({ backend }) => {
  await backend.freshWatchlist('alice', [])
})

test('alice adds software by its name: Find it, a checked guess with where it came from, and the row starts at Not known', async ({ browser, backend }, info) => {
  await backend.freshWatchlist('alice', [])
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  const watch = watchPage(page)
  await page.goto('/software')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Software watchlist')
  await expect(page.getByRole('main'), 'the list and its schedule, with no Needs attention or How it’s checked').not.toContainText(/Needs attention|How it.s checked/)
  await expect(page.getByRole('heading', { level: 2 }).filter({ hasText: /Needs attention|How it.s checked/ })).toHaveCount(0)
  await shot(page, info, 'n21-03-name')

  await page.getByLabel('Software name').fill('  LangGraph ')
  await page.getByRole('button', { name: 'Find it' }).click()
  await expect(page.getByRole('heading', { name: 'Adding LangGraph' })).toBeFocused()
  const form = page.locator('form[aria-labelledby="sw-guess"]')
  await expect(form).toContainText('langchain-ai/langgraph')
  await expect(form).toContainText('From our list of known projects.')
  await expect(form).toContainText('Checked just now. The project is on GitHub and its newest release is 1.2.16.')
  await expect(form.getByLabel(/^Version we run/)).toHaveValue('')
  await expectAccessible(page, path.join(OUT, 'axe'), 'n21-software-guess')
  await shot(page, info, 'n21-03-guess')

  await page.getByRole('button', { name: 'Looks right, add it' }).click()
  const row = listRow(page, 'LangGraph')
  await expect(row).toContainText('Watching')
  await expect(row).toContainText('Added today')
  await expect(countLine(page), 'the count line counts the new row').toHaveText('1 watching')
  await expect(page.getByRole('status').filter({ hasText: 'Added LangGraph' })).toBeVisible()
  await shot(page, info, 'n21-03-added')

  await pickFromMore(page, 'Run now')
  await expect(page).toHaveURL(/\/runs\/[^/]+$/)
  const runId = page.url().split('/').at(-1) ?? ''
  await backend.waitForState(runId, ['succeeded'])
  await page.goto('/software')
  await expect(row).not.toContainText('Added today', { timeout: 30_000 })
  await expect(row).toContainText('Newest 1.2.16')
  await expect(row).toContainText('Watching')
  await expect(row).not.toContainText('Up to date')
  await expect(countLine(page), 'with no version to be up to date with, the count line never says up to date').toHaveText('1 watching')
  await row.getByRole('link').click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('LangGraph')
  await expect(page.getByRole('main')).toContainText(/You run\s*Not known/)
  await expect(page.getByRole('main')).toContainText('newer than 1.2.16, the newest the first check read')
  await expect(page.getByRole('main')).not.toContainText('Up to date')
  await shot(page, info, 'n21-03-checked')
  assertClean(watch)
  await context.close()
})

test('several matches: alice chooses between Terraform and OpenTofu, and is told when she has not chosen', async ({ browser, backend }, info) => {
  await backend.freshWatchlist('alice', [])
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  const watch = watchPage(page)
  await page.goto('/software')
  await page.getByLabel('Software name').fill('Terraform')
  await page.getByRole('button', { name: 'Find it' }).click()
  const form = page.locator('form[aria-labelledby="sw-guess"]')
  await expect(form.getByRole('group', { name: 'Which one do you mean?' })).toBeVisible()
  await expect(form.getByRole('radio')).toHaveCount(2)
  await expect(form.getByRole('radio', { checked: true })).toHaveCount(0)
  await shot(page, info, 'n21-03-choose')

  await form.getByRole('button', { name: 'Add Terraform' }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'Choose one project first' })).toBeVisible()
  await expect(page.locator('li[data-status]')).toHaveCount(0)

  await form.getByRole('radio', { name: /opentofu\/opentofu/ }).check()
  await form.getByRole('button', { name: 'Add Terraform' }).click()
  const row = listRow(page, 'Terraform')
  await expect(row).toBeVisible()
  await row.getByRole('link').click()
  await expect(page.getByRole('main')).toContainText('github.com/opentofu/opentofu')
  assertClean(watch)
  await context.close()
})

test('a name the list lacks says so plainly and falls back to the GitHub address, and a name of spaces is refused', async ({ browser, backend }, info) => {
  await backend.freshWatchlist('alice', [])
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  const watch = watchPage(page)
  await page.goto('/software')

  await page.getByLabel('Software name').fill('     ')
  await page.getByRole('button', { name: 'Find it' }).click()
  await expect(page.getByText('Give the software a name.')).toBeVisible()
  await expect(page.getByLabel('Software name')).toBeFocused()

  await page.getByLabel('Software name').fill('Zorblax')
  await page.getByRole('button', { name: 'Find it' }).click()
  await expect(page.getByRole('heading', { name: 'I couldn’t find “Zorblax”' })).toBeFocused()
  await expect(page.getByText(/I couldn.t find Zorblax on our list or by searching GitHub/), 'a name the list lacks is searched on GitHub first').toBeVisible()
  await shot(page, info, 'n21-03-not-known')
  await page.getByLabel('GitHub repository').fill('https://github.com/fastapi/fastapi')
  await page.getByLabel(/^Version we run/).fill('0.115.0')
  await page.getByRole('button', { name: 'Add Zorblax' }).click()
  const row = listRow(page, 'Zorblax')
  await expect(row).toContainText('Watching')
  await row.getByRole('link').click()
  await expect(page.getByRole('main')).toContainText('github.com/fastapi/fastapi')
  await expect(page.getByRole('main')).toContainText(/You run\s*0.115.0/)
  assertClean(watch)
  await context.close()
})

test('a project the watchlist already holds is named, and a prefixed tag such as n8n@2.4.2 counts as a release', async ({ browser, backend }) => {
  await backend.freshWatchlist('alice', [{ name: 'Our agents', repo: 'langchain-ai/langgraph', our_version: '1.2.14' }])
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  const watch = watchPage(page)
  await page.goto('/software')

  await page.getByLabel('Software name').fill('Our agents')
  await page.getByRole('button', { name: 'Find it' }).click()
  await expect(page.getByText('Our agents is already on the list.')).toBeVisible()

  await page.getByLabel('Software name').fill('LangGraph')
  await page.getByRole('button', { name: 'Find it' }).click()
  await expect(page.getByText('langchain-ai/langgraph is already on the list as Our agents.').first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Looks right, add it' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Add / })).toHaveCount(0)
  await page.getByRole('link', { name: 'Show it on the list' }).click()
  await expect(page).toHaveURL(/\?software=[^&]+$/)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Our agents')
  await page.goto('/software')

  await page.getByLabel('Software name').fill('n8n')
  await page.getByRole('button', { name: 'Find it' }).click()
  await expect(page.getByText('its newest release is n8n@2.4.2')).toBeVisible()
  assertClean(watch)
  await context.close()
})

test('a project that publishes no releases is not added: it says why and offers only Change and Start again', async ({ browser, backend }, info) => {
  await backend.freshWatchlist('alice', [])
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  const watch = watchPage(page)
  await page.goto('/software')
  await page.getByLabel('Software name').fill('Python')
  await page.getByRole('button', { name: 'Find it' }).click()
  const form = page.locator('form[aria-labelledby="sw-guess"]')
  await expect(form).toContainText('python/cpython doesn’t publish releases on GitHub, and it isn’t a Maven Central or npm package this check knows. It can’t be watched here.')
  await expect(form.getByRole('button')).toHaveText(['Change', 'Start again'])
  await expect(form.getByLabel(/^Version we run/)).toHaveCount(0)
  await shot(page, info, 'n21-03-no-releases')
  await form.getByRole('button', { name: 'Change' }).click()
  await expect(form.getByLabel('GitHub repository')).toHaveValue('')
  await expect(page.locator('li[data-status]')).toHaveCount(0)
  assertClean(watch)
  await context.close()
})

test('while a yes waits, every row stays in the list, and the decision is in Needs you on Home', async ({ browser, backend }, info) => {
  const { approvalId } = await backend.waitingRun('alice', [
    { name: 'LangGraph', repo: 'langchain-ai/langgraph', our_version: '1.2.14' },
    { name: 'Redis', repo: 'redis/redis', our_version: '8.0.0' },
  ])
  const alice = await devContext(browser, 'alice')
  const page = await alice.newPage()
  const watch = watchPage(page)
  await page.goto('/software')
  await expect(page.getByRole('region', { name: 'Software we watch' }).locator('li')).toHaveCount(2)
  await expect(page.getByRole('main')).not.toContainText('Needs attention')
  await expect(page.locator('li[data-status="awaiting_approval"]')).toHaveCount(2)
  await expect(page.getByRole('link', { name: 'Review and decide' }), 'Alice started it, so the decision is not hers to make').toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Run now' }), 'Run now is an item in More, never a second main button').toHaveCount(0)
  await shot(page, info, 'n21-03-waiting-alice')
  assertClean(watch)
  await alice.close()

  const bob = await devContext(browser, 'bob')
  const bobPage = await bob.newPage()
  await bobPage.goto('/software')
  await expect(bobPage.getByRole('region', { name: 'Software we watch' }).locator('li')).toHaveCount(2)
  await expect(bobPage.getByRole('link', { name: 'Review and decide' }), 'the decision shows once, on the page’s banner').toHaveCount(1)
  await shot(bobPage, info, 'n21-03-waiting-bob')
  await bobPage.goto('/')
  const waiting = bobPage.getByRole('main').locator(`li[data-home-item="approval:${approvalId}"]`)
  await expect(waiting, 'this check’s one decision is one row, among any other runs waiting for bob').toHaveCount(1)
  await expect(waiting).toHaveText(/Software watchlist\s+needs your approval/)
  await bob.close()
})

test('the count line and what checks each row hold through a decline, and the declined check’s record is on the row and in its History, as Alice and Bob', async ({ browser, backend }, info) => {
  const { runId, approvalId } = await backend.waitingRun('alice', [
    { name: 'LangGraph', repo: 'langchain-ai/langgraph', our_version: '1.2.14' },
    { name: 'Redis', repo: 'redis/redis', our_version: '8.0.0' },
    { name: 'LangServe', repo: 'langchain-ai/langserve', our_version: '0.3.1' },
  ])
  const LINE = '2 have a newer version · 1 can’t be found'
  const before = await devContext(browser, 'alice')
  const waiting = await before.newPage()
  await waiting.goto('/software')
  await expect(waiting.locator('li[data-status="awaiting_approval"]'), 'both upgrades wait for a yes').toHaveCount(2)
  await expect(countLine(waiting), 'a row whose ticket waits for a yes still has a newer version').toHaveText(LINE)
  await before.close()

  await backend.saveWatchlistSchedule('alice', { day: 'monday', at: '09:00' })
  const { digest } = await backend.get<{ digest: string }>('bob', `/api/v1/approvals/${approvalId}`)
  await backend.post('bob', `/api/v1/approvals/${approvalId}/decisions`, { step: 0, verdict: 'decline', digest, reason: 'Wrong version' }, undefined, [201])
  await backend.waitForState(runId, ['rejected'])
  const record = 'Declined by Bob. Nothing was written. Reason: Wrong version. The tickets will be proposed again at the next check, '

  for (const user of ['alice', 'bob']) {
    for (const width of [1920, 1280, 900, 390]) {
      const context = await devContext(browser, user, { phone: width === 390 })
      const page = await context.newPage()
      if (width !== 390) await page.setViewportSize({ width, height: 1000 })
      const watch = watchPage(page)
      await page.goto('/software')
      await expect(countLine(page), 'the count line is the same after the decline').toHaveText(LINE)
      const row = listRow(page, 'LangGraph')
      await expect(row, 'each row names what checks it').toContainText('checked by Software watchlist')
      await expect(row).toContainText('Newer out')
      await row.getByRole('link').click()
      await expect(page.getByRole('main')).toContainText('Upgrade ticket')
      await expect(page.getByRole('main')).toContainText(record)
      await page.getByRole('button', { name: 'History of LangGraph' }).click()
      const history = page.getByRole('list', { name: 'History of LangGraph' })
      await expect(history, 'LangGraph’s history gives the record').toContainText(`Found 1.2.16. ${record}`)
      await expect(page.locator('main a[href*="/jira/"]'), 'no ticket link on a declined software').toHaveCount(0)
      await history.scrollIntoViewIfNeeded()
      await shot(page, info, `r15-declined-history-${user}-${String(width)}`)
      await page.goto('/software')
      await listRow(page, 'LangServe').getByRole('link').click()
      await expect(page.getByRole('main'), 'only a software with a new version gives the record').not.toContainText('Declined by')
      await page.goto('/software')
      await shot(page, info, `r15-count-line-${user}-${String(width)}`)
      assertClean(watch)
      await context.close()
    }
  }
})

test('Turn off schedule asks first, and Keep it or Escape sends nothing and gives focus back to Turn off schedule', async ({ browser, backend }) => {
  await backend.freshWatchlist('alice', [{ name: 'LangGraph', repo: 'langchain-ai/langgraph', our_version: '1.2.14' }])
  const saved = await backend.saveWatchlistSchedule('alice', { day: 'monday', at: '09:00' })
  expect(saved.status, `alice sets the watchlist schedule: ${JSON.stringify(saved.body)}`).toBe(200)
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  const watch = watchPage(page)
  const sent: string[] = []
  page.on('request', (request) => {
    if (request.url().includes('/api/v1/watchlist/schedule')) sent.push(request.method())
  })
  await page.goto('/software')
  const turnOff = page.getByRole('button', { name: 'Turn off schedule' })
  const question = page.getByRole('group', { name: 'Turn off the schedule' })
  const keep = question.getByRole('button', { name: 'Keep it' })

  await turnOff.click()
  await expect(question).toContainText('Turn off the schedule? The watchlist won’t be checked until someone sets one again.')
  await expect(keep, 'focus lands on the safe choice').toBeFocused()
  await expect(page.getByRole('button', { name: 'Change schedule' }), 'one choice at a time while it asks').toHaveCount(0)
  await keep.click()
  await expect(question).toHaveCount(0)
  await expect(turnOff, 'Keep it gives focus back to Turn off schedule').toBeFocused()

  await turnOff.press('Enter')
  await expect(keep).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(question).toHaveCount(0)
  await expect(turnOff, 'Escape gives focus back to Turn off schedule').toBeFocused()
  await expect(page.getByRole('main')).toContainText('Checked every Monday at 9:00')
  expect(sent, 'asking and keeping send nothing').toEqual([])
  assertClean(watch)
  await context.close()
})

test('an Approver who is not an Operator sees the list but no way to add', async ({ browser, backend }) => {
  await backend.freshWatchlist('alice', [{ name: 'LangGraph', repo: 'langchain-ai/langgraph', our_version: '1.2.14' }])
  const context = await devContext(browser, 'bob')
  const page = await context.newPage()
  await page.goto('/software')
  await expect(page.getByText('LangGraph').first()).toBeVisible()
  await expect(page.getByLabel('Software name')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Find it' })).toHaveCount(0)
  for (const name of ['Run now', 'Remove', 'Change schedule', 'Set a schedule', 'Turn off schedule']) await expect(page.getByRole('button', { name })).toHaveCount(0)
  await expectReadOnly(page, 'this workflow')
  await context.close()
})

const FASTAPI_OLD = { name: 'FastAPI', repo: 'tiangolo/fastapi', our_version: '0.115.0' }
const MOVED_WORDS = 'GitHub now calls this project fastapi/fastapi. We saved tiangolo/fastapi, and checks still reach it through GitHub’s redirect.'

for (const phone of [false, true]) {
  const width = phone ? '390' : '1440'

  test(`GitHub renamed a watched repository: the row, the ticket and the approval name it, an Operator switches by keyboard with Undo, and the next check uses the new address (${width})`, async ({ browser, backend }, info) => {
    await backend.freshWatchlist('alice', [FASTAPI_OLD])
    const alice = await devContext(browser, 'alice', { phone })
    const page = await alice.newPage()
    const watch = watchPage(page)
    await page.goto('/software')
    const row = listRow(page, 'FastAPI')
    await expect(row).not.toContainText('GitHub now calls')
    await expect(page.getByRole('button', { name: /^Use the new address/ })).toHaveCount(0)
    const fastapi = await softwareId(backend, 'FastAPI')
    const itemPage = `/workflows/${await watchlistId(backend)}?software=${fastapi}`

    await pickFromMore(page, 'Run now')
    await expect(page).toHaveURL(/\/runs\/[^/]+$/)
    const runId = page.url().split('/').at(-1) ?? ''
    await backend.waitForState(runId, ['awaiting_approval'])
    const approvalId = await backend.approvalIdOf(runId)

    await page.goto('/software')
    await expect(page.getByRole('main')).not.toContainText('Needs attention')
    await expect(page.getByRole('button', { name: /^Use the new address/ }), 'the list offers no new address').toHaveCount(0)
    await listRow(page, 'FastAPI').getByRole('link').click()
    await expect(page).toHaveURL(new RegExp(`\\?software=${fastapi}$`))
    const item = page.getByRole('main')
    await expect(item).toContainText(MOVED_WORDS)
    await expect(item).toContainText('tiangolo/fastapi')
    await expect(page.getByRole('button', { name: /^Use the new address/ })).toHaveCount(1)
    await expectAccessible(page, path.join(OUT, 'axe'), `n21b-moved-${width}`)
    await shot(page, info, `n21b-04-moved-${width}`)
    if (phone) expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), 'no sideways scroll at 390 px').toBe(true)

    const fastapiId = (await backend.get<{ watchlist: { software: { id: string }[] } }>('alice', '/api/v1/watchlist')).watchlist.software[0]?.id ?? ''
    await page.goto('/')
    await expect(page.locator(`[data-home-item="address:${fastapiId}"]`)).toHaveCount(1)
    await expect(page.locator(`[data-home-item="address:${fastapiId}"]`), 'the row says what Home says, in its tone').toHaveText(/FastAPI\s+moved to fastapi\/fastapi on GitHub/)
    await expect(page.locator(`[data-home-item="address:${fastapiId}"]`)).toHaveAttribute('data-tone', 'wait')
    await page.locator(`[data-home-item="address:${fastapiId}"] a`).click()
    await expect(page).toHaveURL(new RegExp(`\\?software=${fastapiId}$`))
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('FastAPI')
    await page.goto('/software?row=' + fastapiId)
    await expect(page).toHaveURL(new RegExp(`\\?software=${fastapiId}$`))

    const forBob = await backend.get<{ actions: { fields: { title: string; body: string } }[] }>('bob', `/api/v1/approvals/${approvalId}`)
    const ticketBody = forBob.actions[0]?.fields.body ?? ''
    expect(ticketBody).toContain('(tiangolo/fastapi, which GitHub now calls fastapi/fastapi)')

    // The keyboard: Enter asks, Escape cancels and gives focus back, Enter asks again, Tab reaches Yes.
    const versionBefore = (await backend.get<{ watchlist: { version: number } }>('alice', '/api/v1/watchlist')).watchlist.version
    const ask = page.getByRole('button', { name: 'Use the new address for FastAPI' })
    await ask.focus()
    await page.keyboard.press('Enter')
    const question = page.locator('[id^="new-address-question-"]')
    await expect(question).toBeFocused()
    await expect(question).toHaveText('Read FastAPI from fastapi/fastapi from now on? Only our list changes. Nothing is written to GitHub or Jira.')
    await shot(page, info, `n21b-04-confirm-${width}`)
    await page.keyboard.press('Escape')
    await expect(ask).toBeFocused()
    await expect(item).toContainText('tiangolo/fastapi')
    expect((await backend.get<{ watchlist: { version: number } }>('alice', '/api/v1/watchlist')).watchlist.version, 'cancelling saved nothing').toBe(versionBefore)
    await page.keyboard.press('Enter')
    await expect(question).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(page.getByRole('button', { name: 'Yes, use fastapi/fastapi' })).toBeFocused()
    await page.keyboard.press('Enter')

    const notice = page.locator('#change-notice')
    await expect(notice).toContainText('FastAPI is now read from fastapi/fastapi. Press Run now to check it.')
    await expect(page.getByRole('button', { name: 'Undo' })).toBeFocused()
    await expect(item).toContainText('github.com/fastapi/fastapi')
    await expect(item).not.toContainText('GitHub now calls')
    await expect(item).not.toContainText('tiangolo/fastapi')
    await shot(page, info, `n21b-04-switched-${width}`)

    await page.keyboard.press('Enter')
    await expect(notice).toContainText('Put back. FastAPI is read from tiangolo/fastapi again.')
    await expect(page.locator(`#software-${fastapi}`)).toBeFocused()
    await expect(item).toContainText(MOVED_WORDS)
    await ask.focus()
    await page.keyboard.press('Enter')
    await page.keyboard.press('Tab')
    await page.keyboard.press('Enter')
    await expect(notice).toContainText('FastAPI is now read from fastapi/fastapi.')
    await page.getByRole('button', { name: /^History/ }).click()
    const history = page.getByRole('list', { name: 'History of FastAPI' })
    await expect(history).toContainText('Alice used the new address fastapi/fastapi. It was tiangolo/fastapi.')
    await expect(history).toContainText('Alice put the address back to tiangolo/fastapi. It was fastapi/fastapi.')
    const saved = await backend.get<{ watchlist: { software: { source: { ref: string } }[] } }>('alice', '/api/v1/watchlist')
    expect(saved.watchlist.software.map((item) => item.source.ref)).toEqual(['fastapi/fastapi'])

    // Nothing was written outside our list: the only ticket is still waiting for a yes.
    expect((await backend.tickets()).filter((ticket) => ticket.run_id === runId)).toEqual([])

    const bob = await devContext(browser, 'bob', { phone })
    const bobPage = await bob.newPage()
    await bobPage.goto(`/approvals/${approvalId}`)
    await expect(bobPage.getByRole('main')).toContainText('tiangolo/fastapi, which GitHub now calls fastapi/fastapi')
    await decline(bobPage)
    await expect(bobPage.locator('[data-run-pill]'), 'the run is declined').toHaveText('Declined', { timeout: 60_000 })
    await expect(bobPage.getByRole('heading', { level: 1 }), 'the approval page is titled Run approval').toHaveText('Run approval')
    await expect(bobPage.getByRole('main'), 'and its grey line names the workflow').toContainText(/Software watchlist · version \d+ · asked by Alice/)
    await expect(bobPage.getByRole('main'), 'its decision says who declined and that nothing was written').toContainText(/Declined by Bob (at|on \w+ \d{1,2} \w{3} at) \d{1,2}:\d{2}\. Nothing was written\./)
    await bob.close()

    await page.goto('/software')
    await pickFromMore(page, 'Run now')
    await expect(page).toHaveURL(/\/runs\/[^/]+$/)
    const next = page.url().split('/').at(-1) ?? ''
    expect(next).not.toBe(runId)
    await backend.waitForState(next, ['awaiting_approval'])
    const later = await backend.get<{ actions: { fields: { body: string } }[] }>('bob', `/api/v1/approvals/${await backend.approvalIdOf(next)}`)
    const laterBody = later.actions[0]?.fields.body ?? ''
    expect(laterBody, 'the next check read the new address').toContain('on GitHub (fastapi/fastapi) newer than our version 0.115.0')
    expect(laterBody).not.toContain('tiangolo')
    await page.goto(itemPage)
    await expect(page.getByRole('main')).toContainText('github.com/fastapi/fastapi')
    await expect(page.getByRole('main')).not.toContainText('GitHub now calls')
    await page.goto('/software')
    await expect(listRow(page, 'FastAPI')).not.toContainText('GitHub moved')
    await shot(page, info, `n21b-04-next-check-${width}`)
    assertClean(watch)
    await alice.close()
  })

  test(`a repository GitHub cannot find says so, offers no new address and keeps Remove; an Approver sees the words and no buttons (${width})`, async ({ browser, backend }, info) => {
    await backend.freshWatchlist('alice', [
      { name: 'LangGraph', repo: 'langchain-ai/langgraph', our_version: '1.2.16' },
      { name: 'LangServe', repo: 'langchain-ai/langserve', our_version: '0.3.1' },
    ])
    const alice = await devContext(browser, 'alice', { phone })
    const page = await alice.newPage()
    const watch = watchPage(page)
    await page.goto('/software')
    await pickFromMore(page, 'Run now')
    await expect(page).toHaveURL(/\/runs\/[^/]+$/)
    const runId = page.url().split('/').at(-1) ?? ''
    await backend.waitForState(runId, ['succeeded'])
    await page.goto('/software')
    await expect(listRow(page, 'LangServe')).toContainText('Can’t find')
    await expect(page.getByRole('main')).not.toContainText('Needs attention')
    await listRow(page, 'LangServe').getByRole('link').focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('LangServe')
    const item = page.getByRole('main')
    await expect(item).toContainText('GitHub can’t find langchain-ai/langserve, and doesn’t say where it moved. Remove it and add it again at its new address.')
    await expect(item).not.toContainText(/404/)
    await expect(page.getByRole('button', { name: /^Use the new address/ })).toHaveCount(0)
    await expect(page.getByRole('button', { name: /^Remove from watchlist/ })).toBeVisible()
    await page.getByRole('button', { name: 'Ask the team' }).click()
    await expect(page.getByLabel('What should the team know?'), 'Ask the team opens with the question already written').toHaveValue('GitHub can’t find langchain-ai/langserve, and doesn’t say where it moved. Where does LangServe live now?')
    await page.getByRole('button', { name: 'Never mind' }).click()
    await expect(page.getByRole('button', { name: 'Ask the team' })).toBeFocused()
    await expectAccessible(page, path.join(OUT, 'axe'), `n21b-not-found-${width}`)
    await shot(page, info, `n21b-04-not-found-${width}`)
    if (phone) expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), 'no sideways scroll at 390 px').toBe(true)

    const bob = await devContext(browser, 'bob', { phone })
    const bobPage = await bob.newPage()
    await bobPage.goto(page.url())
    await expect(bobPage.getByRole('main')).toContainText('An Operator can fix this.')
    await expect(bobPage.getByRole('button', { name: /^(Use the new address|Remove)/ })).toHaveCount(0)
    await bob.close()
    assertClean(watch)
    await alice.close()
  })
}

test('an Approver sees that GitHub renamed a repository and that an Operator can switch it, with no button', async ({ browser, backend }) => {
  await backend.freshWatchlist('alice', [FASTAPI_OLD])
  await backend.checkNow('alice', (await backend.get<{ watchlist: { use_case_id: string } }>('alice', '/api/v1/watchlist')).watchlist.use_case_id).then((runId) => backend.waitForState(runId, ['awaiting_approval']))
  const bob = await devContext(browser, 'bob')
  const page = await bob.newPage()
  await page.goto(`/workflows/${await watchlistId(backend)}?software=${await softwareId(backend, 'FastAPI')}`)
  const row = page.getByRole('main')
  await expect(row).toContainText(MOVED_WORDS)
  await expect(row).toContainText('An Operator can switch it to the new address.')
  await expect(page.getByRole('button', { name: /^Use the new address/ })).toHaveCount(0)
  const answer = await backend.send('POST', 'bob', `/api/v1/watchlist/software/${(await backend.get<{ watchlist: { software: { id: string }[] } }>('alice', '/api/v1/watchlist')).watchlist.software[0]?.id}/address`, { repo: 'fastapi/fastapi' })
  expect(answer.status, 'an Approver who is not an Operator is refused by the platform too').toBe(403)
  await bob.close()
})

test('the Software watchlist page has Run now and Pause in More and Resume as its button, like any workflow, and each one works', async ({ browser, backend }) => {
  await backend.freshWatchlist('alice', [{ name: 'LangGraph', repo: 'langchain-ai/langgraph', our_version: '1.2.16' }])
  const state = async () => (await backend.get<{ watchlist: { state: string } }>('alice', '/api/v1/watchlist')).watchlist.state
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  const watch = watchPage(page)
  await page.goto('/software')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Software watchlist')
  const more = page.getByRole('main').getByRole('button', { name: 'More', exact: true })
  await more.click()
  await expect(page.getByRole('menuitem', { name: 'Run now' })).toBeVisible()
  await expect(page.getByRole('menuitem', { name: 'Pause' })).toBeVisible()
  await expect(page.getByRole('menuitem', { name: 'Delete' }), 'the watchlist keeps no Delete').toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: 'Check now' })).toHaveCount(0)

  await pickFromMore(page, 'Pause')
  await expect(page.getByRole('button', { name: 'Resume' })).toBeVisible()
  expect(await state(), 'Pause paused the watchlist').toBe('paused')
  await more.click()
  await expect(page.getByRole('menuitem', { name: 'Run now' }), 'no Run now while it is paused').toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: 'Resume' }), 'Resume once, not in the list as well').toHaveCount(1)

  await page.getByRole('button', { name: 'Resume' }).click()
  await expect(page.getByRole('button', { name: 'Resume' })).toHaveCount(0)
  expect(await state(), 'Resume put it back on').toBe('on')

  await pickFromMore(page, 'Run now')
  await expect(page).toHaveURL(/\/runs\/[^/]+$/)
  await backend.waitForState(page.url().split('/').at(-1) ?? '', ['succeeded'])
  assertClean(watch)
  await context.close()
})
