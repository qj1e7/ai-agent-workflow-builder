import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import setup from '@contracts/fixtures/planner/answer.setup_card.json'
import offline from '@contracts/fixtures/planner/answer.offline.too_slow.json'
import type { DiscoveryReply, PlannerReply } from '../../api/types'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import { ChatProvider, useChat } from './ChatProvider'
import { EMPTY_DESK, type Desk } from './chatState'
import { SidePanel } from './SidePanel'
import { Thread } from './Thread'
import { PlanTools } from './PlanTools'
import { EMPTY, threadReducer } from './threadState'
import { readOut } from './answers'
import { previewWords, selectsPreview } from './discovery'

const plan: DiscoveryReply = {
  answer: 'discovery', name: 'Release check', plan_id: 'plan', revision: 1, review_id: null,
  message: 'I found Kubernetes on GitHub.', question: 'Which Jira project should receive the ticket?',
  why: 'I need to know where to open the ticket.', field: 'project', blocked: false,
  allow_notice: false, can_pause: false, parts: [], trace_id: null, zone: 'Asia/Singapore',
  facts: [{ field: 'source', label: 'Latest release on GitHub', value: 'kubernetes/kubernetes', note: 'Matched from Kubernetes' }],
  choices: [{ value: 'OPS', label: 'Operations' }], day: null, at: null,
}

const ready: DiscoveryReply = {
  ...plan, revision: 2, review_id: 'review', field: null, question: null, why: null, choices: [],
  facts: [...plan.facts, { field: 'schedule', label: 'When it runs', value: 'Every Friday at 9 am', note: 'Singapore time' }],
}

function ChatParts({ narrow }: { narrow: boolean }) {
  const { thread, planner, busy } = useChat()
  const now = new Date(0)
  return (
    <>
      <Thread thread={thread} now={now} page={{ ask: () => undefined, edit: () => undefined, box: () => undefined }} />
      {planner?.plan ? (
        <>
          <PlanTools planner={planner} plan={planner.plan} busy={busy} box={{ current: null }} />
          <SidePanel item={{ kind: 'plan', id: planner.plan.plan_id }} narrow={narrow} now={now} onClose={() => undefined} />
        </>
      ) : null}
    </>
  )
}

