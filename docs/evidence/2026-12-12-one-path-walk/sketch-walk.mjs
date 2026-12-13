import { createRequire } from 'node:module'
const [, , portal, file] = process.argv
const require = createRequire(portal + '/package.json')
const { chromium } = require('@playwright/test')
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
const errors = []
let where = 'load'
page.on('console', (m) => { if (m.type() === 'error') errors.push(`${where}: console: ${m.text()}`) })
page.on('pageerror', (e) => errors.push(`${where}: pageerror: ${e.message}`))
await page.goto('file://' + file)
await page.click('#speed [data-k="0"]')
const sleep = (ms) => page.waitForTimeout(ms)
const settle = async () => { for (let i = 0; i < 200; i++) { if (!(await page.evaluate('playing'))) break; await sleep(100) } await sleep(300) }
const body = () => page.evaluate(() => document.body.innerText)
const checks = []
const expect = async (name, cond) => { const ok = !!(await cond); checks.push(`${ok ? 'PASS' : 'FAIL'} ${name}`) }
const reset = async () => { await page.click('#reset'); await sleep(200) }
const seg = async (id, attr, v) => { await page.click(`#${id} [${attr}="${v}"]`); await sleep(150) }
const play = async (t) => { where = `play ${t}`; await page.click(`#tasks [data-t="${t}"]`); await settle() }

const tasks = await page.$$eval('#tasks [data-t]', (bs) => bs.map((b) => b.dataset.t))
for (const t of tasks) { await reset(); await play(t) }
checks.push(`played ${tasks.length} flows: ${tasks.join(' ')}`)

where = 'controls'
const ctls = await page.$$eval('.demo .seg:not(#tasks) button', (bs) => bs.map((b) => `#${b.closest('.seg').id} button:nth-child(${[...b.parentElement.children].indexOf(b) + 1})`))
for (const sel of ctls) { where = `control ${sel}`; await page.click(sel); await sleep(120) }
checks.push(`toggled ${ctls.length} control buttons`)
for (const [id, a, v] of [['whoSeg', 'data-u', 'alice'], ['sbxSeg', 'data-sbx', 'built'], ['pracSeg', 'data-prac', 'answer'], ['driftSeg', 'data-drift', 'off'], ['apvSeg', 'data-apv', 'on'], ['dtestSeg', 'data-dtest', 'pass'], ['presserSeg', 'data-presser', 'op'], ['causeSeg', 'data-cause', 'quiet'], ['rmvSeg', 'data-rmv', 'same'], ['fixSeg', 'data-fixplan', 'ready'], ['finderSeg', 'data-finder', 'one']]) await seg(id, a, v)

const chgLeft = () => page.evaluate(() => document.querySelector('[data-chgcard] [data-chgleft]')?.innerText || '')
const chgAct = () => page.evaluate(() => [...document.querySelectorAll('[data-chgcard] [data-chgact] button')].map((b) => b.innerText))

await reset(); await seg('pracSeg', 'data-prac', 'silent'); await play('n8n')
await expect('change, silent: nothing was tried, nothing sent', (await chgLeft()).includes('The practice copies didn’t answer, so nothing was tried.') && (await page.evaluate('W.chg.status')) === 'checked')
await expect('change, silent: Try again and More', JSON.stringify(await chgAct()) === JSON.stringify(['Try again', 'More', 'Send anyway']))
await expect('change, silent: pill stays Draft', (await page.evaluate(() => document.querySelector('[data-chgpill]').innerText)) === 'Draft')
where = 'change try again'; await page.click('[data-chgcard] [data-chgdeploy]'); await sleep(1300)
await expect('change, silent: Try again checks again', (await chgLeft()).includes('nothing was tried'))
where = 'change send anyway'; await page.click('[data-chgcard] [data-menu]'); await page.click('[data-chgany]'); await sleep(300)
await expect('change, sent anyway', (await chgLeft()).includes('nothing was tried. Sent to Approvers anyway.') && (await page.evaluate('W.chg.status')) === 'sent')
await page.evaluate(() => showPage('chg:fastapi')); await sleep(500)
await expect('change page shows the same line, no tick', await page.evaluate(() => document.querySelector('[data-live="chgp"] .pv-ticks').innerText.includes('nothing was tried')))
await seg('pracSeg', 'data-prac', 'answer')

await reset(); await seg('dtestSeg', 'data-dtest', 'fail'); await play('n8n')
await expect('change, failed: Check failed at Read release', (await chgLeft()).includes('Check failed at Read release.'))
await expect('change, failed: Fix it and More', JSON.stringify(await chgAct()) === JSON.stringify(['Fix it', 'More', 'Send anyway']))
where = 'change fix it'; await page.click('[data-chgfix]'); await sleep(200)
await expect('change, fixed line', (await chgLeft()).includes('Fixed. Press the button to check it again.'))
await page.click('[data-chgcard] [data-chgdeploy]'); await sleep(1300)
await expect('change, fixed then sent', (await chgLeft()).includes('Worked on practice copies. Sent to Approvers.'))

