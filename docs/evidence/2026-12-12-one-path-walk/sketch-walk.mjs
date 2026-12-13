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
const slow = async (on) => { await page.click(`#speed [data-k="${on ? 1 : 0}"]`) }
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b)
const DEFAULTS = [['whoSeg', 'data-u', 'alice'], ['sbxSeg', 'data-sbx', 'built'], ['pracSeg', 'data-prac', 'answer'], ['driftSeg', 'data-drift', 'off'], ['apvSeg', 'data-apv', 'on'], ['dtestSeg', 'data-dtest', 'pass'], ['dagainSeg', 'data-dagain', 'yes'], ['presserSeg', 'data-presser', 'op'], ['causeSeg', 'data-cause', 'quiet'], ['rmvSeg', 'data-rmv', 'same'], ['fixSeg', 'data-fixplan', 'ready'], ['finderSeg', 'data-finder', 'one']]
const defaults = async () => { for (const [id, a, v] of DEFAULTS) await seg(id, a, v) }

const tasks = await page.$$eval('#tasks [data-t]', (bs) => bs.map((b) => b.dataset.t))
for (const t of tasks) { await reset(); await play(t) }
checks.push(`played ${tasks.length} flows: ${tasks.join(' ')}`)

where = 'controls'
const ctls = await page.$$eval('.demo .seg:not(#tasks) button', (bs) => bs.map((b) => `#${b.closest('.seg').id} button:nth-child(${[...b.parentElement.children].indexOf(b) + 1})`))
for (const sel of ctls) { where = `control ${sel}`; await page.click(sel); await sleep(120) }
checks.push(`toggled ${ctls.length} control buttons`)
await defaults()

const toasts = []
await page.exposeFunction('noteToast', (t) => toasts.push(t))
await page.evaluate(() => { const o = toast; window.toast = undefined; toast = (t, u) => { noteToast(t); return o(t, u) } })

const chgLeft = () => page.evaluate(() => document.querySelector('[data-chgcard] [data-chgleft]')?.innerText || '')
const chgAct = () => page.evaluate(() => [...document.querySelectorAll('[data-chgcard] [data-chgact] button')].map((b) => b.innerText))
const chgCard = () => page.evaluate(() => document.querySelector('[data-chgcard]')?.innerText || '')
const lastKey = () => page.evaluate(() => Object.keys(W.dw).pop())
const dLeftOf = (k) => page.evaluate((x) => document.querySelector(`[data-live="dcard"][data-k="${x}"] .c-foot .c-left`)?.innerText || '', k)
const dTick = (k) => page.evaluate((x) => !!document.querySelector(`[data-live="dcard"][data-k="${x}"] .c-foot .c-left.okline`), k)
const dActsOf = (k) => page.evaluate((x) => [...document.querySelectorAll(`[data-live="dcard"][data-k="${x}"] .c-act button`)].map((b) => b.innerText), k)
const dFootOf = (k) => page.evaluate((x) => document.querySelector(`[data-live="dcard"][data-k="${x}"] .c-foot`)?.innerText || '', k)
const dStatus = (k) => page.evaluate((x) => W.dw[x].status, k)
const pCard = () => page.evaluate(() => { const c = [...document.querySelectorAll('[data-parts]')].pop(); return c ? { left: c.querySelector('[data-p-left]').innerText, tick: !!c.querySelector('[data-p-left].okline'), acts: [...c.querySelectorAll('[data-p-act] button')].map((b) => b.innerText), rows: c.querySelector('[data-p-rows]').innerText, status: W.drafts[c.dataset.parts].status } : null })
const pageLine = () => page.evaluate(() => document.querySelector('#page .st-line')?.innerText || '')
const pageBtns = () => page.evaluate(() => [...document.querySelectorAll('#page .st-act button')].map((b) => b.innerText))
const pageAct = () => page.evaluate(() => document.querySelector('#page .st-act')?.innerText || '')
const open = async (spec) => { await page.evaluate((s) => showPage(s), spec); await sleep(500) }
const asBob = (fn, k) => page.evaluate(([f, x]) => { W.user = 'bob'; window[f](x); W.user = 'alice'; refresh() }, [fn, k])

