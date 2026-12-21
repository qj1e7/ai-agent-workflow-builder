import troubleshooting from '@contracts/fixtures/troubleshooting/failure.json'
import missingRepo from '@contracts/fixtures/troubleshooting/missing-repo.json'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import draft from '../../../../contracts/fixtures/builder/use-case.draft.json'
import { ApiProvider } from '../../api/context'
import { keys } from '../../api/queries'
import { createDevSession } from '../../api/session'
import type { TroubleshootingOut, UseCaseView } from '../../api/types'
import { CHANGE_IT, N8N_STILL_RUNS, NOT_YET_NO_MODEL, OPERATORS_CHANGE, OPERATORS_REPORT, OPERATORS_RETRY, OPERATORS_TEST_AGAIN, StopAnswers, Troubleshooting } from './Outcome'
import type { Phase } from './runModel'

vi.mock('../home/HomeItem', () => ({
  RetryButton: ({ label }: { label: string }) => <button type="button">{label}</button>,
  TestAgainButton: ({ label, useCaseId }: { label: string; useCaseId: string }) => <button type="button" data-test-again={useCaseId}>{label}</button>,
}))
vi.mock('./ChangeIt', () => ({ CHANGE_IT: 'Change it', ChangeIt: ({ useCaseId }: { useCaseId: string }) => <button type="button" data-change-it={useCaseId}>Change it</button> }))
vi.mock('./Report', () => ({ ReportToSupport: ({ found }: { found: string }) => <div data-report="form" data-found={found}>Report to support form</div> }))

const ADVICE = troubleshooting as TroubleshootingOut
const nameOf = (id: string) => id

type Failed = Extract<Phase, { state: 'failed' }>
const failed = (over: Partial<Failed> = {}): Failed => ({
  state: 'failed',
  stage: 'working',
  reason: 'AgentError',
  retryable: true,
  message: 'UpstreamUnavailable: GitHub had a problem three times in a row. Then start a new run.',
  ...over,
})

const OPERATOR = { id: 'alice', name: 'Alice', operator: true }
const APPROVER = { id: 'bob', name: 'Bob', operator: false }

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()

function draw(failure: Failed, advice: TroubleshootingOut | undefined, me = OPERATOR, loading = false): string {
  return renderToStaticMarkup(<Troubleshooting runId="run_1" failure={failure} advice={advice} loading={loading} me={me} reports={[]} nameOf={nameOf} />)
}

const withAnswers = (over: Partial<TroubleshootingOut['answers']>, retry: TroubleshootingOut['answers']['retry']): TroubleshootingOut => ({
  ...ADVICE,
  answers: { ...ADVICE.answers, ...over, retry, next: retry.possible ? 'retry' : 'report' },
})

describe('the answer says one thing', () => {
  it('keeps uncertainty visible and offers a read-only check before continuing', () => {
    const advice = withAnswers({ what_affected: 'The ticket may exist.' }, { possible: true, asks_again: false })
    const failure = failed({ reason: 'WriteUnconfirmed', stage: 'acting', message: 'Check this Jira label.' })
    const html = renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
          <Troubleshooting runId="run_1" failure={failure} advice={advice} loading={false} me={OPERATOR} reports={[]} nameOf={nameOf} />
        </ApiProvider>
      </QueryClientProvider>,
    )
    expect(text(html.split('<details')[0] ?? '')).toContain('The ticket may exist.')
    expect(text(html)).toContain('Check Jira')
    expect(html).not.toContain('>Retry<')
    expect(html).not.toContain('Continue run')
    const other = draw(failure, advice, APPROVER)
    expect(other).toContain('An Operator can check Jira')
    expect(other).not.toContain('<button')
  })

  it('gives the cause in one sentence, then what to do in one, and no list of questions', () => {
    const html = draw(failed(), ADVICE)
    const lines = [...html.matchAll(/<div class="[^"]*answer[^"]*"[^>]*>([\s\S]*?)<\/div>/g)].flatMap((match) => [...(match[1] ?? '').matchAll(/<p[^>]*>([\s\S]*?)<\/p>/g)].map((line) => text(line[1] ?? '')))
    expect(lines).toEqual([ADVICE.answers.what_happened, ADVICE.answers.safe_to_retry])
    expect(html).not.toContain('<dt')
    expect(text(html)).not.toMatch(/What happened|Affected|Safe to retry/)
  })

  it('puts the next step under the answer', () => {
    const html = text(draw(failed(), ADVICE))
    expect(html.indexOf('Retry')).toBeGreaterThan(html.indexOf(ADVICE.answers.safe_to_retry))
  })

  it('keeps the failure text behind Details, in plain words without the error type, and every sentence the platform wrote', () => {
    const html = draw(failed({ message: 'UpstreamUnavailable: GitHub had a problem three times in a row. Start a new run.' }), ADVICE)
    const details = /<details[^>]*>([\s\S]*?)<\/details>/.exec(html)?.[1] ?? ''
    expect(text(details)).toContain('Details')
    expect(text(details)).toContain('GitHub had a problem three times in a row. Start a new run.')
    expect(html.replace(details, '')).not.toContain('GitHub had a problem')
    expect(html).not.toContain('UpstreamUnavailable')
  })

  it('says the troubleshooter’s one sentence as the cause, and keeps what it affected and the likely cause for Details', () => {
    const html = draw(failed(), ADVICE)
    const details = /<details[^>]*>([\s\S]*?)<\/details>/.exec(html)?.[1] ?? ''
    expect(html.replace(details, '')).toContain(ADVICE.answers.what_happened)
    expect(text(details)).toContain(ADVICE.answers.what_affected)
    expect(text(details)).toContain(ADVICE.advice.likely_cause)
  })
})

