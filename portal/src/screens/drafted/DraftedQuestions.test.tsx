import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import sandboxOpen from '../../../../contracts/fixtures/builder/drafted.sandbox-open.json'
import question from '../../../../contracts/fixtures/builder/drafted.question.json'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import defaults from '../../../../contracts/fixtures/builder/drafted.defaults.json'
import defaultsTwo from '../../../../contracts/fixtures/builder/drafted.defaults-two.json'
import linked from '../../../../contracts/fixtures/builder/drafted.link.json'
import answerLink from '../../../../contracts/fixtures/builder/drafted.answer.link.json'
import { ApiProvider } from '../../api/context'
import { draftedKey, useAnswerDrafted, useDoneInN8n, useEditInN8n, useStartDrafting, useStopInN8n } from '../../api/draftedQueries'
import { createDevSession } from '../../api/session'
import type { DraftedWorkflowView, DraftSettingView } from '../../api/types'
import { ChatProvider } from '../home/ChatProvider'
import { threadReducer, EMPTY } from '../home/threadState'
import { DraftedCard } from './DraftedCard'
import { AnswerPicks } from './DraftedSettings'
import { draftedPill, inN8nWords, questionOf, typedPlaceholder } from './drafted'

const scope = createDevSession(null).cacheScope()
const QUESTION = question as DraftedWorkflowView
const READY = ready as DraftedWorkflowView
const DEFAULTS = defaults as DraftedWorkflowView
const LINKED = linked as DraftedWorkflowView
const IN_N8N = sandboxOpen as DraftedWorkflowView

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<(?:button|a)\b[^>]*>([\s\S]*?)<\/(?:button|a)>/g)].map((m) => text(m[1] ?? ''))

