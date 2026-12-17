import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import one from '../../../../contracts/fixtures/builder/deploy-approval.bob.json'
import first from '../../../../contracts/fixtures/builder/deploy-approval.first-of-two.json'
import second from '../../../../contracts/fixtures/builder/deploy-approval.second-of-two.json'
import wasFirst from '../../../../contracts/fixtures/builder/deploy-approval.you-were-first.json'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import byRisk from '../../../../contracts/fixtures/builder/drafted.by-risk.json'
import deployedReads from '../../../../contracts/fixtures/builder/drafted.deployed-reads.json'
import readsOnly from '../../../../contracts/fixtures/builder/drafted.reads-only.json'
import nobodyElse from '../../../../contracts/fixtures/builder/drafted.nobody-else.json'
import tooFew from '../../../../contracts/fixtures/builder/drafted.too-few-approvers.json'
import two from '../../../../contracts/fixtures/builder/drafted.two-approvers.json'
import twoOff from '../../../../contracts/fixtures/builder/drafted.two-approvers-off.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { DeployApprovalView, DeployNeedsView, DraftedWorkflowView } from '../../api/types'
import { approvesLine } from '../home/approves'
import { DeployApproval } from './DeployApprovalPage'
import { APPROVAL_OFF_WORDS, APPROVE_AND_DEPLOY, APPROVE_THEN_ANOTHER, deployLines, deployWords, goesAtOnce, LIVE_UNASKED, needsWords, READS_ONLY_WORDS, riskyWords } from './drafted'

type RiskReason = DeployNeedsView['reasons'][number]

/** ADR 0070, section 3: a version that deletes something or changes who has access needs two different Approvers. */
const DELETES = '“Delete the old ticket” deletes something'
const NEEDS_TWO = `It needs two Approvers, because ${DELETES}.`
const draft = (fixture: unknown) => fixture as DraftedWorkflowView
const page = (fixture: unknown) => fixture as DeployApprovalView

function text(view: DeployApprovalView): string {
  const html = renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <DeployApproval view={view} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
  return html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
}

describe('a draft, before anyone presses', () => {
  it('says it needs two Approvers, and which block is why', () => {
    expect(deployLines(draft(two)).map((line) => line.words)).toEqual([NEEDS_TWO])
  })

  it('says nothing for a draft one Approver decides', () => {
    expect(deployLines(draft(ready))).toEqual([])
  })

  it('says who could approve it when too few can, and counts two once', () => {
    expect(deployWords(draft(tooFew))).toBe(`${DELETES}. This needs two Approvers who didn’t make it. Only Bob can approve it. Ask an Admin to add an Approver.`)
  })

  it('says nobody else can approve it when its maker and the person here are the only two Approvers (ADR 0076)', () => {
    expect(deployWords(draft(nobodyElse))).toBe('Nobody else can approve this. Ask an Admin to add an Approver.')
  })

  it('still says what is high risk while approval is off', () => {
    expect(deployWords(draft(twoOff))).toBe(`${APPROVAL_OFF_WORDS} High risk: ${DELETES}.`)
  })

  it('says nothing of it once a check stopped, since checking again needs no new yes', () => {
    const stopped = { ...draft(two), deploy: { ...page(one).deploy!, state: 'test_failed' as const, words: 'It stopped.' } }
    expect(deployWords(stopped)).not.toContain('two Approvers')
  })

  it('names three blocks, then counts the rest', () => {
    const block = (about: string) => ({ about, because: 'access' as const, words: 'changes who has access' })
    const said = (names: string[]) => needsWords({ approvers: 2, choice: 'always_ask', level: 'high', reasons: names.map(block), too_few: false })
    expect(said(['A', 'B'])).toBe('It needs two Approvers, because “A” changes who has access and “B” changes who has access.')
    expect(said(['A', 'B', 'C', 'D', 'E'])).toContain('“C” changes who has access, and 2 more.')
  })
})