describe('the next step', () => {
  it('offers Retry the run to an Operator when the platform says the run can run again', () => {
    const html = draw(failed(), withAnswers({}, { possible: true, asks_again: true }))
    expect(html).toContain('>Retry<')
    expect(html).not.toContain('data-report')
  })

  it('says an Operator can retry, instead of showing a button an Approver cannot use', () => {
    const html = draw(failed(), withAnswers({}, { possible: true, asks_again: true }), APPROVER)
    expect(html).not.toContain('<button')
    expect(text(html)).toContain(OPERATORS_RETRY)
    expect(text(html)).toContain(ADVICE.answers.safe_to_retry)
  })

  it('shows an Approver the answers and a note, with no Report to support form, when the stop can’t be retried', () => {
    const html = draw(failed({ retryable: false }), withAnswers({ safe_to_retry: 'No. This kind of stop can’t be retried.' }, { possible: false, asks_again: false }), APPROVER)
    expect(html).not.toContain('data-report')
    expect(html).not.toContain('<button')
    expect(text(html)).toContain(OPERATORS_REPORT)
    expect(text(html)).toContain('No. This kind of stop can’t be retried.')
  })

  it('says Not yet, and holds Retry back, while no AI model is connected', () => {
    const html = renderToStaticMarkup(
      <Troubleshooting runId="run_1" failure={failed()} advice={ADVICE} loading={false} me={OPERATOR} reports={[]} nameOf={nameOf} modelOff />,
    )
    expect(text(html)).toContain(NOT_YET_NO_MODEL)
    expect(text(html)).not.toContain(ADVICE.answers.safe_to_retry)
    expect(html).not.toContain('<button')
  })

  it('offers Report to support, and no Retry, when the stop can’t be retried', () => {
    const html = draw(failed({ retryable: false }), withAnswers({}, { possible: false, asks_again: false }))
    expect(html).toContain('data-report')
    expect(html).not.toContain('<button')
  })

  /** Walk 4, major 3: a test run whose start the platform refused would be refused again, so Retry looped on the same failure. */
  const refusedStart = failed({ stage: 'pending', reason: 'DispatchFailed', retryable: false, message: 'n8n did not take the start: it changed.' })
  const nextIs = (next: TroubleshootingOut['answers']['next']): TroubleshootingOut => ({ ...ADVICE, answers: { ...ADVICE.answers, retry: { possible: false, asks_again: false }, next } })
  /** The run's workflow as the platform reads it, with whether a new test run would start (`test_run_refused`), or null while it loads. */
  const drawFor = (next: TroubleshootingOut['answers']['next'], me = OPERATOR, testRunRefused: { readonly refused: string | null } | 'loading' = { refused: null }, failure = refusedStart) => {
    const session = createDevSession(null)
    const queryClient = new QueryClient()
    if (testRunRefused !== 'loading') {
      queryClient.setQueryData(keys.useCase(session.cacheScope(), 'uc_1'), { ...(draft as UseCaseView), use_case_id: 'uc_1', test_run_refused: testRunRefused.refused })
    }
    return renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <Troubleshooting runId="run_1" useCaseId="uc_1" failure={failure} advice={nextIs(next)} loading={false} me={me} reports={[]} nameOf={nameOf} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
  }

  it('offers Check again, and neither Retry nor Report to support, when the platform names a new test run', () => {
    const html = drawFor('test_again')
    expect(html).toContain('data-test-again="uc_1"')
    expect(text(html)).toContain('Check again')
    expect(html).not.toContain('>Retry<')
    expect(html).not.toContain('data-report')
    expect(text(drawFor('test_again', APPROVER))).toContain(OPERATORS_TEST_AGAIN)
  })

  /** Test 21 (ADR 0061, amended 6 Dec 2026): the step shows only when the platform's check says the start would go. */
  it('says why in place of Check again when the platform says a new test run would make no run, with Deploy to live as the step', () => {
    const refused = 'Its last test was over 7 days ago. Deploy to live tests it again.'
    for (const me of [OPERATOR, APPROVER]) {
      const html = drawFor('test_again', me, { refused })
      expect(html).not.toContain('data-test-again')
      expect(text(html)).toContain(refused)
      expect(text(html)).not.toContain(OPERATORS_TEST_AGAIN)
      expect(html).not.toContain('data-report')
    }
    const loading = drawFor('test_again', OPERATOR, 'loading')
    expect(loading, 'no button before the platform has answered').not.toContain('data-test-again')
    expect(loading).not.toContain('data-report')
  })

  /** Walk 5 review, M1: n8n ends the execution a moment after the run stops, and a retry beside it would run twice. */
  it('waits for n8n to end the run, with neither Retry nor Report to support, while n8n still runs it', () => {
    const html = drawFor('wait')
    expect(html).not.toContain('data-report')
    expect(html).not.toContain('<button')
    expect(text(html)).toContain(N8N_STILL_RUNS)
  })

  /** Walk of 18 Dec: a run from 12 Dec offered Retry though the runs after it passed. */
  it('offers no step once a later run finished, for an Operator or an Approver', () => {
    for (const me of [OPERATOR, APPROVER]) {
      const html = drawFor('none', me)
      expect(html).not.toContain('<button')
      expect(html).not.toContain('data-report')
      expect(text(html)).not.toContain(OPERATORS_REPORT)
    }
  })

  it('offers Change it on the workflow’s page when the platform names a change', () => {
    const html = drawFor('change')
    expect(html).toContain('data-change-it="uc_1"')
    expect(html).not.toContain('href="/workflows/uc_1"')
    expect(text(html)).toContain(CHANGE_IT)
    expect(html).not.toContain('data-report')
    expect(text(drawFor('change', APPROVER))).toContain(OPERATORS_CHANGE)
  })

  it('never guesses What happened from the reason code while the troubleshooter has not answered', () => {
    const noStart = failed({ stage: 'pending', reason: 'DispatchFailed', retryable: false, message: 'n8n did not take the start: the workflow has no Start from the Portal block to start it' })
    for (const loading of [true, false]) {
      const html = draw(noStart, undefined, OPERATOR, loading)
      expect(text(html)).not.toMatch(/could not be reached/)
      expect(html, 'no answer is given until the troubleshooter gives one').not.toContain('<dt>What happened</dt>')
      expect(text(html), 'the failure text stays behind Details').toContain('the workflow has no Start from the Portal block to start it')
    }
  })

  it('sends support what the troubleshooter found and the failure text, and never a guess from the reason code', () => {
    const noStart = failed({ stage: 'pending', reason: 'DispatchFailed', retryable: false, message: 'n8n did not take the start: the workflow has no Start from the Portal block to start it' })
    const sent = (advice: TroubleshootingOut | undefined) => (/data-found="([^"]*)"/.exec(draw(noStart, advice, OPERATOR, advice === undefined))?.[1] ?? '').replaceAll('&#x27;', "'")
    const said = "The workflow has no Start from the Portal block, so the Portal couldn’t start it."
    const failureText = 'n8n did not take the start: the workflow has no Start from the Portal block to start it.'
    expect(sent(withAnswers({ what_happened: said }, { possible: false, asks_again: false }))).toBe(`${said} ${failureText}`)
    expect(sent(undefined), 'before the troubleshooter answers, only the failure text').toBe(failureText)
  })

  it('waits for the platform’s check before it offers Retry, and offers Report at once for a stop that can’t be retried', () => {
    const waiting = draw(failed({ retryable: true }), undefined, OPERATOR, true)
    expect(waiting).not.toContain('>Retry<')
    expect(waiting).not.toContain('data-report')
    expect(draw(failed({ retryable: false }), undefined, OPERATOR, true)).toContain('data-report')
    expect(text(draw(failed(), undefined, OPERATOR, true))).toContain('The AI troubleshooter is looking at what happened.')
  })

  /** Walk 5, M3-14: the stop allowed a retry and the page offered one, while the press refused it, as the test run’s draft had moved. */
  it('takes Retry from the platform’s check, not the stop, so a retry the press would refuse is never offered', () => {
    const allowed = failed({ stage: 'pending', reason: 'DispatchFailed', retryable: true })
    const html = drawFor('test_again', OPERATOR, { refused: null }, allowed)
    expect(html).not.toContain('>Retry<')
    expect(html).toContain('data-test-again="uc_1"')
  })

  it('says the platform’s No, not Not yet, when its check refuses a retry while no AI model is connected', () => {
    const refused = nextIs('report')
    const no = { ...refused, answers: { ...refused.answers, safe_to_retry: 'No. The workflow changed in n8n.' } }
    const html = text(renderToStaticMarkup(<Troubleshooting runId="run_1" failure={failed()} advice={no} loading={false} me={OPERATOR} reports={[]} nameOf={nameOf} modelOff />))
    expect(html).toContain('No. The workflow changed in n8n.')
    expect(html).not.toContain(NOT_YET_NO_MODEL)
  })

  it('shows the platform’s Safe to retry whole, including what to do instead of a retry', () => {
    const said = 'No. This kind of stop can’t be retried. Ask an Admin to fix it, then start a new run. Check Jira first.'
    const html = text(draw(failed({ stage: 'working', retryable: false }), withAnswers({ safe_to_retry: said }, { possible: false, asks_again: false })))
    expect(html).toContain(said)
  })

  it('says workflow, not template, in Safe to retry', () => {
    const said = 'No. This kind of stop can’t be retried. Ask an Admin to add the binding to the template, then start a new run.'
    const html = text(draw(failed({ retryable: false }), withAnswers({ safe_to_retry: said }, { possible: false, asks_again: false })))
    expect(html).toContain('add the binding to the workflow, then start a new run.')
    expect(html).not.toContain('template')
  })
})