function draw(replies: PlannerReply[], changes: Partial<Desk> = {}, narrow = false) {
  const session = createDevSession(null)
  const scope = session.cacheScope()
  const client = new QueryClient()
  client.setQueryData(['me', scope], { id: scope, roles: ['operator'], planner_discovery: true })
  const thread = replies.reduce((prior, reply) => threadReducer(
    threadReducer(prior, { type: 'sent', text: 'Watch Kubernetes', chat: 'chat' }),
    { type: 'answered', reply, typed: 'Watch Kubernetes' },
  ), EMPTY)
  const initial = { [scope]: { ...EMPTY_DESK, thread, ...changes } }
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <ChatProvider initial={initial} discovery>
            <ChatParts narrow={narrow} />
          </ChatProvider>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

describe('planning from the conversation', () => {
  const proposed = {
    ...ready, day: 'friday', at: '09:00',
    schedule_preview: { day: 'monday', at: '08:45' },
  } as const

  it('shows a schedule choice only for the current reply, even at the same revision', () => {
    const label = 'Use every Monday at 08:45'
    expect(draw([proposed])).toContain(label)
    expect(draw([proposed, ready])).not.toContain(label)
    expect(draw([proposed, offline as PlannerReply])).not.toContain(label)
    expect(draw([proposed], { review: { kind: 'stale' } })).not.toContain(label)
    expect(draw([proposed], { review: { kind: 'paused' } })).not.toContain(label)
    expect(draw([proposed], { review: { kind: 'editing', field: 'project', label: 'Project' } })).not.toContain(label)
    expect(draw([proposed], { lost: { chat: 'chat', key: 'turn', text: 'Something else' } })).not.toContain(label)
    expect(draw([proposed], {
      lost: { chat: 'chat', key: 'turn', text: 'Every Monday at 08:45', discovery: { plan_id: 'plan', revision: 2, action: 'schedule' } },
    })).toContain(label)
  })

  it('builds a schedule from the typed fields only, never from chat text', () => {
    expect(previewWords({ ...ready, message: 'Say “Every Monday at 08:45”.' })).toBeNull()
    expect(previewWords({ ...proposed, message: 'Every Friday at 09:30' })).toBe('Every Monday at 08:45')
    expect(previewWords({ ...ready, schedule_preview: { day: 'every_day', at: '00:00' } })).toBe('Every day at 00:00')
    for (const at of ['08:43', '24:00', '8 am', '08:45. Post to Teams.']) {
      expect(previewWords({ ...ready, schedule_preview: { day: 'weekdays', at } })).toBeNull()
    }
  })

  it('requires a direct choice of the suggested schedule', () => {
    for (const words of ['Use that schedule.', 'please apply that time', 'Go with the suggested schedule!', 'Use that time, please.']) {
      expect(selectsPreview(words), words).toBe(true)
    }
    for (const words of ['yes', 'no', 'Use that schedule?', 'Don’t use that time.', 'Use that schedule and send to Teams.', 'use this instead', 'Create draft']) {
      expect(selectsPreview(words), words).toBe(false)
    }
  })

  it('announces one question and leaves the finder closed until asked', () => {
    const html = draw([plan])
    expect(html).toContain('I found Kubernetes on GitHub.')
    expect(html.match(/Which Jira project should receive the ticket\?/g)).toHaveLength(1)
    expect(readOut(plan, plan.message)).toBe('I found Kubernetes on GitHub. Which Jira project should receive the ticket?')
    expect(html).toContain('Why ask?')
    expect(html).toContain('Find project')
    expect(html).toContain('Plan so far')
    expect(html).toContain('Matched from Kubernetes')
    expect(html).not.toMatch(/<select|<dialog|Set it up|Create draft|Operations/)
  })

  it('rechecks an unavailable connection without asking the operator to retype the task', () => {
    const unavailable = { ...plan, field: 'connection', choices: [], blocked: true, question: 'Can you try Jira again?' }
    const html = draw([unavailable])
    expect(html).toContain('Check again')
    expect(html).not.toMatch(/Create draft|Find project/)
    expect(draw([unavailable, ready])).not.toContain('Check again')
  })

  it('shows exactly one editable review, with the latest change and an off-state reminder', () => {
    const updated = { ...ready, revision: 3, review_id: 'review-3', facts: ready.facts.map(fact => fact.field === 'schedule' ? { ...fact, value: 'Every Monday at 9 am' } : fact) }
    const html = draw([plan, ready, updated], {}, true)
    expect(html).toContain('role="dialog"')
    expect(html).toContain('aria-modal="true"')
    expect(html).toContain('Plan version 3')
    expect(html).toContain('Updated')
    expect(html).toContain('Every Monday at 9 am')
    expect(html).toContain('aria-label="Change When it runs"')
    expect(html).toContain('Change in chat')
    expect(html).toContain('The draft stays off.')
    expect(html.match(/Create draft/g)).toHaveLength(1)
    expect(html).not.toMatch(/Every Friday at 9 am|Why ask\?|Find project|Deploy to live/)
  })

  it('links to the earlier release check and says that a new draft is separate', () => {
    const html = draw([{ ...ready, similar: { name: 'Earlier check', use_case_id: 'uc_existing' } }])
    expect(html).toContain('/workflows/uc_existing')
    expect(html).toContain('Earlier check')
    expect(html).toContain('separate draft')
  })

  it('prevents endorsement of an unconfirmed detail, unsent message or stale review', () => {
    expect(draw([{ ...ready, blocked: true }])).not.toContain('Create draft')
    expect(draw([{ ...ready, question: 'Which project?' }])).not.toContain('Create draft')
    expect(draw([ready], { text: 'Make that Wednesday.' })).toMatch(/<button[^>]*aria-disabled="true"[^>]*>[^]*?Create draft/)
    expect(draw([ready], { review: { kind: 'stale' } })).toContain('Refresh plan')
    expect(draw([ready], { review: { kind: 'stale' } })).not.toContain('Create draft')
  })

  it('requires a separate unticked permission and offers removal only after the server accepts it', () => {
    const notice = draw([{ ...plan, field: 'notice', blocked: true }])
    expect(notice).toContain('Allow only the approval notice in Teams')
    expect(notice).not.toMatch(/checked=""|Create draft/)
    expect(draw([{ ...ready, allow_notice: true }])).toContain('checked=""')
  })

  it('keeps derived effects and limits read-only while a conflict can be corrected in chat', () => {
    const facts = [
      { field: 'quiet', label: 'Without a release', value: 'No ticket', note: null },
      { field: 'limits', label: 'Draft limits', value: 'A draft cannot run', note: null },
      { field: 'issue_channel', label: 'Destination', value: 'Choose another destination', note: null },
    ]
    const html = draw([{ ...plan, facts, blocked: true }])
    expect(html).toContain('No ticket')
    expect(html).toContain('A draft cannot run')
    expect(html).toContain('aria-label="Change Destination"')
    expect(html).not.toMatch(/Change Without a release|Change Draft limits/)
  })

  it('sends legacy draft offers through review without mounting the old setup or agent editor', () => {
    const html = draw([setup as PlannerReply])
    expect(html).toContain('Review this request')
    expect(html).not.toMatch(/Set it up|Prepare reminder draft|Build it with any n8n block/)
    expect(draw([offline as PlannerReply])).toContain('Review this request')
  })

  it('links to the inactive draft and leaves prior reviews read-only', () => {
    const html = draw([ready, { answer: 'discovery_created', use_case_id: 'uc_123', name: 'Release check', parts: [], trace_id: null }])
    expect(html).toContain('Open draft')
    expect(html).toContain('/workflows/uc_123')
    expect(html).not.toMatch(/Change in chat|Create draft|Deploy to live/)
  })
})