function within(node: ReactNode, queryClient = new QueryClient(), platform: (request: Request) => Response = () => json({})): string {
  const answer = (input: RequestInfo | URL, init?: RequestInit) => Promise.resolve(platform(new Request(input, init)))
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={answer} origin="http://portal.test" baseUrl="http://portal.test">
        <MemoryRouter>
          <ChatProvider>{node}</ChatProvider>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const card = (view: DraftedWorkflowView, revision = view.card_revision) => {
  const queryClient = new QueryClient()
  queryClient.setQueryData(draftedKey(scope, view.drafted_id), view)
  return within(<DraftedCard draftedId={view.drafted_id} revision={revision} />, queryClient)
}

const withSetting = (view: DraftedWorkflowView, id: string, change: Partial<DraftSettingView>): DraftedWorkflowView => ({
  ...view,
  settings: view.settings.map((setting) => (setting.id === id ? { ...setting, ...change } : setting)),
})

describe('what came back from n8n that did not count', () => {
  it('says each one on the card, above the question it asks again', () => {
    const said = 'You typed “#random” in n8n for “Slack channel”, but that isn’t a Slack channel the platform’s key can see. So it’s asked again.'
    const html = card({ ...QUESTION, notes: [said] })
    expect(html).toContain('data-n8n-notes')
    expect(text(html)).toContain('You typed “#random” in n8n for “Slack channel”')
    expect(text(html).indexOf('You typed')).toBeLessThan(text(html).indexOf('Mondays, at what time?'))
  })

  it('says nothing when everything counted', () => {
    expect(card(QUESTION)).not.toContain('data-n8n-notes')
  })
})

describe('the question a draft asks', () => {
  it('asks the run time first, with a button for each time and one to type a time', () => {
    const html = card(QUESTION)
    expect(text(html)).toContain('When Mondays, at what time?')
    expect(buttons(html)).toEqual(expect.arrayContaining(['8:00', '9:00', '13:00', '17:00', 'Type a time']))
    expect(text(html)).not.toContain('Who approves')
    expect(buttons(html)).not.toContain('Send for approval')
    expect(text(html)).toContain('Answer this question, then 1 more')
    expect(html).not.toContain('disabled')
  })

  it('asks one question at a time, the one the platform names', () => {
    const second = { ...withSetting(QUESTION, 'run_time', { mark: 'filled', value: 'every Monday at 9:00', said: 'You chose' }), question: 'approvers' }
    expect(questionOf(second)?.id).toBe('approvers')
    const html = card(second)
    expect(text(html)).toContain('Approval from Who approves “Make the ticket” on each run?')
    expect(buttons(html)).toContain('Any Approver on the team')
    expect(buttons(html)).not.toContain('Type a time')
  })

  it('asks nothing, and offers Deploy to live, once nothing is needed', () => {
    const html = card(READY)
    expect(html).not.toContain('aria-label="Settings"')
    expect(buttons(html)).toContain('Send for approval')
  })

  it('asks nothing of a draft that is waiting for a yes', () => {
    const html = card({ ...QUESTION, state: 'waiting' })
    expect(text(html)).not.toContain('Mondays, at what time?')
  })

  it('reads the typed time with its own words in the box', () => {
    expect(typedPlaceholder('run_time')).toBe('Like 7:45 or 6pm')
    expect(typedPlaceholder('repository')).toBe('Type it here')
  })
})

describe('where a Tell posts', () => {
  const where = (change: Partial<DraftSettingView>): DraftedWorkflowView => ({
    ...READY,
    settings: [
      ...READY.settings,
      { ...READY.settings[0]!, id: 'tell:Tell me', kind: 'tell', key: 'Posts to', label: [{ text: 'Where it posts ', quoted: false }, { text: 'Tell me', quoted: true }], value: 'The team’s Teams channel', mark: 'guessed', said: 'I guessed', question: 'Where should “Tell me” post?', choices: [], typed: null, waits: null, how: null, name: null, linkable: false, ...change },
    ],
  })

  it('shows the Planner’s pick as a guess, with Change opening only the places it can post to', () => {
    const choices = [
      { value: 'channel', label: 'The team’s Teams channel' },
      { value: 'email', label: 'The team’s email list' },
    ]
    const view = where({ choices })
    expect(text(card(view))).toContain('Posts to The team’s Teams channel I guessed. Change')
    const setting = view.settings.find((one) => one.kind === 'tell')!
    expect(buttons(within(<AnswerPicks view={view} setting={setting} />))).toEqual(['The team’s Teams channel', 'The team’s email list'])
  })

  it('keeps the row, with Change, once the place came from the person’s words or their choice', () => {
    const choices = [
      { value: 'channel', label: 'The team’s Teams channel' },
      { value: 'email', label: 'The team’s email list' },
    ]
    const html = card(where({ choices, mark: 'filled', how: 'words', said: 'From Alice’s words' }))
    expect(text(html)).toContain('Posts to The team’s Teams channel From Alice’s words. Change')
    expect(html).toContain('aria-label="Change Posts to"')
    expect(html.match(/>Posts to</g), 'one row, not a second as a guess').toHaveLength(1)
  })

  it('says why there is nothing else to pick, in place of a Change that would open nothing', () => {
    const waits = 'Teams is the only place it can post until an Admin adds the team’s emails to Tell posts, under Teams posts in Settings.'
    const html = card(where({ waits }))
    expect(text(html)).toContain(`Posts to The team’s Teams channel I guessed. ${waits}`)
    expect(html).not.toContain('aria-label="Change Posts to"')
  })
})

describe('team defaults and a pasted link', () => {
  it('gathers every default into one Defaults row, one chip each, and keeps the other guesses apart', () => {
    const html = card(DEFAULTS)
    expect(text(html)).toContain('Defaults Filled in from your team’s defaults. Change any of them.')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Jira MOCK', 'Approval from Any Approver on the team']))
    expect(html.match(/aria-label="Guess"/g)).toHaveLength(1)
    expect(html).not.toContain('aria-label="Change Jira"')
    const other = card(withSetting(DEFAULTS, 'run_time', { mark: 'guessed', how: null, said: 'I guessed' }))
    expect(other.match(/aria-label="Guess"/g)).toHaveLength(2)
    expect(text(other)).toContain('When every Monday at 9:00 I guessed. Change')
  })

  it('shows 2 Approvers, one after the other as a team default, and offers it beside Any Approver on the team', () => {
    const view = defaultsTwo as DraftedWorkflowView
    const setting = view.settings.find((one) => one.id === 'approvers')!
    expect(setting.how).toBe('default')
    const html = card(view)
    expect(text(html)).toContain('Filled in from your team’s defaults.')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Approval from 2 Approvers, one after the other']))
    const picks = within(<AnswerPicks view={view} setting={setting} />)
    expect(buttons(picks)).toEqual(expect.arrayContaining(['Any Approver on the team', '2 Approvers, one after the other']))
  })

  it('shows a guess in the platform’s own words, not a fixed line', () => {
    const html = card(withSetting(READY, 'run_time', { mark: 'guessed', said: 'Read from n8n' }))
    expect(text(html)).toContain('Read from n8n. Change')
    expect(text(html)).not.toContain('I guessed.')
  })

  it('shows a place from a link on its own row, with its name, where it came from and Change', () => {
    const html = card(LINKED)
    expect(text(html)).toContain('GitHub GitHub repository: langchain-ai/langgraph From your link. Change')
    expect(html).toContain('aria-label="Filled in"')
    expect(html).toContain('aria-label="Change GitHub"')
    const named = card(withSetting(LINKED, 'repository', { name: 'Release notes' }))
    expect(text(named)).toContain('GitHub repository: Release notes')
  })

  it('offers Paste a link only on a setting that is a place', () => {
    const asking = { ...DEFAULTS, question: 'repository', settings: DEFAULTS.settings.map((one) => (one.id === 'repository' ? { ...one, mark: 'needed' as const, value: null, how: null } : one)) }
    const html = card(asking)
    expect(buttons(html)).toEqual(expect.arrayContaining(['langchain-ai/langgraph', 'Type one', 'Paste a link']))
    expect(html).toMatch(/aria-expanded="false"[^>]*>Paste a link/)
    const time = card(QUESTION)
    expect(buttons(time)).not.toContain('Paste a link')
  })
})

describe('a guess, and a setting that waits', () => {
  it('shows a guess as a guess, with a Change button that names its setting', () => {
    const html = card(withSetting(READY, 'run_time', { mark: 'guessed', said: 'I guessed' }))
    expect(text(html)).toContain('When every Monday at 9:00 I guessed. Change')
    expect(html).toContain('aria-label="Change When"')
    expect(html).toContain('aria-expanded="false"')
  })

  it('shows a needed setting that waits with its reason and nothing to press', () => {
    const key: DraftSettingView = {
      id: 'key',
      kind: 'key',
      key: 'Key',
      label: [{ text: 'The Jira write key', quoted: true }],
      value: null,
      mark: 'needed',
      said: 'Needed',
      question: 'Which key should it write with?',
      choices: [],
      typed: null,
      waits: 'Waits until an Admin adds a Jira write key in Settings.',
      how: null,
      name: null,
      linkable: false,
    }
    const html = card({ ...READY, settings: [...READY.settings, key], question: null, needed: 1, can_deploy: false, why_not_deploy: 'Waiting for an Operator to add a key' })
    expect(text(html)).toContain('Key “The Jira write key” Waits until an Admin adds a Jira write key in Settings.')
    expect(text(html)).toContain('Waiting for an Operator to add a key')
    expect(buttons(html)).not.toContain('Send for approval')
  })
})

describe('Edit in the sandbox', () => {
  it('shows only when the platform says this person can', () => {
    expect(buttons(card(READY))).toContain('Edit in the sandbox')
    expect(buttons(card({ ...READY, can_edit_in_n8n: false }))).not.toContain('Edit in the sandbox')
  })

  it('shows the person who opened it Done as the one button, with the editor link and Stop editing in More, in place of Send and Ask for a change', () => {
    const html = card(IN_N8N)
    expect(text(html)).toContain('Revision 2 Draft')
    expect(text(html)).toContain('Carol has it open in n8n, with practice keys only.')
    expect(buttons(html)).toEqual(['Done in n8n', 'More'])
    expect(text(html)).not.toContain('Answer')
  })

  it('says which n8n login Open n8n uses, and nothing when the login is unknown', () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(draftedKey(scope, IN_N8N.drafted_id), IN_N8N)
    queryClient.setQueryData(['n8n-login', scope], 'dana.n8ntest@example.test')
    const html = within(<DraftedCard draftedId={IN_N8N.drafted_id} revision={IN_N8N.card_revision} />, queryClient)
    expect(text(html)).toContain('Opens in n8n as dana.n8ntest@example.test.')
    queryClient.setQueryData(['n8n-login', scope], null)
    const unknown = within(<DraftedCard draftedId={IN_N8N.drafted_id} revision={IN_N8N.card_revision} />, queryClient)
    expect(unknown).toContain('Done in n8n')
    expect(text(unknown)).not.toMatch(/Opens in n8n as/)
  })

  it('tells anyone else who has it open, with no buttons for it', () => {
    const html = card({ ...IN_N8N, in_n8n: { ...IN_N8N.in_n8n!, editor_url: null } })
    expect(text(html)).toContain('Carol has it open in the sandbox.')
    expect(buttons(html), 'nothing for its author to press').toEqual([])
  })

  it('reads Draft on its pill, and its card says it is open', () => {
    expect(draftedPill('draft')).toEqual({ label: 'Draft', tone: 'quiet' })
    expect(inN8nWords(READY)).toBeNull()
  })
})

