import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import cant from '../../../../contracts/fixtures/planner/answer.cant.json'
import checkLeftover from '../../../../contracts/fixtures/planner/answer.check_workflows.leftover.json'
import ownTime from '../../../../contracts/fixtures/planner/answer.watchlist.own_time.json'
import statuses from '../../../../contracts/fixtures/watchlist/statuses.json'
import heldSchedule from '../../../../contracts/fixtures/watchlist/schedule.held.json'
import offline from '../../../../contracts/fixtures/planner/answer.offline.json'
import offlineTooSlow from '../../../../contracts/fixtures/planner/answer.offline.too_slow.json'
import offlineTrouble from '../../../../contracts/fixtures/planner/answer.offline.trouble.json'
import modelFailing from '../../../../contracts/fixtures/planner/answer.offline.model_failing.json'
import modelFailingBob from '../../../../contracts/fixtures/planner/answer.offline.model_failing.bob.json'
import part from '../../../../contracts/fixtures/planner/answer.part.json'
import question from '../../../../contracts/fixtures/planner/answer.question.json'
import refused from '../../../../contracts/fixtures/planner/answer.refused.json'
import refusedSwitch from '../../../../contracts/fixtures/planner/answer.refused.switch.json'
import setupCard from '../../../../contracts/fixtures/planner/answer.setup_card.json'
import setupNoStep from '../../../../contracts/fixtures/planner/answer.setup_card.no_step.json'
import setupClash from '../../../../contracts/fixtures/planner/answer.setup_card.clash.json'
import setupCross from '../../../../contracts/fixtures/planner/answer.setup_card.cross.json'
import aliceHome from '../../../../contracts/fixtures/builder/home.alice.json'
import bobHome from '../../../../contracts/fixtures/builder/home.bob.json'
import stoppedUseCase from '../../../../contracts/fixtures/builder/use-case.stopped.json'
import decisionsOfBob from '../../../../contracts/fixtures/approvals/decisions.bob.json'
import bobApproval from '../../../../contracts/fixtures/approvals/apr_01JB8.bob.json'
import noDecisions from '../../../../contracts/fixtures/approvals/decisions.none.json'
import people from '../../../../contracts/fixtures/people/list.json'
import troubleshooting from '../../../../contracts/fixtures/troubleshooting/failure.json'
import operatorsReply from '../../../../contracts/fixtures/planner/answer.operators.json'
import needsMeOperators from '../../../../contracts/fixtures/planner/answer.needs_me.operators.json'
import decidedReply from '../../../../contracts/fixtures/planner/answer.decided.json'
import decidedDeclines from '../../../../contracts/fixtures/planner/answer.decided.declines.json'
import decideReply from '../../../../contracts/fixtures/planner/answer.decide.json'
import decideQuestion from '../../../../contracts/fixtures/planner/answer.decide.question.json'
import pauseReply from '../../../../contracts/fixtures/planner/answer.pause.json'
import pauseChoices from '../../../../contracts/fixtures/planner/answer.pause.choices.json'
import resumeReply from '../../../../contracts/fixtures/planner/answer.resume.json'
import capabilities from '../../../../contracts/fixtures/planner/capabilities.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import runFailure from '../../../../contracts/fixtures/runs/failure.json'
import runRejected from '../../../../contracts/fixtures/runs/rejected.json'
import runSuccess from '../../../../contracts/fixtures/runs/success.json'
import runUseCase from '../../../../contracts/fixtures/builder/use-case.json'
import { OpensInPanel } from '../../ui/sidePanel'
import { emptyModel, foldWire, type RunModel } from '../run/runModel'
import { storyOf } from '../run/useRunStory'
import type { N8nReply, ApprovalView, TroubleshootingOut, CantReply, CantRowView, CapabilitiesView, DecisionsView, HomeOut, Me, OfflineReply, PartReply, PartView, PauseReply, PlannerReply, QuestionReply, ResumeReply, SetupCardReply, UseCaseView, WatchlistReply, WatchlistView } from '../../api/types'
import { removeStep, stepRemoved } from './card'
import { stepWords } from './approvalStep'
import { Answer, RefusedCard, startOf, type Page } from './AnswerCards'
import { CardLive } from './primary'
import { ChatProvider } from './ChatProvider'
import { newCardMemory, type CardMemory } from './cardMemory'
import { ownTimeOffer, sayOf, switchedSay, watchlistRunsWords, whoOf, wordsOnly } from './answers'
import { Leftovers } from './PartsList'
import { RunCardView } from './RunCard'
import { Thread } from './Thread'
import { EMPTY, threadReducer } from './threadState'

const PAGE: Page = { ask: () => undefined, edit: () => undefined, box: () => undefined }
/** The fixture's set-up card, as it is when they have no workflow of that name yet. */
const SETUP: SetupCardReply = { ...(setupCard as SetupCardReply), similar: null }

/** Alice, an Operator who is also an Admin, as the dev seed has her (ADR 0069). */
const OPERATOR_ADMIN: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver', 'admin'], on_list: true }

function draw(reply: PlannerReply, { typed = 'Every Friday, sum up the tickets we closed this week', leftovers = false, registry, watched, useCase, me = OPERATOR_ADMIN }: { typed?: string; leftovers?: boolean; registry?: CapabilitiesView; watched?: WatchlistView; useCase?: UseCaseView; me?: Me } = {}): string {
  const queryClient = new QueryClient()
  queryClient.setQueryData(['me', createDevSession(null).cacheScope()], me)
  if (registry) queryClient.setQueryData(['capabilities', createDevSession(null).cacheScope()], registry)
  if (watched) queryClient.setQueryData(['watchlist', createDevSession(null).cacheScope()], watched)
  if (useCase) queryClient.setQueryData(['use-case', createDevSession(null).cacheScope(), useCase.use_case_id], useCase)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>{leftovers ? <Leftovers reply={reply} ask={PAGE.ask} /> : <Answer reply={reply} typed={typed} page={PAGE} />}</MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<(?:button|a)\b[^>]*>([\s\S]*?)<\/(?:button|a)>/g)].map((m) => text(m[1] ?? ''))

const cardOf = (html: string) => /<div\b[^>]*data-card=[\s\S]*?<\/section>/.exec(html)?.[0] ?? ''

describe('the Planner’s short answers, as the chat-first sketch draws them', () => {
  const REGISTRY = capabilities as CapabilitiesView
  const asked = (text: string, mark: PartView['mark'], reason: PartView['reason'] = null): PartView => ({ text, mark, reason, note: null, choices: [] })

  it('lists what How it works lists, in the registry’s short words where it has them, with what isn’t built yet in one Not yet line', () => {
    const reply: PlannerReply = { trace_id: null, answer: 'abilities', how_to_start: false, parts: [asked('What can you do', 'will_do')] }
    // Walk 12 Dec: a draft posts in Teams and emails with the Tell block, so the registry's drafter_does keeps them off Not yet.
    expect(text(draw(reply, { registry: REGISTRY }))).toBe(
      'What I can do Read Jira tickets Sum up the results Watch software for new releases Read Confluence pages Watch Maven and npm packages Create Jira tickets Ask an Approver at an Ask an Approver step, with a notice in Teams Explain a stopped run, and retry it Change or pause your workflows Draft an n8n workflow from your words Explain any workflow Not yet: Confluence changes.',
    )
    expect(sayOf(reply)).toBeNull()
  })

  it('never shows a line as working while its connection needs setting up', () => {
    const jiraOff: CapabilitiesView = { ...REGISTRY, capabilities: REGISTRY.capabilities.map((c) => (c.id === 'jira.create' ? { ...c, state: 'needs_setup' as const } : c)) }
    expect(text(draw({ trace_id: null, answer: 'abilities', how_to_start: false, parts: [] }, { registry: jiraOff }))).toContain('Create Jira tickets Needs setup')
  })

  it('answers how to start with what the app is for, the steps, and the registry’s examples that set something up as chips, with no cross on their question', () => {
    const reply: PlannerReply = { trace_id: null, answer: 'abilities', how_to_start: true, parts: [asked('list me the steps to use this app', 'will_do')] }
    const html = draw(reply, { registry: REGISTRY })
    expect(text(html)).toBe(
      'How to start I can help you turn a task you repeat into a workflow. You’ll see a draft before it goes live. Describe the task in your own words, like “Keep track of the LangGraph version”. Check the plan and tell me what to change. Choose Set it up to save a draft. Look for Ask an Approver. This step can pause every run or only runs above a record limit. Without it, runs don’t wait for approval. Approvers get a notice in Teams and decide in the Portal. When you’re ready, choose Send for approval. If approval isn’t required, the button says Deploy to live. Keep track of the LangGraph version Watch Kubernetes for new versions If LangGraph has a new release, raise an upgrade ticket after an Approver says yes Every Friday, sum up the tickets we closed this week',
    )
    expect(buttons(html)).toEqual(['Keep track of the LangGraph version', 'Watch Kubernetes for new versions', 'If LangGraph has a new release, raise an upgrade ticket after an Approver says yes', 'Every Friday, sum up the tickets we closed this week'])
    expect(html).toContain('aria-label="Try one"')
    expect(draw(reply, { leftovers: true }), 'nothing is crossed above it').toBe('')
    expect(sayOf(reply)).toBeNull()
  })

  it('says it didn’t follow a request it read none of, and what it can do instead', () => {
    const reply: PlannerReply = { trace_id: null, answer: 'abilities', how_to_start: false, parts: [asked('What’s the weather', 'cant', 'not_followed')] }
    expect(text(draw(reply, { registry: REGISTRY }))).toBe('I didn’t follow that I can watch software releases, fix stopped runs and change your workflows. Say it another way')
    expect(sayOf(reply)).toBeNull()
  })

  const TEAMS: CantRowView = { kind: 'do', text: 'Post the FastAPI news in our Teams channel', note: 'I can\'t post in Teams channels yet.', needs: 'new_system', system: 'Teams', instead: 'Run results show here, in the chat.', unsupported: false }
  const DELETE: CantRowView = { kind: 'do', text: 'delete the MOCK ticket', note: 'I don\'t delete anything in Jira.', needs: 'new_tool', system: 'Jira', instead: 'A Jira admin can do that.', unsupported: true }
  const cantOf = (row: CantRowView): CantReply => ({ trace_id: null, answer: 'cant', cant: [row], alternative: null, draft_words: null, parts: [{ text: row.text, mark: 'cant', reason: 'cant_do', note: row.note, choices: [] }] })

  it('gives a can’t the registry names one card: the line, what they have instead, and Ask the team', () => {
    const html = draw(cantOf(TEAMS))
    expect(text(html)).toBe('I can\'t post in Teams channels yet Run results show here, in the chat. Ask the team')
    expect(buttons(html)).toEqual(['Ask the team'])
    expect(sayOf(cantOf(TEAMS))).toBeNull()
    expect(draw(cantOf(TEAMS), { leftovers: true }), 'the card already says it').toBe('')
  })

  it('gives what the platform won’t do Ask the team too, so no can’t is bare (ADR 0047)', () => {
    const html = draw(cantOf(DELETE))
    expect(text(html)).toBe('I don\'t delete anything in Jira A Jira admin can do that. Ask the team')
    expect(buttons(html)).toEqual(['Ask the team'])
  })

  it('labels the request for a missing feature when the system is unknown', () => {
    const room = cantOf({ ...TEAMS, text: 'Book a room', note: 'I can’t reserve rooms.', instead: null, system: null })
    expect(buttons(draw(room))).toEqual(['Request this feature'])
  })

  it('says a pause or a resume in one plain line, and when nothing changed', () => {
    expect(sayOf(pauseReply as PauseReply)).toBe('Paused React release check. It won’t start a new run until you resume it.')
    expect(sayOf(resumeReply as ResumeReply)).toBe('React release check is on again.')
    expect(sayOf({ ...(pauseReply as PauseReply), already: true })).toBe('React release check is already paused.')
    expect(sayOf({ ...(resumeReply as ResumeReply), already: true })).toBe('React release check is already on.')
    expect(draw(pauseReply as PauseReply)).toBe('')
  })

  it('asks which workflow when the words fit a workflow and the watchlist, and says the watchlist’s pause stops every check', () => {
    const reply = pauseChoices as PauseReply
    expect(sayOf(reply)).toBe('Which workflow?')
    expect(buttons(draw(reply))).toEqual(['React release check', 'Software watchlist'])
    expect(text(draw(reply))).toContain('Pausing the Software watchlist stops the checks of every software on it.')
    const workflowsOnly: PauseReply = { ...reply, choices: reply.choices.filter((choice) => !choice.watchlist) }
    expect(text(draw(workflowsOnly))).not.toContain('Software watchlist')
    expect(switchedSay('pause', 'FastAPI release check', false)).toBe('Paused FastAPI release check. It won’t start a new run until you resume it.')
  })

  it('offers five workflows for “pause it”, and links to the rest', () => {
    const many: PauseReply = {
      ...(pauseChoices as PauseReply),
      choices: Array.from({ length: 7 }, (_, at) => ({ use_case_id: `uc_${at}`, name: `Check ${at + 1}`, state: 'on' as const, watchlist: false })),
    }
    expect(buttons(draw(many))).toEqual(['Check 1', 'Check 2', 'Check 3', 'Check 4', 'Check 5', 'and 2 more'])
  })

  it('reads a can’t row from an older platform, with no one-line fields, as a row on the What I can’t do yet card', () => {
    const older = Object.fromEntries(Object.entries(TEAMS).filter(([field]) => field !== 'instead' && field !== 'unsupported'))
    const html = text(draw(cantOf(older as unknown as CantRowView)))
    expect(html).toContain('What I can’t do yet')
    expect(html).toContain('Post the FastAPI news in our Teams channel')
  })

  it('keeps a question asked beside the pause above it, to ask on its own', () => {
    const beside: PauseReply = { ...(pauseReply as PauseReply), parts: [asked('what needs my attention', 'cant', 'ask_on_its_own'), asked('pause the React check', 'will_do')] }
    expect(text(draw(beside, { leftovers: true }))).toContain('“what needs my attention” Ask this on its own, and I’ll answer it.')
  })

  it('names the workflow it can’t find, and changes nothing', () => {
    const missing: PauseReply = { ...(pauseChoices as PauseReply), choices: [], missing: 'the morning check' }
    expect(sayOf(missing)).toBe('You don’t have a workflow called “morning check”.')
    expect(buttons(draw(missing))).toEqual([])
  })
})