where = 'point 1 change'
await reset(); await seg('pracSeg', 'data-prac', 'silent'); await play('n8n')
await expect('change, silent: nothing was tried, nothing sent', (await chgLeft()).includes('The practice copies didn’t answer, so nothing was tried.') && (await page.evaluate('W.chg.status')) === 'checked')
await expect('change, silent: Try again and More', same(await chgAct(), ['Try again', 'More', 'Send anyway']))
await expect('point 5: the change card shows the workflow’s state, Live', (await page.evaluate(() => document.querySelector('[data-chgcard] .c-head .pill').innerText)) === 'Live')
await page.click('[data-chgcard] [data-chgdeploy]'); await sleep(1300)
await expect('change, silent: Try again checks again', (await chgLeft()).includes('nothing was tried'))
await page.click('[data-chgcard] [data-menu]'); await page.click('[data-chgany]'); await sleep(300)
await expect('change, sent anyway', (await chgLeft()).includes('nothing was tried. Sent to Approvers anyway.') && (await page.evaluate('W.chg.status')) === 'sent')
await open('chg:fastapi')
await expect('change page shows the same line, no tick', await page.evaluate(() => { const t = document.querySelector('[data-live="chgp"] .pv-ticks'); return t.innerText.includes('nothing was tried') && !t.querySelector('.tick') }))
await seg('pracSeg', 'data-prac', 'answer')

await reset(); await seg('dtestSeg', 'data-dtest', 'fail'); await play('n8n')
await expect('change, failed: Check failed at Read release', (await chgLeft()).includes('Check failed at Read release.'))
await expect('change, failed, Fix it for me on: Fix it and More', same(await chgAct(), ['Fix it', 'More', 'Send anyway']))
await slow(true); await page.click('[data-chgfix]'); await sleep(200)
await expect('change, Fix it shows Fixing it... first', (await chgLeft()).includes('Fixing it...'))
await sleep(1500); await slow(false)
await expect('change, Fix it ends with a fix to check, never “Fixed”', (await chgLeft()).includes('I changed “Read release”. It’s checked again when you send it.') && !(await chgCard()).includes('Fixed') && same(await chgAct(), ['Send for approval']))
await expect('change, the fix is listed on the card', (await chgCard()).includes('Fix it for me changed'))
await page.click('[data-chgcard] [data-chgdeploy]'); await sleep(1300)
await expect('change, fixed then sent', (await chgLeft()).includes('Worked on practice copies. Sent to Approvers.'))

await reset(); await seg('dtestSeg', 'data-dtest', 'fail'); await seg('fixSeg', 'data-fixplan', 'off'); await play('n8n')
await expect('change, Fix it for me off: Change, with main’s line beside it', same(await chgAct(), ['Change', 'More', 'Send anyway']) && (await chgCard()).includes('Fix it for me isn’t turned on here.'))
await seg('fixSeg', 'data-fixplan', 'fails')
await reset(); await play('n8n')
await page.click('[data-chgfix]'); await sleep(400)
await expect('change, Fix it that couldn’t fix it: says so, and the button is Change', (await chgLeft()).includes('I couldn’t fix “Read release”.') && same(await chgAct(), ['Change', 'More', 'Send anyway']))
await seg('fixSeg', 'data-fixplan', 'ready'); await seg('dtestSeg', 'data-dtest', 'pass')

where = 'point 1 draft'
await reset(); await seg('dtestSeg', 'data-dtest', 'fail'); await play('draft')
const dk = await lastKey()
await expect(`draft, failed check: nothing sent (${await dStatus(dk)})`, (await dStatus(dk)) === 'draft' && (await dLeftOf(dk)).startsWith('Check failed at'))
await expect('draft, failed, Fix it for me on: Fix it and More', same(await dActsOf(dk), ['Fix it', 'More', 'Send anyway']))
await open(`dw:${dk}`)
await page.click('#page [data-menu]')
await expect('draft page More has Send anyway first', (await page.evaluate(() => [...document.querySelectorAll('#page .menu [role=menuitem]')].map((b) => b.innerText)))[0] === 'Send anyway')
await page.click('#page [data-danyway]'); await sleep(400)
await expect('draft sent anyway', (await dStatus(dk)) === 'sent' && (await dLeftOf(dk)).includes('Sent to Approvers anyway.'))
await expect('approval page shows the check line', await page.evaluate((k) => setupView(k).includes('Check failed at'), dk))