describe('a repository GitHub does not have', () => {
  // Re-check of dadc3812: the run failed as one to retry, so a Retry button sat under "Safe to retry? No". The platform's one fact is the run's retryable.
  const advice = missingRepo as TroubleshootingOut
  const stop = failed(advice.failure)

  it('offers no Retry, and says a retry is not safe, from the run the platform failed', () => {
    expect(stop.retryable).toBe(false)
    const html = draw(stop, advice)
    expect(html).not.toContain('>Retry<')
    expect(html).toContain('data-report')
    expect(advice.answers.safe_to_retry).toMatch(/^No\. /)
    expect(text(html)).toContain(advice.answers.safe_to_retry)
    expect(text(html).replaceAll('&quot;', '"')).toContain(advice.answers.what_happened)
  })

  it('holds Retry back before the troubleshooter answers too', () => {
    expect(draw(stop, undefined, OPERATOR, true)).not.toContain('>Retry<')
  })
})

describe('the note before the troubleshooter answers, inside its own named card', () => {
  const inCard = (loading: boolean) => text(renderToStaticMarkup(<StopAnswers failure={failed()} advice={undefined} loading={loading} safeId="s" named />))

  it('does not say the name again', () => {
    expect(inCard(true)).toMatch(/^Looking at what happened\. /)
    expect(inCard(false)).toMatch(/^Could not explain this one\. /)
    expect(inCard(true)).not.toContain('AI troubleshooter')
  })
})