describe('a set-up card', () => {
  it('is the card itself, a Draft with Never mind and Set up, and no hand-off to another screen', () => {
    const html = draw(SETUP)
    expect(buttons(html)).toContain('Never mind')
    expect(text(html), 'the main button waits for the answer').toMatch(/Pick \d more to finish/)
    expect(buttons(html)).not.toContain('Turn it on')
    expect(buttons(html)).not.toContain('Set up')
    expect(text(cardOf(html))).toContain('Weekly summary of closed tickets Draft')
    expect(html).not.toContain('href="/new"')
    expect(text(html)).not.toContain('isn’t built yet')
  })

  it('lists what it understood as Watch, When and Then, each with its mark, and drops the old extras', () => {
    const html = text(draw(SETUP))
    expect(html).toContain('Will do: Watch Tickets closed this week in MOCK')
    expect(html).toContain('You said “the tickets we closed”. I read that as MOCK, the project on your list.')
    expect(html).toContain('Will do: Then Sum them up in one new ticket')
    expect(html).toContain('In the MOCK project')
    expect(html, 'a pending plan has not confirmed a write step yet').not.toContain('Each ticket needs')
    expect(html).not.toContain('After a yes')
    for (const gone of ['Filled in by me', 'Rename', 'How this workflow works', 'What needs a yes']) expect(html).not.toContain(gone)
  })

  it('never guesses a time: with no time said, the time is asked in the When row, with choices and Another time', () => {
    const html = draw(SETUP)
    expect(html.match(/data-mark="ask"/g)).toHaveLength(1)
    expect(text(html)).toContain('Question: When Every Friday, Singapore time At what time?')
    expect(buttons(html)).toEqual(expect.arrayContaining(['8:00', '9:00', '13:00', '17:00', 'Another time']))
    expect(text(html)).toMatch(/Pick \d more to finish/)
  })

  it('is the already-have card when they have a workflow of that name, with Open it and a way to set up another', () => {
    const html = draw(setupCard as SetupCardReply)
    expect(text(html)).toContain('Weekly summary of closed tickets')
    expect(buttons(html)).toEqual(['Set up another', 'Open it'])
    expect(html).not.toContain('data-card=')
  })

  it('says the workflow they have already watches its software only while it is on', () => {
    const reply = setupCard as SetupCardReply
    const react: UseCaseView = {
      ...(runUseCase as UseCaseView),
      use_case_id: reply.similar?.use_case_id ?? '',
      template: 'agent_cards',
      name: reply.name,
      agents: [{ card_id: 'crd_version_checker', card_version: 1, name: 'Version checker', values: { 'GitHub repository': 'facebook/react', 'Jira project': 'MOCK' } }],
    }
    expect(text(draw(reply, { useCase: react }))).toContain('It already watches facebook/react, every Monday at 9:00.')
    for (const state of ['draft', 'paused'] as const) expect(text(draw(reply, { useCase: { ...react, state, next_run_at: null } })), `a ${state} workflow watches nothing yet`).not.toContain('already')
  })
})

describe('the software card', () => {
  const WATCHED = statuses as WatchlistView
  const ask = (software: string, listed: { name: string; software_id: string } | null): WatchlistReply => ({ trace_id: null, answer: 'watchlist', software, word: 'version', already_listed: listed, also: null, covers: [], parts: [] })

  it('draws its pill through the one Pill, so it has the sketch’s tint and icon and not plain text', () => {
    const html = draw(ask('LangGraph', { name: 'LangGraph', software_id: 'sw_01JBW00000000000000000002' }), { watched: WATCHED })
    expect(html).toMatch(/<span class="[^"]*pill[^"]*"[^>]*data-tone="wait"[^>]*>Newer out<\/span>/)
  })

  it('names a watched software with its pill and where it stands, in the watchlist’s own words', () => {
    const html = draw(ask('LangGraph', { name: 'LangGraph', software_id: 'sw_01JBW00000000000000000002' }), { watched: WATCHED })
    expect(text(html)).toContain('LangGraph Newer out You run 1.2.14. Newest is 1.2.16.')
    expect(buttons(html)).toEqual(['Open it'])
    expect(text(html)).not.toContain('Already on the watchlist')
  })

  it('says it doesn’t know the version of software that isn’t on the watchlist, and offers Watch it', () => {
    const html = draw(ask('Kubernetes', null))
    expect(text(html)).toContain('Kubernetes It isn’t on the watchlist, so I don’t know which version you run.')
    expect(buttons(html)).toEqual(['Watch it'])
  })

  it.each(['add', 'Add', 'watch', 'keep track of', 'monitor', 'Keep an eye on', 'track', 'follow'])('says only that it isn’t on the watchlist yet when they asked to %s it', (word) => {
    const html = draw({ ...ask('Node Js', null), word })
    expect(text(html)).toContain('Node Js It isn’t on the watchlist yet.')
    expect(text(html)).not.toContain('which version you run')
    expect(buttons(html)).toEqual(['Watch it'])
  })

  it('keeps the version sentence inside a can’t whose alternative is the watch offer, when the word asks about the version', () => {
    const offer = ask('Node Js', null)
    const html = draw({ trace_id: null, answer: 'cant', cant: [], alternative: offer, draft_words: null, parts: [] })
    expect(text(html)).toContain('It isn’t on the watchlist, so I don’t know which version you run.')
  })
})

describe('which software', () => {
  const which: PlannerReply = { trace_id: null, answer: 'which_software', word: 'add', parts: [] }

  it('asks for the name in a card, as Add software does: the label above the box, the help under it, and Find it never disabled', () => {
    const html = draw(which)
    const card = /<section[\s\S]*<\/section>/.exec(html)?.[0] ?? ''
    const input = /<input[^>]*>/.exec(card)?.[0] ?? ''
    const id = /id="([^"]+)"/.exec(input)?.[1] ?? 'none'
    expect(text(card)).toContain('Software name I know common software, such as Kubernetes. If I don’t know yours, you can choose where it’s published.')
    expect(card).toContain(`for="${id}"`)
    expect(input).toContain(`aria-describedby="${id}-help"`)
    expect(buttons(card)).toEqual(['Find it', 'Never mind'])
    expect(html).not.toContain('disabled')
    expect(/<form[^>]*novalidate/i.test(html)).toBe(true)
  })

  it('says it once: no title over the field and no placeholder, while the card keeps its name for a screen reader', () => {
    const card = /<section[\s\S]*<\/section>/.exec(draw(which))?.[0] ?? ''
    expect(card).toMatch(/^<section[^>]*aria-label="Software to watch"/)
    expect(card).not.toContain('<h3')
    expect(text(card)).toMatch(/^Software name /)
    expect(card).not.toContain('placeholder')
    expect(text(card).match(/Kubernetes/g)).toHaveLength(1)
  })
})