await reset(); await play('draft')
const dkf = await lastKey()
await slow(true); await page.click(`[data-live="dcard"][data-k="${dkf}"] [data-dfix]`); await sleep(200)
await expect('draft, Fix it (Refine it) shows Fixing it... first', (await dLeftOf(dkf)).includes('Fixing it...'))
await sleep(1500); await slow(false)
await expect('draft, Fix it ends with a fix to check, never “Fixed”', (await dFootOf(dkf)).includes('It’s checked again when you send it.') && !(await dFootOf(dkf)).includes('Fixed') && (await dActsOf(dkf))[0] === 'Send for approval')
await seg('fixSeg', 'data-fixplan', 'off')
await reset(); await play('draft')
const dko = await lastKey()
await expect('draft, Fix it for me off: Change, with main’s line beside it', same(await dActsOf(dko), ['Change', 'More', 'Send anyway']) && (await dFootOf(dko)).includes('Fix it for me isn’t turned on here.'))
await open(`dw:${dko}`)
await expect('draft page, Fix it for me off: Change, with main’s line beside it', same(await pageBtns(), ['Change']) && (await pageAct()).includes('Fix it for me isn’t turned on here.'))
await seg('fixSeg', 'data-fixplan', 'ready'); await seg('dtestSeg', 'data-dtest', 'pass')

where = 'point 1 planner'
await reset(); await seg('dtestSeg', 'data-dtest', 'fail'); await play('words')
let pc = await pCard()
await expect('Planner card, failed: never refined, Change, and the team looks at it', pc.left.includes('Check failed at Read release. It’s a fault in our blocks, and the team looks at it.') && same(pc.acts, ['Change', 'More', 'Send anyway']))
await page.click('[data-pchange]'); await sleep(200)
await expect('Planner card, Change puts the rows back', (await pCard()).status === 'asking')
await seg('dtestSeg', 'data-dtest', 'pass')

where = 'point 1 live workflow'
await reset(); await open('wf:fastapi')
await expect('live workflow whose last run stopped: Open the run', same(await pageBtns(), ['Open the run']))
await reset(); await seg('causeSeg', 'data-cause', 'moved'); await seg('fixSeg', 'data-fixplan', 'off')
await open('run')
await expect('run page, Fix it for me off here', (await body()).includes('Fix it for me isn’t turned on here.'))
await seg('fixSeg', 'data-fixplan', 'ready'); await seg('causeSeg', 'data-cause', 'quiet')

where = 'point 2 ok'
await reset(); await play('draft')
const dk3 = await lastKey()
await expect('draft, all clear: tick and Worked on practice copies', (await dStatus(dk3)) === 'sent' && (await dLeftOf(dk3)).startsWith('Worked on practice copies. Sent to Approvers.') && await dTick(dk3))
await seg('presserSeg', 'data-presser', 'gone')
await expect('who pressed: cancelled line on the card', (await dFootOf(dk3)).includes('The person who sent it is no longer an Operator'))
await open(`dw:${dk3}`)
await expect('who pressed: the page says so', (await body()).includes('Cancelled before an answer.'))
await seg('presserSeg', 'data-presser', 'op')