describe('a draft under Ask by risk', () => {
  const because = (reason: RiskReason) => needsWords({ approvers: 1, choice: 'ask_by_risk', level: 'normal', reasons: [reason], too_few: false })

  it('says why one that only reads goes live without an Approver, and its button deploys it', () => {
    expect(deployLines(draft(readsOnly)).map((line) => line.words)).toEqual([READS_ONLY_WORDS])
    expect(goesAtOnce(draft(readsOnly))).toBe(true)
  })

  it('says why any other waits, with the first thing that isn’t a read', () => {
    expect(deployLines(draft(byRisk)).map((line) => line.words)).toEqual(['It needs an Approver, because “Create ticket” changes something.'])
    expect(goesAtOnce(draft(byRisk))).toBe(false)
  })

  it('names a system without quotes, and Teams posts by its own words', () => {
    expect(because({ about: 'GitHub', because: 'connected_by_a_party', words: 'was connected by someone who worked on this' })).toBe(
      'It needs an Approver, because GitHub was connected by someone who worked on this.',
    )
    expect(because({ about: null, because: 'tell_not_connected', words: 'Teams posts isn’t set up yet' })).toBe('It needs an Approver, because Teams posts isn’t set up yet.')
  })

  it('explains nothing under Always ask, where every version needs one', () => {
    expect(needsWords({ ...draft(byRisk).needs!, choice: 'always_ask' })).toBeNull()
  })

  it('says it went live without an Approver, and why, once it is on', () => {
    expect(deployWords(draft(deployedReads))).toContain(`${LIVE_UNASKED} The check passed, so it’s live.`)
  })
})

describe('the Approves row', () => {
  it('says two Approvers when the version needs them', () => {
    expect(approvesLine(draft(two), [])).toBe('Two Approvers, one after the other, before it goes live. Its runs ask nobody.')
    expect(approvesLine(draft(ready), [])).toBe('An Approver, once, before it goes live. Its runs ask nobody.')
    expect(approvesLine({ approval_off: false }, [])).toBe('An Approver, once, before it goes live. Its runs ask nobody.')
  })

  it('says nobody, and why, when nobody has to', () => {
    expect(approvesLine(draft(readsOnly), [])).toBe('Nobody. It only reads and reports.')
    expect(approvesLine({ approval_off: true, needs: draft(readsOnly).needs ?? null }, [])).toBe('Nobody. Approval is off.')
    expect(approvesLine({ approval_off: true }, [{ kept: true }])).toBe('Nobody before it goes live. Approval is off. Then any Approver except you, on each run.')
  })
})

describe('the Approver’s page', () => {
  it('tells the first Approver a second comes next, on the button itself', () => {
    const words = text(page(first))
    expect(words).toContain(`High risk: ${DELETES}. It needs two Approvers. ${APPROVE_THEN_ANOTHER}`)
    expect(words).not.toContain(APPROVE_AND_DEPLOY)
  })

  it('tells the second who approved first, and their button deploys it', () => {
    const words = text(page(second))
    expect(words).toContain(`High risk: ${DELETES}. Dan approved it first. ${APPROVE_AND_DEPLOY}`)
    expect(words).not.toContain(APPROVE_THEN_ANOTHER)
  })

  it('tells whoever approved first that it waits, with no button', () => {
    const words = text(page(wasFirst))
    expect(words).toContain('You approved it. It waits for a second Approver.')
    expect(words).not.toContain(APPROVE_THEN_ANOTHER)
    expect(words).not.toContain(APPROVE_AND_DEPLOY)
  })

  it('never says nothing looks risky for one that deletes, whoever reads it', () => {
    for (const fixture of [first, second, wasFirst]) expect(text(page(fixture))).not.toContain(riskyWords(0))
    expect(text(page(one))).toContain(riskyWords(0))
  })

  it('names both once it is approved', () => {
    const view = page(second)
    const done = { ...view, you_can_decide: false, after_yes: { state: 'live' as const, words: 'Version 2 is live.' }, approval: { ...view.approval, status: 'approved' as const, approved_by: ['Dan', 'Bob'], decided_by: 'Bob' } }
    expect(text(done)).toContain('Approved by Dan and Bob.')
  })

  it('reads as it did for a version one Approver decides', () => {
    const words = text(page(one))
    expect(words).toContain(APPROVE_AND_DEPLOY)
    expect(words).not.toContain('two Approvers')
  })
})