describe('PartsList on a set-up card', () => {
  it('quotes a clause the Planner didn’t follow with a cross, and the button sets up the part it can', () => {
    const html = draw(setupCross as SetupCardReply)
    expect(text(html)).toContain('Can’t do: “colour them by team” I didn’t follow this part.')
    expect(text(html)).toContain('Will do: When Every Friday at 17:00, Singapore time')
    expect(buttons(html)).toContain('Set it up')
    expect(buttons(html)).not.toContain('Turn it on')
    expect(text(html)).not.toContain('Nothing is unclear')
  })

  it('asks which of two days, never picking the first, with the clash marked as a cross', () => {
    const html = draw(setupClash as SetupCardReply, { typed: 'Every Monday and Friday at 9am, sum up the closed tickets in MOCK' })
    expect(text(html)).toContain('Question: When Every week at 9:00, Singapore time Monday or Friday?')
    expect(text(html)).not.toMatch(/Every (Monday|Friday) at 9:00/)
    expect(buttons(html)).toEqual(expect.arrayContaining(['Monday', 'Friday']))
    expect(buttons(html)).not.toContain('Another time')
    expect(text(html)).toContain('Can’t do: Monday and Friday. I can only set one day.')
  })

  it('marks every mark in words for a screen reader, never by colour alone', () => {
    const html = draw(setupCross as SetupCardReply)
    for (const mark of ['ok', 'no']) expect(html).toContain(`data-mark="${mark}"`)
    expect(html.match(/class="visually-hidden">(?:Will do|Can’t do|Question|Question for later): </g)?.length).toBe(html.match(/data-mark=/g)?.length)
  })
})

describe('a clause the Planner didn’t follow, sent as a can’t with the rest to set up', () => {
  const NOT_FOLLOWED: PartView = { text: 'Colour them by team', mark: 'cant', reason: 'not_followed', note: null, choices: [] }
  const reply: CantReply = {
    trace_id: null,
    answer: 'cant',
    cant: [{ kind: 'look_for', text: 'Colour them by team', note: 'I didn’t follow this part.', needs: null, system: null, instead: null, unsupported: false }],
    alternative: { ...SETUP, parts: [] },
    draft_words: null,
    parts: [{ text: 'Every Friday', mark: 'will_do', reason: null, note: null, choices: [] }, NOT_FOLLOWED],
  }

  it('is one set-up card with the clause crossed, never a can’t card, and keeps it as left out', () => {
    const html = draw(reply)
    expect(text(html)).not.toContain('What I can’t do yet')
    expect(text(html)).not.toContain('What I can do instead')
    expect(text(cardOf(html))).toContain('Can’t do: “Colour them by team” I didn’t follow this part.')
    expect(text(html)).toMatch(/Pick \d more to finish/)
    expect(sayOf(reply)).toMatch(/^Here’s what I understood\.( Pick the (\d+ missing parts|missing part)\.)?$/)
    expect(draw(reply, { leftovers: true })).toBe('')
  })

  it('is the part it can do when what it can’t do is a filter or a tool the team could add: a cross with Ask the team on one card', () => {
    const note = 'I can’t search by this yet.'
    const filter: CantReply = {
      ...reply,
      cant: [{ kind: 'look_for', text: 'mention VPN', note, needs: 'new_tool', system: 'Jira', instead: null, unsupported: false }],
      parts: [{ text: 'mention VPN', mark: 'cant', reason: 'cant_do', note, choices: [] }],
    }
    const html = draw(filter)
    expect(text(html)).not.toContain('What I can’t do yet')
    expect(text(cardOf(html))).toContain('Can’t do: Mention VPN. I can’t search by this yet. Ask the team')
    expect(buttons(html)).toContain('Ask the team')
  })

  it('keeps the question of how many days on the card a can’t sets up, so it is asked and never “Nothing is unclear”', () => {
    // “Every Friday, list the stale tickets in MOCK and email me”, as the runtime marks it.
    const emailRow = { kind: 'do', text: 'email me', note: 'I can’t send email.', needs: 'new_system', system: 'email', instead: null, unsupported: false } as const
    const stale: CantReply = {
      trace_id: null,
      answer: 'cant',
      cant: [emailRow],
      alternative: { ...SETUP, parts: [] },
      draft_words: null,
      parts: [
        { text: 'Every Friday', mark: 'will_do', reason: null, note: null, choices: [] },
        { text: 'list the stale tickets in MOCK', mark: 'question', reason: 'how_many_days', note: null, choices: [] },
        { text: 'email me', mark: 'cant', reason: 'cant_do', note: 'I can’t send email.', choices: [] },
      ],
    }
    const card = text(cardOf(draw(stale)))
    expect(card).toContain('“list the stale tickets in MOCK”')
    expect(card).toMatch(/Pick \d more to finish/)
    expect(card, 'the can’t stays on its own card').not.toContain('“email me”')
    const onCard: CantReply = { ...stale, cant: [{ ...emailRow, needs: 'new_tool' }] }
    expect(text(cardOf(draw(onCard)))).toMatch(/Pick \d more to finish/)
  })

  it('still names a real can’t on its own card, with the clause crossed on the card it sets up instead', () => {
    const mixed: CantReply = { ...(cant as CantReply), parts: [...(cant as CantReply).parts, NOT_FOLLOWED] }
    const html = draw(mixed)
    expect(text(html)).toContain('I can’t send email yet. Ask the team')
    expect(text(html)).toContain('What I can do instead')
    expect(text(cardOf(html))).toContain('“Colour them by team” I didn’t follow this part.')
    expect(text(cardOf(html))).not.toMatch(/email/i)
  })
})

describe('a card offered instead, once a newer answer came', () => {
  /** The answer as it is once a newer one is below it, so its card is no longer the live one. */
  function replaced(reply: PlannerReply): string {
    const queryClient = new QueryClient()
    return text(
      renderToStaticMarkup(
        <QueryClientProvider client={queryClient}>
          <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
            <MemoryRouter>
              <CardLive.Provider value={false}>
                <Answer reply={reply} typed="Every Monday, post the LangGraph releases in our Teams channel" page={PAGE} />
              </CardLive.Provider>
            </MemoryRouter>
          </ApiProvider>
        </QueryClientProvider>,
      ),
    )
  }

  it('waits for confirmation before calling a replaced card saved and skips unpicked offers', () => {
    const offered = replaced(cant as CantReply)
    expect(offered).toContain('What I can do instead')
    expect(offered, 'nothing they chose was saved, so Workflows has no draft of it').not.toContain('Saved as a draft')
    expect(offered).toContain('You didn’t pick this, so it wasn’t saved.')
    expect(replaced(SETUP)).toContain('Saving draft')
    expect(replaced(SETUP)).not.toContain('Saved as a draft')
  })
})

describe('a can’t answer with nothing it can’t do', () => {
  it('draws no can’t card, since the clauses it didn’t follow are drawn above', () => {
    const notFollowed: PartView = { text: 'only the major releases', mark: 'cant', reason: 'not_followed', note: null, choices: [] }
    const bare: CantReply = { trace_id: null, answer: 'cant', cant: [{ kind: 'look_for', text: 'only the major releases', note: 'I didn’t follow this part.', needs: null, system: null, instead: null, unsupported: false }], alternative: null, draft_words: null, parts: [notFollowed] }
    expect(draw(bare)).toBe('')
    expect(text(draw(bare, { leftovers: true }))).toBe('Can’t do: “only the major releases” I didn’t follow this part.')
  })
})

describe('a clash inside a watch answer', () => {
  it('is asked on the card inside, and never drawn above it too', () => {
    const clash: PartView = { text: 'Monday and Friday', mark: 'cant', reason: 'one_day', note: null, choices: ['Monday', 'Friday'] }
    const notFollowed: PartView = { text: 'only the major releases', mark: 'cant', reason: 'not_followed', note: null, choices: [] }
    const watch: WatchlistReply = { ...(ownTime as WatchlistReply), also: { ...(setupClash as SetupCardReply), parts: [] }, parts: [clash, notFollowed] }
    const above = text(draw(watch, { leftovers: true }))
    expect(above).toContain('“only the major releases”')
    expect(above).not.toContain('Monday and Friday')
    expect(text(draw(watch)).match(/Monday or Friday\?/g)).toHaveLength(1)
  })
})

describe('the prototype’s watch card', () => {
  const WATCHED = statuses as WatchlistView
  const own = 'The Software watchlist checks all your software together, on one schedule. I can’t give one software its own time yet.'
  const ownTime = (text: string): CantReply => ({
    trace_id: null,
    answer: 'cant',
    cant: [{ kind: 'schedule', text, note: own, needs: 'new_tool', system: null, instead: null, unsupported: false }],
    alternative: { trace_id: null, answer: 'watchlist', word: 'Add', software: 'Grafana', already_listed: null, also: null, covers: [], parts: [] },
    draft_words: null,
    parts: [
      { text: 'Add Grafana to the watchlist', mark: 'will_do', reason: null, note: null, choices: [] },
      { text, mark: 'cant', reason: 'own_time', note: null, choices: [] },
    ],
  })

  it('asks how to add software not watched yet, in the prototype’s words, with the time on the card only', () => {
    const typed = 'Add Grafana to the watchlist and check it every day'
    const html = draw(ownTime('every day'), { watched: WATCHED, typed })
    const shown = text(html)
    expect(shown).toContain('Grafana isn’t on your Software watchlist yet. The watchlist is a workflow that checks 6 software, every Monday at 9:00, and you asked for every day.')
    expect(shown).toContain('How should I add Grafana?')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Add it, and check all 7 every day', 'Add it, keep Mondays']))
    expect(shown).not.toContain('Make the Software watchlist run')
    expect(text(draw(ownTime('every day'), { watched: WATCHED, typed, leftovers: true })), 'the card holds the time').toBe('')
  })
})