where = 'point 2 untried'
await reset(); await seg('pracSeg', 'data-prac', 'untried'); await play('draft')
const du = await lastKey()
const untried = `Not every step was tried: “${await page.evaluate((k) => dLast(W.dw[k]), du)}” never ran.`
await expect(`draft, a step never ran: no tick, it leads, still sent (${untried})`, (await dStatus(du)) === 'sent' && (await dLeftOf(du)).startsWith(`${untried} Sent to Approvers.`) && !(await dTick(du)))
await expect('approval page leads with the step that never ran, no tick', await page.evaluate(([k, u]) => { const h = setupView(k); return h.includes(u) && !h.includes('Worked on practice copies') }, [du, untried]))
await reset(); await play('words')
pc = await pCard()
await expect('Planner card, a step never ran: no tick, still sent', pc.status === 'sent' && pc.left.startsWith('Not every step was tried: “Create ticket” never ran. Sent to Approvers.') && !pc.tick)
await reset(); await play('n8n')
await expect('change, a step never ran: still sent, no tick', (await chgLeft()).startsWith('Not every step was tried: “Create ticket” never ran. Sent to Approvers.') && (await page.evaluate('W.chg.status')) === 'sent' && !(await page.evaluate(() => !!document.querySelector('[data-chgleft].okline'))))
await open('chg:fastapi')
await expect('change page leads with the step that never ran', await page.evaluate(() => document.querySelector('[data-live="chgp"] .pv-ticks').innerText.startsWith('Not every step was tried')))
await seg('pracSeg', 'data-prac', 'answer')
await reset(); await page.evaluate(() => { CONN.confluence = { st: 'ok', by: 'Carol', when: '20 Nov 11:05' }; W.dw.hrapi = seeded('hrapi', 'draft'); refresh(); showPage('dw:hrapi') }); await sleep(500)
await page.click('#page [data-dsend]'); await sleep(1300)
await expect('HR API draft: “Send to the HR API” never ran leads its line, still sent', (await dStatus('hrapi')) === 'sent' && (await pageLine()).startsWith('Not every step was tried: “Send to the HR API” never ran.'))

where = 'point 2 none'
await reset(); await seg('sbxSeg', 'data-sbx', 'none'); await play('draft')
const dn = await lastKey()
await expect('draft, practice not set up: no tick, still sent', (await dStatus(dn)) === 'sent' && (await dLeftOf(dn)).startsWith('Practice copies aren’t set up here, so nothing was tried. Sent to Approvers.') && !(await dTick(dn)))
await expect('approval page says practice isn’t set up', await page.evaluate((k) => setupView(k).includes('Practice copies aren’t set up here'), dn))
await reset(); await play('words')
pc = await pCard()
await expect('Planner card, practice not set up: no tick, still sent', pc.status === 'sent' && pc.left.startsWith('Practice copies aren’t set up here, so nothing was tried.') && !pc.tick)
await reset(); await page.evaluate(() => { W.maint = true; refresh() }); await page.evaluate(async () => { openEditor('fastapi'); setTime('7:30'); await publishEdit(); await deployChange('fastapi') }); await sleep(300)
await expect('change, practice not set up: still sent, no tick', (await chgLeft()).startsWith('Practice copies aren’t set up here, so nothing was tried. Sent to Approvers.'))
await seg('sbxSeg', 'data-sbx', 'built')

where = 'point 2 silent'
await reset(); await seg('pracSeg', 'data-prac', 'silent'); await play('draft')
const ds = await lastKey()
await expect('draft, silent: Try again', same(await dActsOf(ds), ['Try again', 'More', 'Send anyway']))
await seg('pracSeg', 'data-prac', 'answer')

where = 'point 2 approval off'
await seg('apvSeg', 'data-apv', 'off'); await seg('dtestSeg', 'data-dtest', 'fail')
await reset(); await play('draft')
const da = await lastKey()
await expect('approval off: Send anyway reads Deploy anyway', same(await dActsOf(da), ['Fix it', 'More', 'Deploy anyway']))
await seg('dtestSeg', 'data-dtest', 'pass')

where = 'point 6 approval off'
await reset(); await play('draft')
await expect('approval off: a draft with no Ask step reads Nobody. Approval is off.', await page.evaluate((k) => document.querySelector(`[data-live="dcard"][data-k="${k}"] .kv4`).innerText.includes('Nobody. Approval is off.'), await lastKey()))
await reset(); await play('words')
await expect('approval off: the Planner card’s Approves row agrees with Deploy to live', (await pCard()).rows.includes('Nobody before it goes live. Approval is off. Then any Approver except you, before each ticket.'))
await seg('apvSeg', 'data-apv', 'on')