describe('which card shows the newest view', () => {
  it('shows the newest view on a card for the revision that started it, headed with the newest revision', () => {
    const html = card({ ...READY, revision: 3, card_revision: 1 }, 1)
    expect(text(html)).toContain('Revision 3 Draft')
    expect(text(html)).not.toContain('is below')
  })

  it('settles a card once a newer card started, naming that card’s revision', () => {
    const html = card({ ...READY, revision: 4, card_revision: 3 }, 1)
    expect(text(html)).toContain('Revision 1. Revision 3 is below.')
    expect(buttons(html)).toEqual([])
  })

  it('puts a new card in the thread, with no message of theirs before it', () => {
    const next = threadReducer(EMPTY, { type: 'draft_card', draftedId: 'dw_1', revision: 3 })
    expect(next.messages).toEqual([{ kind: 'drafted', id: 1, draftedId: 'dw_1', revision: 3 }])
  })
})

describe('the answers it sends', () => {
  async function run<T>(use: () => { mutateAsync: (input: never) => Promise<unknown> } & T, call: (probe: T) => Promise<unknown>, platform: (request: Request) => Response) {
    const queryClient = new QueryClient()
    let probe: T | undefined
    function Probe() {
      probe = use()
      return null
    }
    within(<Probe />, queryClient, platform)
    const result = await call(probe as T).then(
      (value) => ({ value, error: null }),
      (error: unknown) => ({ value: null, error }),
    )
    return { queryClient, result }
  }

  it('sends the link and nothing else, and keeps the new view', async () => {
    const seen: Promise<unknown>[] = []
    const { queryClient, result } = await run(
      () => useAnswerDrafted('dw_01JDRAFTRELEASE'),
      (probe) => probe.mutateAsync({ revision: 2, setting: 'repository', link: 'https://github.com/langchain-ai/langgraph' }),
      (request) => {
        seen.push(request.clone().json())
        return json({ ...LINKED, revision: 3 })
      },
    )
    expect(result.error).toBeNull()
    await expect(seen[0]).resolves.toEqual({ revision: 2, setting: 'repository', link: 'https://github.com/langchain-ai/langgraph' })
    expect(answerLink).toMatchObject({ setting: 'repository', link: 'https://github.com/langchain-ai/langgraph' })
    expect(queryClient.getQueryData(draftedKey(scope, 'dw_01JDRAFTRELEASE'))).toEqual({ ...LINKED, revision: 3 })
  })

  it('refuses a link with the platform’s words', async () => {
    const { result } = await run(
      () => useAnswerDrafted('dw_01JDRAFTRELEASE'),
      (probe) => probe.mutateAsync({ revision: 2, setting: 'repository', link: 'https://example.com/x' }),
      () => json({ detail: 'I couldn’t find a GitHub repository in that link.' }, 409),
    )
    expect(result.error).toBeTruthy()
  })

  it('sends the revision, the setting and one choice, and keeps the new view', async () => {
    const taken = { ...READY, revision: 3 }
    const seen: { path: string; body: Promise<unknown> }[] = []
    const { queryClient, result } = await run(
      () => useAnswerDrafted('dw_01JDRAFTRELEASE'),
      (probe) => probe.mutateAsync({ revision: 2, setting: 'run_time', choice: '09:00' }),
      (request) => {
        seen.push({ path: new URL(request.url).pathname, body: request.clone().json() })
        return json(taken)
      },
    )
    expect(result.error).toBeNull()
    expect(seen[0]?.path).toBe('/api/v1/drafted-workflows/dw_01JDRAFTRELEASE/answers')
    await expect(seen[0]?.body).resolves.toEqual({ revision: 2, setting: 'run_time', choice: '09:00' })
    expect(queryClient.getQueryData(draftedKey(scope, 'dw_01JDRAFTRELEASE'))).toEqual(taken)
  })

  it('starts the drafter with the words unchanged, under the press’s own key', async () => {
    const words = 'Every Monday,  email the release notes to the team '
    const seen: { path: string; key: string | null; body: Promise<unknown> }[] = []
    const { result } = await run(
      () => useStartDrafting(),
      (probe) => probe.mutateAsync({ words, idempotencyKey: 'press-1' }),
      (request) => {
        seen.push({ path: `${request.method} ${new URL(request.url).pathname}`, key: request.headers.get('Idempotency-Key'), body: request.clone().json() })
        return json(READY)
      },
    )
    expect(result.error).toBeNull()
    expect(seen.map((one) => [one.path, one.key])).toEqual([['POST /api/v1/drafted-workflows', 'press-1']])
    await expect(seen[0]?.body).resolves.toEqual({ words })
  })

  it('opens it in n8n with the revision, and reads it back with no body', async () => {
    const paths: string[] = []
    const platform = (request: Request) => {
      paths.push(`${request.method} ${new URL(request.url).pathname}`)
      return json(IN_N8N)
    }
    await run(() => useEditInN8n('dw_01JDRAFTRELEASE'), (probe) => probe.mutateAsync(2), platform)
    await run(() => useDoneInN8n('dw_01JDRAFTRELEASE'), (probe) => probe.mutateAsync(undefined as never), platform)
    await run(() => useStopInN8n('dw_01JDRAFTRELEASE'), (probe) => probe.mutateAsync(undefined as never), platform)
    expect(paths).toEqual([
      'POST /api/v1/drafted-workflows/dw_01JDRAFTRELEASE/n8n',
      'POST /api/v1/drafted-workflows/dw_01JDRAFTRELEASE/n8n/done',
      'POST /api/v1/drafted-workflows/dw_01JDRAFTRELEASE/n8n/stop',
    ])
  })

  it('refuses with the platform’s words, which stay under the box', async () => {
    const { result } = await run(
      () => useAnswerDrafted('dw_01JDRAFTRELEASE'),
      (probe) => probe.mutateAsync({ revision: 2, setting: 'run_time', typed: '9' }),
      () => json({ detail: 'I couldn’t read a time in that. Try 7:45 or 6pm.' }, 409),
    )
    expect(result.error).toBeTruthy()
  })
})
