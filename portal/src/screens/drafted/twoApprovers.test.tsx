import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import one from '../../../../contracts/fixtures/builder/deploy-approval.bob.json'
import first from '../../../../contracts/fixtures/builder/deploy-approval.first-of-two.json'
import second from '../../../../contracts/fixtures/builder/deploy-approval.second-of-two.json'
import wasFirst from '../../../../contracts/fixtures/builder/deploy-approval.you-were-first.json'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import tooFew from '../../../../contracts/fixtures/builder/drafted.too-few-approvers.json'
import two from '../../../../contracts/fixtures/builder/drafted.two-approvers.json'
import twoOff from '../../../../contracts/fixtures/builder/drafted.two-approvers-off.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { DeployApprovalView, DraftedWorkflowView } from '../../api/types'
import { approvesLine } from '../home/approves'
import { DeployApproval } from './DeployApprovalPage'
import { APPROVAL_OFF_WORDS, APPROVE_AND_DEPLOY, APPROVE_THEN_ANOTHER, deployLines, deployWords, needsWords, riskyWords } from './drafted'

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

  it('still says what is high risk while approval is off', () => {
    expect(deployWords(draft(twoOff))).toBe(`${APPROVAL_OFF_WORDS} High risk: ${DELETES}.`)
  })

  it('says nothing of it once a check stopped, since checking again needs no new yes', () => {
    const stopped = { ...draft(two), deploy: { ...page(one).deploy!, state: 'test_failed' as const, words: 'It stopped.' } }
    expect(deployWords(stopped)).not.toContain('two Approvers')
  })

  it('names three blocks, then counts the rest', () => {
    const block = (name: string) => ({ block: name, kind: 'access' as const, words: 'changes who has access' })
    const said = (names: string[]) => needsWords({ approvers: 2, high_risk: names.map(block), too_few: false })
    expect(said(['A', 'B'])).toBe('It needs two Approvers, because “A” changes who has access and “B” changes who has access.')
    expect(said(['A', 'B', 'C', 'D', 'E'])).toContain('“C” changes who has access, and 2 more.')
  })
})

describe('the Approves row', () => {
  it('says two Approvers when the version needs them', () => {
    expect(approvesLine(false, [], 2)).toBe('Two Approvers, one after the other, before it goes live. Its runs ask nobody.')
    expect(approvesLine(false, [], 1)).toBe('An Approver, once, before it goes live. Its runs ask nobody.')
    expect(approvesLine(false, [])).toBe('An Approver, once, before it goes live. Its runs ask nobody.')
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