where = 'point 6 approval on'
await reset(); await play('draft')
await expect('a draft with no Ask step: once before it goes live, its runs ask nobody', await page.evaluate((k) => document.querySelector(`[data-live="dcard"][data-k="${k}"] .kv4`).innerText.includes('An Approver, once, before it goes live. Its runs ask nobody.'), await lastKey()))
await reset(); await play('words')
await expect('the Planner card’s Approves row: going live, then each ticket', (await pCard()).rows.includes('An Approver, once, before it goes live. Then any Approver except you, before each ticket.'))
const NOTICE = 'An Approver, once, before it goes live. Its runs ask nobody.'
const ask = async (t) => { await page.evaluate((x) => quiet(send(x)), t); await sleep(1500) }
await reset(); await ask('watch Grafana every Friday at 9am')
await expect('a notice-only Planner card, asking: Approves agrees with Send for approval', (await pCard()).rows.includes(NOTICE) && (await pCard()).acts.includes('Send for approval'))
await page.click('[data-parts] [data-setup]'); await sleep(1500)
await expect('a notice-only Planner card, sent: the same Approves row', (await pCard()).status === 'sent' && (await pCard()).rows.includes(NOTICE))
await seg('apvSeg', 'data-apv', 'off')
await reset(); await ask('watch Grafana every Friday at 9am')
await page.click('[data-parts] [data-setup]'); await sleep(1500)
await open('wf:grafana')
const who = () => page.evaluate(() => document.querySelector('#page [data-live="wf-who"]').textContent)
await expect('a notice-only workflow’s page, approval off: Nobody. Approval is off.', (await who()) === 'Nobody. Approval is off.')
await seg('apvSeg', 'data-apv', 'on')
await expect('a notice-only workflow’s page, approval on: once before it goes live, its runs ask nobody', (await who()) === NOTICE)

where = 'point 4 draft'
await reset(); await seg('sbxSeg', 'data-sbx', 'none'); await seg('dtestSeg', 'data-dtest', 'fail'); await play('draft')
const dc = await lastKey()
await asBob('sApprove', dc); await sleep(300)
await expect(`draft, deploy check failed on the real systems: Check again (${await dStatus(dc)})`, (await dStatus(dc)) === 'test_failed' && same(await dActsOf(dc), ['Check again']) && !(await dFootOf(dc)).includes('Fix it'))
await open(`dw:${dc}`)
await expect('draft page: Check again, and it needs no new approval', same(await pageBtns(), ['Check again']) && (await pageLine()).includes('Check again needs no new approval'))
await seg('dtestSeg', 'data-dtest', 'pass')
await slow(true); await page.click('#page [data-dcheck]'); await sleep(200)
await expect('Check again shows Checking again...', (await pageLine()).includes('Checking again...'))
await sleep(1600); await slow(false)
await expect('Check again passed: not live yet, and the button is Send for approval', (await pageLine()).startsWith('Checked again, and it passed. It isn’t live yet.') && same(await pageBtns(), ['Send for approval']) && (await dStatus(dc)) === 'test_failed')
await seg('dagainSeg', 'data-dagain', 'old')
await reset(); await seg('dtestSeg', 'data-dtest', 'fail'); await play('draft')
const dold = await lastKey()
await asBob('sApprove', dold); await sleep(300)
await expect('after 7 days: Send for approval checks it again', same(await dActsOf(dold), ['Send for approval']) && (await dLeftOf(dold)).includes('over 7 days ago'))
await seg('dagainSeg', 'data-dagain', 'yes')

where = 'point 4 planner'
await seg('apvSeg', 'data-apv', 'off')
await reset(); await play('words')
pc = await pCard()
await expect('Planner card, deploy check failed: Check again, no Fix it', pc.status === 'failed' && same(pc.acts, ['Check again']))
await seg('dtestSeg', 'data-dtest', 'pass')
await page.click('[data-pagain]'); await sleep(400)
pc = await pCard()
await expect('Planner card, Check again passed: not live, Deploy to live', pc.left.startsWith('Checked again, and it passed.') && same(pc.acts, ['Deploy to live']))
await seg('apvSeg', 'data-apv', 'on'); await seg('sbxSeg', 'data-sbx', 'built')