describe('a release check with the rest of the request', () => {
  it('draws its own card, then the rest of the request as a card of its own', () => {
    const release: SetupCardReply = {
      ...(setupCard as SetupCardReply),
      name: 'React release check',
      similar: null,
      parts: [],
      also: { ...(setupCard as SetupCardReply), similar: null, parts: [] },
    }
    const shown = text(draw(release))
    expect(shown).toContain('React release check')
    expect(shown).toContain('The rest of your request:')
    expect(shown.indexOf('React release check')).toBeLessThan(shown.indexOf('The rest of your request:'))
    expect(shown.indexOf('The rest of your request:')).toBeLessThan(shown.lastIndexOf('Weekly summary of closed tickets'))
  })

  it('asks the rest’s question on the rest’s card only, never on the release check’s', () => {
    // The runtime's own answer to "Watch React releases and list stale bug tickets every Friday".
    const days: PartView = { text: 'stale', mark: 'question', reason: 'how_many_days', note: null, choices: [] }
    const watched: PartView = { text: 'Watch React releases', mark: 'will_do', reason: null, note: null, choices: [] }
    const notSaid = 'I couldn’t tell from your words.'
    const release: SetupCardReply = {
      trace_id: null,
      answer: 'setup_card',
      name: 'React release check',
      similar: null,
      parts: [watched, days],
      draft_words: null,
      ask_before_writes: true,
      rows: [
        { kind: 'schedule', text: '', state: 'missing', note: notSaid },
        { kind: 'look_for', text: 'New releases of React', state: 'understood', note: 'Read from your words "React".' },
        { kind: 'do', text: 'Create 1 Jira ticket', state: 'changed', note: 'I filled this in. Your words didn’t say it, so please check it.' },
        { kind: 'where', text: '', state: 'missing', note: notSaid },
      ],
      also: {
        trace_id: null,
        answer: 'setup_card',
        name: 'Stale bug list',
        similar: null,
        parts: [],
        also: null,
        draft_words: null,
        ask_before_writes: true,
        rows: [
          { kind: 'schedule', text: 'Every Friday', state: 'understood', note: null },
          { kind: 'look_for', text: 'Bug tickets', state: 'missing', note: 'Your words said "stale" but not how many days. Please say how many.' },
          { kind: 'do', text: 'List them', state: 'understood', note: 'Read from your words "list stale bug tickets".' },
          { kind: 'where', text: '', state: 'missing', note: notSaid },
        ],
      },
    }
    const shown = text(draw(release))
    const rest = shown.indexOf('The rest of your request:')
    expect(shown.slice(0, rest), 'the release check never asks about the list’s tickets').not.toContain('“stale”')
    expect(shown.slice(rest)).toContain('“stale”')
  })
})

describe('the clauses an answer didn’t read', () => {
  it('are drawn above a state answer, to ask on their own', () => {
    expect(text(draw(checkLeftover as PlannerReply, { leftovers: true }))).toBe('Can’t do: “every Friday sum up the closed tickets” Ask this on its own, and I’ll answer it.')
  })

  it('ask for a watch of them again with the software’s name, with no button that sends the same words', () => {
    const asked: PartView = { text: 'is LangGraph up to date', mark: 'will_do', reason: null, note: null, choices: [] }
    const them: PartView = { text: 'track them for me', mark: 'cant', reason: 'which_software', note: null, choices: [] }
    const html = draw({ ...(question as QuestionReply), parts: [asked, them] }, { leftovers: true })
    expect(text(html)).toBe('Can’t do: “track them for me” I can’t tell which software you mean. Ask again with its name.')
    expect(buttons(html)).toEqual([])
  })

  it('give a watch request’s own time its reason, and offer that time to the whole watchlist', () => {
    const html = draw(ownTime as WatchlistReply, { leftovers: true })
    expect(text(html)).toBe(
      'Can’t do: “every day at 8am” The Software watchlist checks all your software together, on one schedule. I can’t give one software its own time yet. Make the Software watchlist run every day at 8am',
    )
    expect(buttons(html)).toEqual(['Make the Software watchlist run every day at 8am'])
  })

  it('offer nothing for a time the watchlist can’t hold, and say so', () => {
    const tooOften: WatchlistReply = { ...(ownTime as WatchlistReply), parts: [{ text: 'every 2 hours', mark: 'cant', reason: 'how_often', note: null, choices: [] }] }
    const html = draw(tooOften, { leftovers: true })
    expect(text(html)).toBe('Can’t do: “every 2 hours” I can’t run things every 2 hours yet.')
    expect(buttons(html)).toEqual([])
  })

  it('show a can’t the card doesn’t name, as the yes that can’t be skipped', () => {
    const note = 'I can’t skip the yes. Nothing is written without a yes.'
    const words = 'how do I create a workflow without Bob'
    const skip: CantReply = { trace_id: null, answer: 'cant', cant: [{ kind: 'do', text: words, note, needs: null, system: null, instead: null, unsupported: false }], alternative: null, draft_words: null, parts: [{ text: words, mark: 'cant', reason: 'cant_do', note, choices: [] }] }
    expect(text(draw(skip, { leftovers: true }))).toBe(`Can’t do: “${words}” ${note}`)
  })

  it('never repeat what a can’t answer’s card already says, and a set-up card marks its own', () => {
    expect(draw(cant as CantReply, { leftovers: true })).toBe('')
    expect(draw(setupCross as SetupCardReply, { leftovers: true })).toBe('')
  })
})

describe('an answer that is partly a can’t', () => {
  it('crosses what it can’t do on the card, with the registry’s reason and Ask the team, and sets up the part it can', () => {
    const html = draw(part as PartReply)
    expect(text(cardOf(html))).toContain('Can’t do: Email it to the team. I can’t send email yet.')
    expect(buttons(html)).toContain('Ask the team')
    const rows = text(cardOf(html)).split('Can’t do:')[0]?.split(' Draft ')[1] ?? ''
    expect(rows, 'the ticked rows hold only the part it can do').toContain('Sum them up')
    expect(rows).not.toMatch(/email/i)
  })

  it('keeps a can’t row as a cross even when no part names it, its note standing in for empty text', () => {
    const empty: PartReply = { ...(part as PartReply), parts: [], cant: [{ kind: 'do', text: '', note: 'Email isn’t connected.', needs: 'new_system', system: 'email', instead: null, unsupported: false }] }
    expect(text(draw(empty))).toContain('Can’t do: Email isn’t connected.')
  })

  it('shows the alternative under its own heading, with Ask the team first when there is no alternative', () => {
    const html = draw(cant as CantReply)
    expect(text(html)).toContain('What I can do instead')
    expect(text(html)).toMatch(/Pick \d more to finish/)
    const bare = draw({ ...(cant as CantReply), alternative: null })
    expect(bare).not.toContain('What I can do instead')
    expect(buttons(bare)).toEqual(['Ask the team'])
  })
})

describe('the card’s starting Approval step', () => {
  it('starts removed when the words asked for no approval on each run, and Put it back still works', () => {
    const start = startOf(setupNoStep as SetupCardReply, 'create a ticket without approval')
    expect(stepRemoved(start.form)).toBe(true)
    expect(stepRemoved(removeStep(start.form, false))).toBe(false)
  })

  it('says the person asked for no approval, never that they removed it, until they remove it themselves (walk 5, M1-03)', () => {
    const start = startOf(setupNoStep as SetupCardReply, 'create a ticket without approval')
    expect(stepWords(start.form)).toBe('None. You asked for no approval, so nothing waits for an Approver on each run.')
    const pressed = removeStep(removeStep(start.form, false), true)
    expect(stepWords(pressed)).toBe('None. You removed it, so nothing waits for an Approver on each run.')
  })

  it('starts with the step when the reply says to ask before writes', () => {
    expect(stepRemoved(startOf(setupCard as SetupCardReply, 'create a ticket').form)).toBe(false)
  })
})

describe('a refusal', () => {
  it('says you can’t approve your own work, offers the rest back to the Planner and a way to say it another way', () => {
    const html = draw(refused as PlannerReply)
    expect(text(html)).toContain('You can’t approve your own work.')
    expect(text(html)).not.toContain('Any Approver on your team except you decides')
    expect(text(html)).toContain('If you meant something else, say it another way.')
    expect(buttons(html)).toEqual(['Set up the rest', 'Say it another way'])
  })

  it('quotes the person’s words once', () => {
    const html = draw({ ...(refused as PlannerReply), said: 'approve it myself' } as PlannerReply)
    expect(html).toContain('<p>You can’t approve your own work. You wrote <q>approve it myself</q>.</p>')
  })

  it('sends the person to Settings for the approval control once, with no button (walk 5, B4-02)', () => {
    const reply = refusedSwitch as PlannerReply
    const said = `${text(draw(reply, { leftovers: true }))} ${text(draw(reply))}`
    expect(said.split('Only an Admin can change this in Settings, Approval.'), 'the crossed part says it, so the card does not again').toHaveLength(2)
    expect(buttons(draw(reply))).toEqual([])
  })

  it('has only the way to say it another way when nothing was left after the refused part', () => {
    expect(buttons(draw({ ...(refused as PlannerReply), rest: '' } as PlannerReply))).toEqual(['Say it another way'])
  })

  it('loses both buttons once one is used, and keeps its words', () => {
    const used = renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <RefusedCard reply={refused as Extract<PlannerReply, { answer: 'refused' }>} typed="skip it" page={PAGE} used onUse={() => undefined} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
    expect(buttons(used)).toEqual([])
    expect(text(used)).toContain('You can’t approve your own work.')
  })

  it('never links straight to a set-up, because the rest can hold more than the person meant', () => {
    expect(draw(refused as PlannerReply)).not.toContain('href="/new"')
  })
})

describe('the offline answer', () => {
  it('offers Connect a model and the watchlist, and nothing else to click', () => {
    expect(buttons(draw(offline as OfflineReply))).toEqual(['Open the Software watchlist', 'Connect a model'])
  })

  it('draws only starters that open something, each with its own button, so none is shown dead (walk, 12 Dec 2026)', () => {
    const html = draw(offline as OfflineReply)
    const rows = [...html.matchAll(/<li\b[^>]*>([\s\S]*?)<\/li>/g)].map((m) => m[1] ?? '')
    expect(rows.length).toBeGreaterThan(0)
    for (const row of rows) expect(row, text(row)).toMatch(/<a\b|<button\b/)
  })

  it('never offers Connect a model while one is connected: one that refuses its calls is checked in Settings instead', () => {
    const refused = draw({ ...(offline as OfflineReply), why: 'model_refused' })
    expect(buttons(refused)).toEqual(['Open the Software watchlist', 'Check the AI model'])
    expect(refused).toMatch(/<a[^>]*href="\/settings\?tab=model"[^>]*>Check the AI model<\/a>/)
  })

  it('after a slow or failed read, offers their words again and no starter, as nothing ties one to their task (C16)', () => {
    for (const reply of [offlineTooSlow, offlineTrouble] as OfflineReply[]) {
      const html = draw(reply)
      expect(buttons(html), reply.why).toEqual(['Try again', 'Change it first'])
      expect(html, 'no empty list of starters').not.toContain('<ul')
    }
  })

  it('after a timeout, offers their exact words again, sent as they were or put back in the box to change (review F30)', () => {
    const typed = 'Raise a Jira ticket in KAN after an Approver says yes, when I press Run now'
    const html = draw(offlineTooSlow as OfflineReply, { typed })
    expect(buttons(html).slice(0, 2)).toEqual(['Try again', 'Change it first'])
    expect(html.match(/class="[^"]*_primary_[^"]*"/g) ?? [], 'one main button, Try again').toHaveLength(1)
    for (const why of ['no_model', 'model_refused', 'model_failing'] as const) expect(buttons(draw({ ...(offline as OfflineReply), why }, { typed }))).not.toContain('Try again')
  })

  it('gives an Operator who is no Admin no Settings button, since only an Admin changes Settings (ADR 0069)', () => {
    const carol: Me = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true }
    for (const why of ['no_model', 'model_refused', 'model_failing'] as const) {
      expect(buttons(draw({ ...(offline as OfflineReply), why }, { me: carol }))).toEqual(['Open the Software watchlist'])
    }
  })

  it('while the provider fails the model’s calls, says what Settings says and sends an Admin there to fix it (#476)', () => {
    const failing = modelFailing as OfflineReply
    expect(sayOf(failing)).toBe('The Planner can’t read your task. AI Singapore gateway answered 400 to the last call. Connect again under Settings, AI model, and save to test it.')
    const html = draw(failing)
    expect(buttons(html)).toEqual(['Open the Software watchlist', 'Check the AI model'])
    expect(html).toMatch(/<a[^>]*href="\/settings\?tab=model"[^>]*>Check the AI model<\/a>/)
  })
})