await reset(); await play('draft')
const dk = await page.evaluate(() => Object.keys(W.dw).pop())
const dLeft = () => page.evaluate((k) => document.querySelector(`[data-live="dcard"][data-k="${k}"] .c-foot .c-left`)?.innerText || '', dk)
await expect(`draft, failed check: nothing sent (${await page.evaluate((k) => W.dw[k].status, dk)})`, (await page.evaluate((k) => W.dw[k].status, dk)) === 'draft' && (await dLeft()).startsWith('Check failed at'))
await page.evaluate((k) => showPage(`dw:${k}`), dk); await sleep(500)
await page.click('#page [data-menu]')
await expect('draft page More has Send anyway first', (await page.evaluate(() => [...document.querySelectorAll('#page .menu [role=menuitem]')].map((b) => b.innerText)))[0] === 'Send anyway')
where = 'draft send anyway'; await page.click('#page [data-danyway]'); await sleep(400)
await expect('draft sent anyway', (await page.evaluate((k) => W.dw[k].status, dk)) === 'sent' && (await dLeft()).includes('Sent to Approvers anyway.'))
await expect('approval page shows the check line', await page.evaluate((k) => setupView(k).includes('Check failed at'), dk))
await seg('dtestSeg', 'data-dtest', 'pass')

await reset(); await seg('pracSeg', 'data-prac', 'silent'); await play('draft')
const dk2 = await page.evaluate(() => Object.keys(W.dw).pop())
await expect('draft, silent: Try again', await page.evaluate((k) => [...document.querySelectorAll(`[data-live="dcard"][data-k="${k}"] .c-act button`)].map((b) => b.innerText).join('|') === 'Try again|More|Send anyway', dk2))
await seg('pracSeg', 'data-prac', 'answer')

await reset(); await play('draft')
const dk3 = await page.evaluate(() => Object.keys(W.dw).pop())
await expect('draft sent', (await page.evaluate((k) => W.dw[k].status, dk3)) === 'sent')
where = 'who pressed gone'; await seg('presserSeg', 'data-presser', 'gone')
await expect('who pressed: cancelled line on the card', await page.evaluate((k) => document.querySelector(`[data-live="dcard"][data-k="${k}"] .c-foot`).innerText.includes('The person who sent it is no longer an Operator'), dk3))
await page.evaluate((k) => showPage(`dw:${k}`), dk3); await sleep(500)
await expect('who pressed: the page says so', (await body()).includes('Cancelled before an answer.'))
await seg('presserSeg', 'data-presser', 'op')

await reset(); await seg('rmvSeg', 'data-rmv', 'moved')
await expect('moved repo: Needs you row', (await body()).includes('reads a repository that moved'))
await page.evaluate(() => showPage('wf:react')); await sleep(500)
await expect('moved repo: page line', await page.evaluate(() => document.querySelector('#page [data-live="wf-line"]')?.innerText.includes('facebook/react moved to react/react')))
await seg('rmvSeg', 'data-rmv', 'same')

for (const [cause, word] of [['taken', 'is now a different GitHub repository'], ['model', 'The AI model refused the call']]) {
  await reset(); await seg('causeSeg', 'data-cause', cause)
  await page.evaluate(() => showPage('run')); await sleep(700)
  await expect(`why it stopped ${cause}: one answer`, await page.evaluate((w) => [...document.querySelectorAll('[data-live="run-qa"]')].some((q) => q.innerText.includes(w)), word))
  if (cause === 'taken') await expect('taken: Change it', await page.evaluate(() => [...document.querySelectorAll('[data-live="run-act"] button')].some((b) => b.innerText === 'Change it')))
}
await reset(); await seg('causeSeg', 'data-cause', 'moved'); await seg('fixSeg', 'data-fixplan', 'off')
await page.evaluate(() => showPage('run')); await sleep(700)
await expect('Fix it for me off here', (await body()).includes('Fix it for me isn’t turned on here.'))
await seg('fixSeg', 'data-fixplan', 'ready'); await seg('causeSeg', 'data-cause', 'quiet')

const toasts = []
await page.exposeFunction('noteToast', (t) => toasts.push(t))
await page.evaluate(() => { const o = toast; window.toast = undefined; toast = (t, u) => { noteToast(t); return o(t, u) } })
await reset(); await play('tidy')
await reset(); await play('zone')
const zoneBody = await page.evaluate(() => document.querySelector('#msgs').textContent)
await reset(); await play('tidychg')
await expect('tidy a draft: nothing to save', toasts.includes('Nothing to save. Sticky notes and where blocks sit aren’t kept.'))
await expect('time zone: revision says it is not kept', zoneBody.includes('Read back from n8n. You set the run time there, to 9:00. The time zone isn’t kept.'))
await expect('tidy a live workflow: nothing to save', toasts.filter((x) => x.startsWith('Nothing to save.')).length >= 2)

await reset(); await play('chgfix')
await expect('fixed change: Fix it for me changed', (await body()).includes('Fix it for me changed'))
await reset(); await play('setupsent')
await expect('draft Carol sent: sent by Carol', (await body()).includes('sent by Carol'))

where = 'planner card'
await reset(); await seg('dtestSeg', 'data-dtest', 'fail'); await play('words')
const pc = await page.evaluate(() => { const c = [...document.querySelectorAll('[data-parts]')].pop(); return c ? `${c.querySelector('[data-p-left]').innerText}|${[...c.querySelectorAll('[data-p-act] button')].map((b) => b.innerText).join(',')}` : 'none' })
checks.push(`INFO planner card after "Ask in my words" with check failing: ${pc}`)
await seg('dtestSeg', 'data-dtest', 'pass')

console.log(checks.join('\n'))
console.log(`errors: ${errors.length}`)
console.log(errors.join('\n'))
await browser.close()
