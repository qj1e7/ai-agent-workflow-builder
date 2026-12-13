import { createRequire } from 'node:module'
import { writeFileSync } from 'node:fs'
const [, , portal, base, outDir] = process.argv
const require = createRequire(portal + '/package.json')
const { chromium } = require('@playwright/test')
const browser = await chromium.launch()
const results = []

function measure() {
  const main = document.querySelector('main') ?? document.body
  const visible = (el) => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el)
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'
  }
  const text = main.innerText.replace(/\s+/g, ' ').trim()
  const words = text ? text.split(' ').length : 0
  const all = [...main.querySelectorAll('*')].filter(visible)
  const sizes = new Set(), weights = new Set(), colors = new Set()
  for (const el of all) {
    const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())
    if (!own) continue
    const s = getComputedStyle(el); sizes.add(s.fontSize); weights.add(s.fontWeight); colors.add(s.color)
  }
  const isBox = (el) => {
    const s = getComputedStyle(el)
    const border = ['Top', 'Right', 'Bottom', 'Left'].filter((k) => parseFloat(s[`border${k}Width`]) > 0 && s[`border${k}Style`] !== 'none').length >= 3
    return (border || (s.boxShadow && s.boxShadow !== 'none')) && el.getBoundingClientRect().height > 40 && !['BUTTON', 'INPUT', 'TEXTAREA', 'SELECT', 'A'].includes(el.tagName)
  }
  const boxes = all.filter(isBox)
  let maxNest = 0
  for (const b of boxes) { let d = 1, p = b.parentElement; while (p && p !== main) { if (isBox(p)) d++; p = p.parentElement } maxNest = Math.max(maxNest, d) }
  const buttons = [...main.querySelectorAll('button,[role=button]')].filter(visible).map((b) => (b.innerText || b.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' '))
  const links = [...main.querySelectorAll('a[href]')].filter(visible).map((a) => (a.innerText || a.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' '))
  const headings = [...main.querySelectorAll('h1,h2,h3,h4')].filter(visible).map((h) => `${h.tagName}:${h.innerText.trim()}`)
  const fields = [...main.querySelectorAll('input,textarea,select')].filter(visible).length
  const tabs = [...document.querySelectorAll('[role=tab]')].filter(visible).map((t) => t.innerText.trim())
  return { words, sizes: [...sizes].sort(), weights: [...weights].sort(), colors: colors.size, boxes: boxes.length, maxNest, buttons, links, headings, fields, tabs, screens: +(document.documentElement.scrollHeight / innerHeight).toFixed(1), text: text.slice(0, 1500) }
}

async function visit(page, user, name, url) {
  if (url) { await page.goto(base + url); }
  await page.waitForTimeout(1800)
  const m = await page.evaluate(measure)
  const file = `${user}-${name}.png`
  await page.screenshot({ path: `${outDir}/${file}`, fullPage: true })
  results.push({ user, name, url: page.url().replace(base, ''), file, ...m })
  console.log(user, name, 'words', m.words, 'buttons', m.buttons.length, 'boxes', m.boxes, 'nest', m.maxNest, 'sizes', m.sizes.length, 'screens', m.screens)
  return m
}

async function hrefs(page, re) {
  return [...new Set((await page.locator('a[href]').evaluateAll((as) => as.map((a) => a.getAttribute('href')))).filter((h) => re.test(h)))]
}

for (const user of ['carol', 'bob']) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'en-SG', timezoneId: 'Asia/Singapore', reducedMotion: 'reduce' })
  await ctx.addInitScript((id) => localStorage.setItem('portal.dev-user', id), user)
  const page = await ctx.newPage()
  page.on('pageerror', (e) => console.log('pageerror', e.message))
  await visit(page, user, 'home', '/')
  await visit(page, user, 'workflows', '/workflows')
  const wfs = await hrefs(page, /^\/workflows\/uc_/)
  const runs = new Set(), approvals = new Set()
  for (const [i, wf] of wfs.entries()) {
    await visit(page, user, `workflow-${i + 1}`, wf)
    for (const t of (await page.locator('[role=tab]').all()).slice(1)) {
      const label = (await t.innerText()).trim().toLowerCase().replace(/\W+/g, '-')
      await t.click(); await visit(page, user, `workflow-${i + 1}-tab-${label}`)
    }
    for (const h of await hrefs(page, /^\/runs\//)) runs.add(h)
    for (const h of await hrefs(page, /approvals\//)) approvals.add(h)
  }
  for (const h of await (async () => { await page.goto(base + '/'); await page.waitForTimeout(1500); return hrefs(page, /approvals\/|^\/runs\//) })()) (h.startsWith('/runs') ? runs : approvals).add(h)
  for (const [i, r] of [...runs].slice(0, 2).entries()) await visit(page, user, `run-${i + 1}`, r)
  for (const [i, a] of [...approvals].slice(0, 2).entries()) await visit(page, user, `approval-${i + 1}`, a)
  await visit(page, user, 'settings', '/settings')
  for (const t of (await page.locator('[role=tab]').all()).slice(1)) {
    const label = (await t.innerText()).trim().toLowerCase().replace(/\W+/g, '-')
    await t.click(); await visit(page, user, `settings-tab-${label}`)
  }
  await visit(page, user, 'jira', '/jira')
  await ctx.close()
}
writeFileSync(`${outDir}/metrics.json`, JSON.stringify(results, null, 1))
await browser.close()