describe('the answer to a question about the person’s own data', () => {
  const links = (html: string) => [...html.matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((m) => [m[1], text(m[2] ?? '')])

  it('leads a card named for the software it is about, with the sections it looked at as links', () => {
    const html = draw(question as QuestionReply)
    expect(html).toMatch(/<h3 id="[^"]*">LangGraph<\/h3>/)
    expect(text(html)).toBe('LangGraph Looked at Software')
    expect(links(html)).toEqual([['/software', 'Software']])
    expect(buttons(html)).toEqual(['Software'])
  })

  it('links each section to the screen it was read from, Needs you to the Workflows page, where Needs you leads', () => {
    const html = draw({ ...(question as QuestionReply), looked_at: ['watchlist', 'workflows', 'needs_you'] })
    expect(text(html)).toBe('LangGraph Looked at Software Workflows Needs you')
    expect(links(html)).toEqual([
      ['/software', 'Software'],
      ['/workflows', 'Workflows'],
      ['/workflows', 'Needs you'],
    ])
  })

  it('has no Looked at line, and no card, for the fixed fallback, which looked at nothing and names no software', () => {
    expect(draw({ ...(question as QuestionReply), looked_at: [], about_software: [] })).toBe('')
  })

  it('draws plain links, so the keyboard reaches each one, with no tab stop removed and no motion', () => {
    const html = draw({ ...(question as QuestionReply), looked_at: ['watchlist', 'workflows', 'needs_you'] })
    expect(html).not.toContain('tabindex')
    expect(html).not.toContain('aria-hidden')
    expect(html).not.toContain('animation')
  })
})

describe('an Approver’s answers in the chat (spec 5.3)', () => {
  const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver'] }
  const HOME: HomeOut = { ...(bobHome as HomeOut), deploy_approvals: [] }
  const NOW = new Date('2026-11-13T15:00:00+08:00')
  const OPS = 'Operators set up workflows. Ask Alice, Carol or Dave.'

  function ask(reply: PlannerReply, seed: { home?: HomeOut; decisions?: DecisionsView; useCases?: readonly UseCaseView[]; memory?: CardMemory; approval?: ApprovalView; extra?: readonly ApprovalView[] } = {}): string {
    const session = createDevSession(null)
    const scope = session.cacheScope()
    const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
    client.setQueryData(['me', scope], BOB)
    client.setQueryData(['home', scope], seed.home ?? HOME)
    for (const request of (seed.home ?? HOME).approvals) {
      client.setQueryData(['approval', scope, request.approval_id], { ...(bobApproval as ApprovalView), approval_id: request.approval_id, run_id: request.run_id })
    }
    for (const approval of [...(seed.approval ? [seed.approval] : []), ...(seed.extra ?? [])]) client.setQueryData(['approval', scope, approval.approval_id], approval)
    client.setQueryData(['people', scope], people.people)
    client.setQueryData(['use-cases', scope], seed.useCases ?? [])
    for (const useCase of seed.useCases ?? []) if (useCase.last_run) client.setQueryData(['troubleshoot', scope, useCase.last_run.run_id, 0], troubleshooting)
    client.setQueryData(['decisions', scope, reply.answer === 'decided' ? reply.only : null], seed.decisions ?? (decisionsOfBob as DecisionsView))
    const thread = threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'asked', chat: 'c1' }), { type: 'answered', reply, typed: 'asked' })
    return renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <Thread thread={thread} now={NOW} page={PAGE} {...(seed.memory ? { memory: () => seed.memory! } : {})} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
  }

  const answerOf = (html: string) => text(/<li[^>]*data-answer="true"[^>]*>([\s\S]*)<\/li>/.exec(html)?.[1] ?? '').replace(/^Planner ?:? /, '')

  const guide: PlannerReply = {
    answer: 'reply', form: 'answer', text: 'As an Approver, you review proposed changes.', approver_help: true,
    choices: [], offer: null, looked_at: ['needs_you'], about: [], offered: [], software: null, trace_id: null, parts: [],
  }

  it('opens just the one pending review even when other work also needs attention', () => {
    const html = ask(guide)
    expect(html).toContain('href="/approvals/apr_01JB8"')
    expect(answerOf(html)).toContain('Review request')
    expect(html).not.toContain('href="/workflows"')
    expect(buttons(html)).toEqual(['Review request'])
    const home = { ...(bobHome as HomeOut), approvals: [], approvals_total: 0 }
    expect(ask(guide, { home })).toContain('href="/deploy-approvals/apr_01JDRAFTRELEASE"')
  })

  it('opens Approvals when the list is partial or multiple requests are pending', () => {
    for (const home of [bobHome as HomeOut, { ...HOME, approvals_total: 2 }, { ...HOME, approvals: [] }]) {
      const html = ask(guide, { home })
      expect(html).toContain('href="/approvals"')
      expect(answerOf(html)).toContain('Open Approvals')
      expect(html).not.toContain('href="/approvals/apr_01JB8"')
    }
  })

  it('never infers a navigation action from the text of a free reply', () => {
    expect(ask({ ...guide, approver_help: null })).not.toContain('Review request')
  })

  it('answers a change with who makes changes, naming the Operators, and nothing to press (ROLE-refuse)', () => {
    const html = ask(operatorsReply as PlannerReply)
    expect(answerOf(html)).toBe(OPS)
    expect(buttons(html)).toEqual([])
  })

  it('answers a question asked beside a change as it would alone, and crosses the change with the same words (FOLLOW-bob-mixed)', () => {
    const html = ask(needsMeOperators as PlannerReply)
    expect(answerOf(html)).toContain(`Can’t do: “pause the morning new-ticket check” ${OPS}`)
    expect(answerOf(html)).toContain('3 things need you')
    expect(answerOf(html)).not.toContain('What is waiting for my yes')
  })

  it('lists their own decisions newest first in the sketch’s decisions card: the workflow, the day with the reason or what the yes led to, and the verdict (ROLE-asks)', () => {
    const html = ask(decidedReply as PlannerReply)
    const said = answerOf(html)
    expect(said).toMatch(/^Your recent decisions /)
    expect(said).toContain('Keep our software up to date Today 9:10 · Wrong version Declined')
    expect(said).toContain('Morning new-ticket check Mon 26 Oct · 1 ticket created Approved')
    expect(said).toContain('Weekly closed-ticket summary Fri 16 Oct · Declined by Alice. Nothing was written. Approved')
    expect(said.indexOf('Today 9:10')).toBeLessThan(said.indexOf('Mon 26 Oct'))
    expect(html.match(/data-decision=/g), 'one row each, which opens its run').toHaveLength(3)
  })

  it('says plainly when they have declined nothing, with no rows (FIX-decisions-detail)', () => {
    const html = ask(decidedDeclines as PlannerReply, { decisions: noDecisions })
    expect(answerOf(html)).toBe('You haven’t declined any requests yet.')
    expect(html).not.toContain('aria-label="Your decisions"')
  })

  it('answers what waits for them with the requests themselves, three cards at most, then how many more', () => {
    const [request] = HOME.approvals
    const many = { ...HOME, approvals: Array.from({ length: 10 }, (_, n) => ({ ...request!, approval_id: `apr_${String(n)}`, run_id: `run_${String(n)}` })), approvals_total: 25, confirmations: [] }
    const html = ask({ trace_id: null, answer: 'needs_me', parts: [] }, { home: many })
    expect(answerOf(html)).toMatch(/^These need your approval\. View all 25 requests Create 1 Jira ticket Needs your approval Upgrade LangGraph from 1\.2\.14 to 1\.2\.16 Software watchlist · Requested by Alice Review and decide/)
    expect(buttons(html).filter((name) => name === 'Review and decide')).toHaveLength(3)
    expect(html).toMatch(/<a[^>]*href="\/workflows"[^>]*>View all 25 requests<\/a>/)
    expect(html.indexOf('View all 25 requests')).toBeLessThan(html.indexOf('data-run-card'))
  })

  it('keeps the card on its request after Bob declines, which takes it off Home’s list, and says what happened (Bob declines)', () => {
    const memory = newCardMemory()
    memory.approvals.keep([{ approvalId: 'apr_01JB8', runId: 'run_01JB8' }])
    const declined: ApprovalView = {
      ...(bobApproval as ApprovalView),
      you_can_decide: false,
      why_not: 'not_open',
      steps: [{ index: 0, label: 'Team approver', status: 'declined', decided_by: 'bob', decided_at: '2026-11-13T01:04:00Z', reason: 'Not this week', post: 'sent' }],
    }
    const after = { ...HOME, approvals: [], approvals_total: 0, confirmations: [] }
    for (const reply of [{ answer: 'needs_me', parts: [] }, decideReply] as PlannerReply[]) {
      const html = ask(reply, { home: after, memory, approval: declined })
      expect(answerOf(html)).toMatch(/^This request no longer needs your approval\./)
      expect(answerOf(html)).toMatch(/Create 1 Jira ticket Declined Upgrade LangGraph from 1\.2\.14 to 1\.2\.16 Declined\. Nothing was written\. Open$/)
      expect(answerOf(html)).not.toMatch(/Nothing (waits|is waiting) for your yes/)
      expect(buttons(html)).not.toContain('Review and decide')
    }
  })

  it('after Bob approves one request, its card follows the record with Open, and only the requests still waiting ask them to decide', () => {
    const memory = newCardMemory()
    memory.approvals.keep([
      { approvalId: 'apr_done', runId: 'run_done' },
      { approvalId: 'apr_open', runId: 'run_open' },
    ])
    const approved: ApprovalView = {
      ...(bobApproval as ApprovalView),
      approval_id: 'apr_done',
      run_id: 'run_done',
      you_can_decide: false,
      why_not: 'not_open',
      steps: [{ index: 0, label: 'Team approver', status: 'approved', decided_by: 'bob', decided_at: '2026-11-13T01:04:00Z', reason: null, post: 'sent' }],
    }
    const stillOpen = { ...(bobApproval as ApprovalView), approval_id: 'apr_open', run_id: 'run_open', requester: 'carol', use_case_name: 'Release check' }
    const home = { ...HOME, approvals: [{ ...HOME.approvals[0]!, approval_id: 'apr_open', run_id: 'run_open' }], approvals_total: 1, confirmations: [] }
    const html = ask({ trace_id: null, answer: 'needs_me', parts: [] }, { home, memory, approval: approved, extra: [stillOpen] })
    const cards = [...html.matchAll(/<section[^>]*>([\s\S]*?)<\/section>/g)].map((match) => text(match[1] ?? ''))
    expect(cards).toEqual([
      'Create 1 Jira ticket Approved Upgrade LangGraph from 1.2.14 to 1.2.16 Software watchlist · Requested by Alice Approved. Open',
      'Create 1 Jira ticket Needs your approval Upgrade LangGraph from 1.2.14 to 1.2.16 Release check · Requested by Carol Review and decide',
    ])
    expect(answerOf(html)).toMatch(/^1 request still needs your approval\./)
    expect(html.match(/class="[^"]*_primary_[^"]*"/g) ?? []).toHaveLength(1)
    expect(html).toMatch(/<a[^>]*class="[^"]*_primary_[^"]*"[^>]*>Review and decide<\/a>/)
    const labels = [...html.matchAll(/<a[^>]*aria-describedby="([^"]+)"[^>]*>(?:Open|Review and decide)<\/a>/g)].map((m) => m[1])
    expect(new Set(labels).size).toBe(2)
    for (const id of labels) expect(html).toContain(`id="${id}"`)
  })

  it('keeps the result but stops saying my request is waiting after its decision', () => {
    const memory = newCardMemory()
    memory.approvals.keep([{ approvalId: null, runId: 'run_before' }])
    const home = { ...HOME, approvals: [], approvals_total: 0, waiting_on_others: [], waiting_on_others_total: 0 }
    const html = ask(decideReply as PlannerReply, { home, memory })
    expect(answerOf(html)).toMatch(/^This request is no longer waiting for approval\./)
    expect(html).toContain('data-run-card="run_before"')
  })

  it('doesn’t name the old Approver when a different request is waiting now', () => {
    const memory = newCardMemory()
    memory.approvals.keep([{ approvalId: null, runId: 'run_before' }])
    const home = { ...HOME, approvals: [], approvals_total: 0, waiting_on_others: (aliceHome as HomeOut).waiting_on_others, waiting_on_others_total: 1 }
    const html = ask(decideReply as PlannerReply, { home, memory })
    expect(answerOf(html)).toMatch(/^One of your requests is waiting for approval\./)
    expect(buttons(html)).toContain('Show more')
  })

  it('leads one request with the sketch’s line', () => {
    const one = { ...HOME, confirmations: [] }
    expect(answerOf(ask({ trace_id: null, answer: 'needs_me', parts: [] }, { home: one }))).toMatch(/^This needs your approval\. Create 1 Jira ticket Needs your approval/)
  })

  it('sends an approve to the request to decide there, never a decision in the chat', () => {
    const html = ask(decideReply as PlannerReply)
    expect(answerOf(html)).toContain('I can’t approve or decline for you. Open the request to see exactly what it will write, and decide there.')
    expect(buttons(html)).toContain('Review and decide')
    expect(buttons(html).filter((name) => /^(Approve|Decline)$/.test(name))).toEqual([])
  })

  it('keeps a question asked with an approve, to ask on its own', () => {
    expect(answerOf(ask(decideQuestion as PlannerReply))).toContain('Can’t do: “is LangGraph up to date” Ask this on its own, and I’ll answer it.')
  })

  it('says there is nothing to decide when nothing waits for their yes', () => {
    const quiet = { ...HOME, approvals: [], approvals_total: 0 }
    expect(answerOf(ask(decideReply as PlannerReply, { home: quiet }))).toContain('Nothing needs your approval, so there’s nothing to decide.')
  })

  it('answers what they can ask in the sketch’s three lines', () => {
    const html = ask({ trace_id: null, answer: 'abilities', how_to_start: false, parts: [{ text: 'What can you do', mark: 'will_do', reason: null, note: null, choices: [] }] })
    expect(answerOf(html)).toBe('What I can do Show what needs your approval Show exactly what a change will write Show your past decisions')
    const unknown = ask({ trace_id: null, answer: 'abilities', how_to_start: false, parts: [{ text: 'What’s the weather', mark: 'cant', reason: 'not_followed', note: null, choices: [] }] })
    expect(answerOf(unknown)).toContain('I didn’t follow that I can show what needs your approval, and your past decisions.')
    const start = ask({ trace_id: null, answer: 'abilities', how_to_start: true, parts: [{ text: 'help', mark: 'will_do', reason: null, note: null, choices: [] }] })
    expect(answerOf(start), 'they set nothing up, so they get what they can ask, not the steps').toBe('What I can do Show what needs your approval Show exactly what a change will write Show your past decisions')
  })

  it('gives a refusal with no set-up offered, and their request to open where they decide', () => {
    const html = ask(refused as PlannerReply)
    expect(buttons(html)).toEqual(['Say it another way', 'Review and decide'])
    expect(answerOf(html)).toContain('You can’t approve your own work.')
    expect(html.match(/class="[^"]*_primary_[^"]*"/g) ?? [], 'one main button, on the request').toHaveLength(1)
  })

  it('answers in one line when the model is slow or missing, with no starting points and no Connect a model', () => {
    for (const [why, said] of [
      ['too_slow', 'The Planner took too long to read your question. Try again in a moment.'],
      ['no_model', 'I can’t answer questions until an AI model is connected. An Admin can connect one in Settings.'],
      ['model_refused', 'The AI model refused the call, so I can’t answer questions just now. An Admin can check it in Settings.'],
    ] as const) {
      const html = ask({ ...(offline as OfflineReply), why })
      expect(answerOf(html)).toBe(said)
      expect(buttons(html)).toEqual([])
    }
  })

  it('says what Settings says while the provider fails the model’s calls, and to ask an Admin, with nothing to press (#476)', () => {
    const html = ask(modelFailingBob as OfflineReply)
    expect(answerOf(html)).toBe('I can’t answer questions just now. AI Singapore gateway answered 400 to the last call. Ask an Admin to fix the AI model in Settings.')
    expect(buttons(html)).toEqual([])
  })

  it('offers the newest three requests to open, and says how many more, never the whole of Needs you (fix 7)', () => {
    const [request] = HOME.approvals
    const many = { ...HOME, approvals: Array.from({ length: 10 }, (_, n) => ({ ...request!, approval_id: `apr_${String(n)}`, run_id: `run_${String(n)}` })), approvals_total: 12 }
    const html = ask(decideReply as PlannerReply, { home: many })
    expect(buttons(html).filter((name) => name === 'Review and decide')).toHaveLength(3)
    expect(html).toMatch(/<a[^>]*href="\/workflows"[^>]*>9 more<\/a>/)
    expect(html).not.toMatch(/<h2[^>]*>\s*Needs you/)
  })

  it('speaks of the team’s workflows, and of why one stopped with who can retry, from their Workflows page’s rows', () => {
    const stopped = stoppedUseCase as UseCaseView
    const other = { ...stopped, use_case_id: 'uc_other', name: 'FastAPI release check', last_run: null }
    expect(answerOf(ask({ trace_id: null, answer: 'check_workflows', use_case_id: null, parts: [] }, { useCases: [stopped, other] }))).toMatch(/^The team has 2 workflows\. 1 stopped\./)
  })

  it('answers about the one workflow there is: live or paused, and how its last run went, in its row’s words', () => {
    const stopped = stoppedUseCase as UseCaseView
    const said = answerOf(ask({ trace_id: null, answer: 'check_workflows', use_case_id: null, parts: [] }, { useCases: [stopped] }))
    expect(said).toMatch(/^It’s switched on\. Last run .+\./)
    expect(said).toContain(stopped.name)
  })
})