where = 'point 3 drift'
await reset(); await seg('driftSeg', 'data-drift', 'on'); await open('wf:fastapi')
await expect('drift: Put back the approved version, no new approval', same(await pageBtns(), ['Put back the approved version']) && (await pageLine()).includes('needs no new approval'))
await expect('drift: never the word Drifted', !(await body()).includes('Drifted'))
await page.click('#page [data-putback]'); await sleep(300)
await expect('put back: It’s live again.', toasts.some((t) => t.endsWith('It’s live again.')))
await reset(); await play('syschg')
await expect('a system’s address changed: Deploy to live again', same(await pageBtns(), ['Deploy to live again']))

where = 'point 5'
await reset(); await play('n8n')
await open('wf:fastapi')
await expect('a live workflow with a change waiting stays Live', (await page.evaluate(() => document.querySelector('#page [data-live="wf-pill"]').innerText)) === 'Live' && (await pageLine()) === 'A change waits for approval.')
await open('list:wf')
await page.click('#page [data-filter="wfFilter|Live"]'); await sleep(200)
await expect('it stays in the Live filter, with the line', await page.evaluate(() => { const r = [...document.querySelectorAll('#page [data-live="list-full"] li')].find((l) => l.innerText.includes('FastAPI release check')); return r && !r.hidden && r.querySelector('.pill').innerText === 'Live' && r.querySelector('.wr-last').innerText === 'A change waits for approval.' }))
await expect('no Waiting for approval filter count for it', await page.evaluate(() => document.querySelector('#page [data-filter="wfFilter|Waiting for approval"]').innerText.endsWith('0')))

where = 'point 7'
await reset(); await play('setupyes')
await expect('deploy log pill reads Live', (await page.evaluate(() => document.querySelector('#page .pv-head .pill')?.innerText)) === 'Live')
await seg('whoSeg', 'data-u', 'alice')
await reset(); await page.evaluate(() => { pauseIt('react', true); pauseIt('react', false) }); await sleep(200)
await expect('resume: is live again.', (await page.evaluate(() => document.querySelector('#msgs').innerText)).includes('React release check is live again.'))

where = 'point 8'
const notes = await page.evaluate(() => document.querySelector('#h-read').closest('.read').innerText)
await expect('notes use One path’s words', !notes.includes('Do now and Set up') && !notes.includes('Planner’s test run') && notes.includes('Needs you is one list on Home') && notes.includes('Send for approval checks the Planner’s workflow on practice copies first'))

where = 'older checks'
await reset(); await seg('rmvSeg', 'data-rmv', 'moved')
await expect('moved repo: Needs you row', (await body()).includes('reads a repository that moved'))
await open('wf:react')
await expect('moved repo: page line', await page.evaluate(() => document.querySelector('#page [data-live="wf-line"]')?.innerText.includes('facebook/react moved to react/react')))
await seg('rmvSeg', 'data-rmv', 'same')

for (const [cause, word] of [['taken', 'is now a different GitHub repository'], ['model', 'The AI model refused the call']]) {
  await reset(); await seg('causeSeg', 'data-cause', cause)
  await page.evaluate(() => showPage('run')); await sleep(700)
  await expect(`why it stopped ${cause}: one answer`, await page.evaluate((w) => [...document.querySelectorAll('[data-live="run-qa"]')].some((q) => q.innerText.includes(w)), word))
  if (cause === 'taken') await expect('taken: Change it', await page.evaluate(() => [...document.querySelectorAll('[data-live="run-act"] button')].some((b) => b.innerText === 'Change it')))
}
await seg('causeSeg', 'data-cause', 'quiet')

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

console.log(checks.join('\n'))
console.log(`checks: ${checks.filter((c) => /^(PASS|FAIL)/.test(c)).length}, passed: ${checks.filter((c) => c.startsWith('PASS')).length}`)
console.log(`errors: ${errors.length}`)
console.log(errors.join('\n'))
await browser.close()