describe('the run card: the AI troubleshooter’s answer that moves with the run', () => {
  const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator'] }
  const BOB_: Me = { id: 'bob', display: 'Bob', roles: ['approver'] }
  const NAMES: Record<string, string> = { alice: 'Alice', bob: 'Bob' }
  const nameOf = (id: string) => NAMES[id] ?? id
  const replay = (raw: readonly { run_id: string; seq: number }[], upTo = Infinity): RunModel => {
    const kept = raw.filter((item) => item.seq <= upTo)
    return foldWire(emptyModel, kept, kept[0]?.run_id ?? '')
  }
  const useCase = runUseCase as UseCaseView
  const retriedBy = (model: RunModel, by: string): RunModel =>
    foldWire(model, [{ run_id: 'run_01JB9', seq: model.seq + 1, ts: '2026-11-04T02:20:00Z', actor: { kind: 'user', id: by, display: by }, summary: '', kind: 'run_retried', data: { leg: 'work', attempt: 2 } }], 'run_01JB9')

  function card(
    model: RunModel,
    { me = ALICE, beside = false, shownInPanel = false, advice = troubleshooting as TroubleshootingOut }: { me?: Me; beside?: boolean; shownInPanel?: boolean; advice?: TroubleshootingOut } = {},
  ): string {
    const story = storyOf({
      run: { run_id: 'run_01JB9', started_at: '2026-11-04T02:14:00Z' },
      live: { shown: model, head: model, loadedUpTo: model.seq },
      me,
      nameOf,
      useCase,
      approval: undefined,
      advice,
      adviceLoading: false,
      modelOff: false,
      now: new Date((model.chat.at(-1)?.at ?? 0) + 3_600_000),
    })
    const opener = { shown: shownInPanel ? { kind: 'run' as const, id: 'run_01JB9' } : null, open: () => undefined, show: () => undefined }
    return renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <OpensInPanel.Provider value={opener}>
              <RunCardView runId="run_01JB9" name="LangGraph release check" story={story} beside={beside} />
            </OpensInPanel.Provider>
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
  }
  const pill = (html: string) => /<span class="[^"]*pill[^"]*"[^>]*>([^<]*)<\/span>/.exec(html)?.[1]
  const labels = (html: string) => [...html.matchAll(/<dt>([^<]*)<\/dt>/g)].map((match) => match[1])

  it('stopped: the head and its pill, the line, the three answers, and Open and Retry', () => {
    const html = card(replay(runFailure))
    expect(text(html)).toContain('LangGraph release check Stopped')
    expect(html).toContain('aria-label="Steps of this run"')
    expect(labels(html), 'one cause and one thing to do, no list of questions').toEqual([])
    expect(text(html)).toContain('a retry is safe.')
    expect(buttons(html)).toEqual(['Open', 'Retry'])
    expect(html, 'its title can take focus when a press takes Retry away').toMatch(/<h3 id="[^"]+" tabindex="-1">LangGraph release check<\/h3>/)
    expect(whoOf({ trace_id: null, answer: 'why_stopped', use_case_id: null, parts: [] })).toBe('troubleshooter')
  })

  it('stopped, asked by an Approver: the same answers, and who can retry in place of a button', () => {
    const html = card(replay(runFailure), { me: BOB_ })
    expect(labels(html), 'one cause and one thing to do, no list of questions').toEqual([])
    expect(text(html)).toContain('a retry is safe.')
    expect(buttons(html)).toEqual(['Open'])
    expect(text(html)).toContain('An Operator can retry the run.')
  })

  it('retrying: the same card says Now, with no stop’s answers and no second Retry', () => {
    const html = card(retriedBy(replay(runFailure), 'alice'))
    expect(pill(html)).toBe('Running')
    expect(labels(html)).toEqual(['Now'])
    expect(text(html)).toContain('Retrying after a short wait…')
    expect(buttons(html)).toEqual(['Open'])
  })

  it('waiting: what it found and that it waits for a yes, and nothing written yet', () => {
    const html = card(replay(runSuccess, 15))
    expect(pill(html)).toBe('Waiting for approval')
    expect(labels(html)).toEqual(['Found', 'Now'])
    expect(text(html)).toContain('Waiting for approval.')
    expect(html).not.toMatch(/MOCK-142/)
  })

  it('done: folds to the head and one settled line, the ticket said once', () => {
    const html = card(replay(runSuccess))
    expect(pill(html)).toBe('Done')
    expect(text(html)).toContain('Done at 10:20 · MOCK-142 created after Bob approved')
    expect(labels(html)).toEqual([])
    expect(html).not.toContain('aria-label="Steps of this run"')
    expect(text(html).match(/MOCK-142/g)).toHaveLength(1)
  })

  it('declined: one line that says nothing was written, and never a ticket', () => {
    const html = card(replay(runRejected))
    expect(pill(html)).toBe('Declined')
    expect(text(html)).toContain('Ended at 10:18 · Bob declined: wrong version. Nothing was written.')
    expect(html).not.toMatch(/created|MOCK-/)
    expect(labels(html)).toEqual([])
  })

  it('beside the chat: drops its line, its Open and its Retry, which the panel has, and keeps its answers (a flow shows once)', () => {
    const html = card(replay(runFailure), { beside: true, shownInPanel: true })
    expect(html).not.toContain('aria-label="Steps of this run"')
    expect(buttons(html)).toEqual([])
    expect(text(html)).toContain('a retry is safe.')
  })

  it('beside the chat when finished: drops its settled line too, which the panel keeps under its own line', () => {
    const html = card(replay(runSuccess), { beside: true, shownInPanel: true })
    expect(pill(html)).toBe('Done')
    expect(text(html)).not.toContain('Done at')
  })

  it('a stop that can’t be retried offers Report to support once: on the card, or in the panel while the panel shows the run', () => {
    const unretryable = replay(runFailure.map((item) => (item.kind === 'run_failed' ? { ...item, data: { ...item.data, retryable: false } } : item)))
    const fixture = troubleshooting as TroubleshootingOut
    const advice: TroubleshootingOut = { ...fixture, answers: { ...fixture.answers, retry: { possible: false, asks_again: false }, next: 'report' } }
    expect(buttons(card(unretryable, { advice }))).toEqual(['Open', 'Report to support'])
    expect(buttons(card(unretryable, { advice, beside: true, shownInPanel: true }))).toEqual([])
  })

  it('keeps following its run when the chat draws it again, after a retry took the run off the stopped list', () => {
    const why: PlannerReply = { trace_id: null, answer: 'why_stopped', use_case_id: null, parts: [] }
    const thread = threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'Why did it stop?', chat: 'c1' }), { type: 'answered', reply: why, typed: 'Why did it stop?' })
    const drawn = (memory: (id: number) => CardMemory = () => newCardMemory()): string => {
      const session = createDevSession(null)
      const scope = session.cacheScope()
      const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
      client.setQueryData(['me', scope], ALICE)
      client.setQueryData(['home', scope], { ...(bobHome as HomeOut), stopped: [] })
      client.setQueryData(['people', scope], people.people)
      client.setQueryData(['use-cases', scope], [])
      return text(
        renderToStaticMarkup(
          <QueryClientProvider client={client}>
            <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
              <MemoryRouter>
                <Thread thread={thread} now={new Date('2026-11-04T12:00:00+08:00')} page={PAGE} memory={memory} />
              </MemoryRouter>
            </ApiProvider>
          </QueryClientProvider>,
        ),
      )
    }
    expect(drawn(), 'a card that kept no run finds nothing stopped').toContain('Nothing has stopped right now.')
    const kept = newCardMemory()
    kept.run.keep('run_01JB9')
    const again = drawn(() => kept)
    expect(again, 'the card kept its run with the message').not.toContain('Nothing has stopped right now.')
    expect(again).toContain('Reading the run')
  })

  /** One stream for one card: the stop, Alice's retry, then the run waits for a yes, writes and is done. */
  const STREAM = [
    ...runFailure,
    { run_id: 'run_01JB9', seq: 15, ts: '2026-11-04T02:20:00Z', actor: { kind: 'user', id: 'alice', display: 'Alice' }, summary: '', kind: 'run_retried', data: { leg: 'work', attempt: 2 } },
    ...runSuccess.filter((item) => item.seq > 1).map((item) => ({ ...item, run_id: 'run_01JB9', seq: item.seq + 14, ts: item.ts.replace('2026-11-03T02:', '2026-11-04T03:') })),
  ]

  it('moves in place from the run’s stream: the one card goes stopped, retrying, waiting, writing, then done', () => {
    const frames: string[] = []
    STREAM.reduce((model, item) => {
      const next = foldWire(model, [item], 'run_01JB9')
      if (next.seq >= 14) frames.push(card(next))
      return next
    }, emptyModel)
    const stageOfFrame = (html: string): string => {
      const said = text(html)
      if (pill(html) === 'Stopped') return 'stopped'
      if (said.includes('Now Retrying after a short wait…')) return 'retrying'
      if (pill(html) === 'Waiting for approval' && said.includes('Now Waiting for approval.')) return 'waiting'
      if (said.includes('Now Bob approved. Creating the ticket…')) return 'writing'
      if (pill(html) === 'Done' && said.includes('MOCK-142 created after Bob approved')) return 'done'
      return `unexpected: ${said}`
    }
    const stages = frames.map(stageOfFrame).filter((stage, index, all) => stage !== all[index - 1])
    expect(stages).toEqual(['stopped', 'retrying', 'waiting', 'writing', 'done'])
    const heads = new Set(frames.map((html) => /^<section[^>]*><div[^>]*><h3[^>]*>([^<]*)<\/h3>/.exec(html)?.[1]))
    expect(heads, 'every frame is the same card, headed by the run’s workflow').toEqual(new Set(['LangGraph release check']))
  })
})

describe('the Planner’s n8n answer', () => {
  const notHere: N8nReply = { trace_id: null, answer: 'n8n', said: 'Workflows don’t open in the platform’s n8n any more. Ask for a change in the chat.', parts: [] }

  it('says why, in words only, with no button', () => {
    expect(sayOf(notHere)).toBe(notHere.said)
    expect(wordsOnly(notHere, 'operator')).toBe(true)
    expect(buttons(draw(notHere))).toEqual([])
  })
})

describe('the core release check, already on the watchlist', () => {
  const WATCHED = statuses as WatchlistView
  const LANGGRAPH = { name: 'LangGraph', software_id: 'sw_01JBW00000000000000000002' }
  const asked = (words: string, mark: PartView['mark'], reason: PartView['reason'] = null): PartView => ({ text: words, mark, reason, note: null, choices: [] })
  const watch = (more: Partial<WatchlistReply> = {}): WatchlistReply => ({ trace_id: null, answer: 'watchlist', word: 'releases', software: 'LangGraph', already_listed: LANGGRAPH, also: null, covers: [], parts: [], ...more })
  const OWN_TIME: CantRowView = { kind: 'schedule', text: 'Every day at 9am', note: 'The Software watchlist checks all your software together, on one schedule. I can’t give one software its own time yet.', needs: 'new_tool', system: null, instead: null, unsupported: false }
  const EVERY_DAY = 'Every day at 9am, check LangGraph for new releases'
  const everyDay: CantReply = { trace_id: null, answer: 'cant', cant: [OWN_TIME], alternative: watch(), draft_words: EVERY_DAY, parts: [asked('Every day at 9am', 'cant', 'own_time'), asked('check LangGraph for new releases', 'will_do')] }
  const CORE = 'Every Monday, check LangGraph for a new release and create a Jira ticket'
  const core = watch({ word: 'release', covers: ['schedule', 'ticket'], parts: [asked('Every Monday', 'will_do'), asked('check LangGraph for a new release', 'will_do'), asked('create a Jira ticket', 'will_do')] })

  function chat(reply: PlannerReply, typed: string, watched: WatchlistView | null = WATCHED): string {
    const session = createDevSession(null)
    const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
    if (watched) client.setQueryData(['watchlist', session.cacheScope()], watched)
    const thread = threadReducer(threadReducer(EMPTY, { type: 'sent', text: typed, chat: 'c1' }), { type: 'answered', reply, typed })
    return renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <Thread thread={thread} now={new Date('2026-11-22T10:00:00+08:00')} page={PAGE} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
  }
  const answerOf = (html: string) => text(/<li[^>]*data-answer="true"[^>]*>([\s\S]*)<\/li>/.exec(html)?.[1] ?? '').replace(/^Planner ?:? /, '')
  const primaries = (html: string) => [...html.matchAll(/<(button|a)\b[^>]*class="[^"]*_primary_[^"]*"[^>]*>([\s\S]*?)<\/\1>/g)].map((m) => text(m[2] ?? ''))

  it('answers a time of its own with one card: where LangGraph stands, the one schedule, and the move of the whole watchlist as the main button', () => {
    const html = chat(everyDay, EVERY_DAY)
    expect(sayOf(everyDay)).toBe('LangGraph is already on the Software watchlist.')
    expect(answerOf(html)).toBe(
      'LangGraph is already on the Software watchlist. LangGraph Newer out You run 1.2.14. Newest is 1.2.16. The watchlist checks all 6 software every Monday at 9:00, not each one on its own. Check all 6 every day at 9:00 Open it',
    )
    expect(primaries(html), 'one main button, the move they asked for').toEqual(['Check all 6 every day at 9:00'])
  })

  it('never says it sets up something close when the alternative sets nothing up, nor says the can’t twice', () => {
    const html = answerOf(chat(everyDay, EVERY_DAY))
    expect(html).not.toContain('something close')
    expect(html).not.toContain('What I can’t do yet')
    expect(html).not.toContain('Can’t do')
    expect(html.match(/not each one on its own|its own time/g)).toHaveLength(1)
  })

  it('takes the schedule words and the count from the watchlist itself', () => {
    const fewer: WatchlistView = { ...WATCHED, software: WATCHED.software.slice(0, 3), schedule: { ...WATCHED.schedule!, day: 'weekdays', at: '08:30' } }
    const html = answerOf(chat(everyDay, EVERY_DAY, fewer))
    expect(html).toContain('The watchlist checks all 3 software every weekday at 8:30, not each one on its own.')
    expect(html).toContain('Check all 3 every day at 9:00')
  })

  it('still says the can’t once, in its own words with the old offer, before the watchlist has loaded', () => {
    const html = answerOf(chat(everyDay, EVERY_DAY, null))
    expect(html.match(/its own time/g)).toHaveLength(1)
    expect(html).toContain('Make the Software watchlist run Every day at 9am')
    expect(html).not.toContain('What I can’t do yet')
  })

  it('keeps the old words, its schedule included, for a watchlist of one, and never says “all 1”', () => {
    const one: WatchlistView = { ...WATCHED, software: WATCHED.software.filter((row) => row.name === 'LangGraph') }
    const html = answerOf(chat(everyDay, EVERY_DAY, one))
    expect(html).not.toContain('all 1')
    expect(html).toContain('The Software watchlist checks all your software together, every Monday at 9:00. I can’t give one software its own time yet.')
    expect(html).toContain('Make the Software watchlist run Every day at 9am')
  })

  it('never says the watchlist checks while it is paused, and its move is no longer the main button', () => {
    const paused: WatchlistView = { ...WATCHED, state: 'paused', schedule: { ...WATCHED.schedule!, next_at: null } }
    const html = chat(everyDay, EVERY_DAY, paused)
    expect(answerOf(html)).not.toMatch(/checks all 6|every Monday at 9:00/)
    expect(answerOf(html)).toContain('The Software watchlist checks all your software together, on one schedule. I can’t give one software its own time yet. Paused. No check runs until an Operator resumes it.')
    expect(buttons(html)).toContain('Make the Software watchlist run Every day at 9am')
    expect(primaries(html)).toEqual(['Open it'])
  })

  it('never ticks a schedule that is held, and says why it starts nothing', () => {
    const held: WatchlistView = { ...WATCHED, schedule: (heldSchedule as WatchlistView).schedule }
    const why = 'Not running: Alice is no longer on the People list. An Operator can take it over by saving the schedule.'
    const card = answerOf(chat(core, CORE, held))
    expect(card).not.toContain('Will do: When')
    expect(card).toContain(`Can’t do: When ${why}`)
    const own = chat(everyDay, EVERY_DAY, held)
    expect(answerOf(own)).not.toMatch(/checks all 6|every Monday at 9:00/)
    expect(answerOf(own)).toContain(why)
    expect(primaries(own)).toEqual(['Open it'])
  })

  it('sends the same request the old offer sent, whatever the watchlist is doing', () => {
    const one: WatchlistView = { ...WATCHED, software: WATCHED.software.slice(0, 1) }
    const paused: WatchlistView = { ...WATCHED, state: 'paused' }
    for (const view of [WATCHED, one, paused, undefined]) expect(ownTimeOffer(asked('Every day at 9am', 'cant', 'own_time'), view).request).toBe('Make the Software watchlist run Every day at 9am')
  })

  it('hides Build it with any n8n block only when the software card says the whole can’t', () => {
    const inChat = (reply: CantReply) => {
      const session = createDevSession(null)
      const client = new QueryClient()
      client.setQueryData(['watchlist', session.cacheScope()], WATCHED)
      return text(
        renderToStaticMarkup(
          <QueryClientProvider client={client}>
            <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
              <MemoryRouter>
                <ChatProvider>
                  <Answer reply={reply} typed={EVERY_DAY} page={PAGE} />
                </ChatProvider>
              </MemoryRouter>
            </ApiProvider>
          </QueryClientProvider>,
        ),
      )
    }
    expect(inChat(everyDay)).not.toContain('Build it with any n8n block')
    const email: CantRowView = { kind: 'where', text: 'email me', note: 'I can’t send email yet.', needs: 'new_system', system: 'email', instead: null, unsupported: false }
    expect(inChat({ ...everyDay, cant: [OWN_TIME, email], parts: [...everyDay.parts, asked('email me', 'cant', 'cant_do')] })).toContain('Build it with any n8n block')
    expect(inChat({ ...everyDay, alternative: watch({ already_listed: null }) }), 'the watch card says it too').not.toContain('Build it with any n8n block')
  })

  it('names the watchlist’s schedule in its own zone', () => {
    expect(watchlistRunsWords({ ...WATCHED.schedule!, time_zone: 'Europe/London' })).toBe('every Monday at 9:00 London time')
    expect(watchlistRunsWords(WATCHED.schedule!)).toBe('every Monday at 9:00')
  })

  it('lists every part of the core request on the one card as ticked rows, the ticket and its yes included', () => {
    const html = chat(core, CORE)
    expect(answerOf(html)).toBe(
      'LangGraph is already on the Software watchlist. LangGraph Newer out You run 1.2.14. Newest is 1.2.16. Will do: When Every Monday at 9:00 Will do: Then An upgrade ticket in Jira project MOCK, after approval Open it',
    )
    expect(primaries(html)).toEqual(['Open it'])
  })

  it('lists the same parts for software not watched yet, under Watch it, so the ticket is never dropped', () => {
    const k8s = watch({ software: 'Kubernetes', already_listed: null, word: 'release', covers: ['schedule', 'ticket'] })
    expect(answerOf(chat(k8s, CORE.replace('LangGraph', 'Kubernetes')))).toContain(
      'Kubernetes It isn’t on the watchlist, so I don’t know which version you run. Will do: When Every Monday at 9:00 Will do: Then An upgrade ticket in Jira project MOCK, after approval Watch it',
    )
  })

  it('reads a watchlist row from a platform that sends no covers', () => {
    const older = Object.fromEntries(Object.entries(core).filter(([key]) => key !== 'covers')) as unknown as WatchlistReply
    expect(answerOf(chat(older, CORE))).toBe('LangGraph is already on the Software watchlist. LangGraph Newer out You run 1.2.14. Newest is 1.2.16. Open it')
  })

  it('ticks only the parts the request named', () => {
    const plain = answerOf(chat(watch({ covers: ['schedule'] }), 'Every Monday at 9am, check LangGraph for new releases'))
    expect(plain).toContain('When Every Monday at 9:00')
    expect(plain).not.toContain('upgrade ticket')
    expect(answerOf(chat(watch(), 'is LangGraph on the watchlist?'))).not.toContain('Will do')
  })
})

describe('a can’t a card already names', () => {
  const LANGGRAPH = { name: 'LangGraph', software_id: 'sw_01JBW00000000000000000002' }
  const row = (words: string, note: string): CantRowView => ({ kind: 'schedule', text: words, note, needs: 'new_tool', system: null, instead: null, unsupported: false })
  const crossed = (words: string, reason: PartView['reason']): PartView => ({ text: words, mark: 'cant', reason, note: null, choices: [] })
  const alternative = (listed: boolean): WatchlistReply => ({ trace_id: null, answer: 'watchlist', word: 'watch', software: listed ? 'LangGraph' : 'Grafana', already_listed: listed ? LANGGRAPH : null, also: null, covers: [], parts: [] })

  it('is never drawn above the card too, whatever its reason', () => {
    const tooOften: CantReply = { trace_id: null, answer: 'cant', cant: [row('every 2 hours', 'I can’t run things that often yet.')], alternative: alternative(true), draft_words: null, parts: [crossed('every 2 hours', 'how_often')] }
    expect(draw(tooOften, { leftovers: true })).toBe('')
    expect(text(draw(tooOften, { watched: statuses as WatchlistView })).match(/every 2 hours/g)).toHaveLength(1)
  })

  it('keeps a time of its own on the card of a software that isn’t watched yet, and off the What I can’t do yet card', () => {
    const own: CantReply = { trace_id: null, answer: 'cant', cant: [row('every day at 8am', 'The Software watchlist checks all your software together, on one schedule. I can’t give one software its own time yet.')], alternative: alternative(false), draft_words: null, parts: [crossed('every day at 8am', 'own_time')] }
    expect(buttons(draw(own, { leftovers: true })), 'the card holds the time, never a line above it').toEqual([])
    expect(text(draw(own)), 'while the watchlist isn’t read, the card keeps the cross’s words').toContain('I can’t give one software its own time yet.')
    expect(text(draw(own))).not.toContain('What I can’t do yet')
    expect(sayOf(own)).toBe('Grafana is software, so it belongs on the Software watchlist, which checks the software on it for new releases.')
  })
})

describe('what they asked it never to do, or to do first (ADR 0083, decision 6)', () => {
  const NOTE = 'The Ask an Approver step sends the Approver a notice in Teams before the ticket is made. Keep the step and let that notice go, or remove the step.'
  const kept = { ...(setupCard as SetupCardReply), constraints: [{ text: 'Ask before creating it', note: null }, { text: 'Never post to Teams', note: NOTE }] }

  it('keeps each in their own words above the card, with what on the card needs what it rules out', () => {
    const html = draw(kept)
    expect(html).toContain('Your instructions')
    expect(html).toContain('Ask before creating it')
    expect(html).toContain('Never post to Teams')
    expect(html).toContain(NOTE)
  })

  it('says nothing when they stated none, as with the task state off', () => {
    expect(draw(setupCard as SetupCardReply)).not.toContain('Your instructions')
  })
})
