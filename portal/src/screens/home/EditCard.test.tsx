import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import versioned from '../../../../contracts/fixtures/builder/use-case.versioned.json'
import edit from '../../../../contracts/fixtures/planner/answer.edit.json'
import editCant from '../../../../contracts/fixtures/planner/answer.edit.cant.json'
import editChoices from '../../../../contracts/fixtures/planner/answer.edit.choices.json'
import editClash from '../../../../contracts/fixtures/planner/answer.edit.clash.json'
import editHour from '../../../../contracts/fixtures/planner/answer.edit.hour.json'
import editHowOften from '../../../../contracts/fixtures/planner/answer.edit.how_often.json'
import editMissing from '../../../../contracts/fixtures/planner/answer.edit.missing.json'
import editUnclear from '../../../../contracts/fixtures/planner/answer.edit.unclear.json'
import editWatchlist from '../../../../contracts/fixtures/planner/answer.edit.watchlist.json'
import statuses from '../../../../contracts/fixtures/watchlist/statuses.json'
import { ApiProvider } from '../../api/context'
import { keys } from '../../api/queries'
import { createDevSession } from '../../api/session'
import type { EditReply, Me, PartView, UseCaseView, VersionView, WatchlistView } from '../../api/types'
import { ApiError, type ApiClient } from '../../api/client'
import { chatScheduleOptions, chatWatchlistOptions, undoOptions } from '../../api/workflowQueries'
import { CHANGED_SINCE_OPENED } from '../workflows/workflow'
import type { Page } from './AnswerCards'
import { CardMemoryContext, newCardMemory, type EditKept } from './cardMemory'
import { doneLine, doneSay, editView, NO_PICKS, openSay, pressSave, publishedVersion, saveProblem, sinceUnversioned, undoneNote, type Read, type Schedule } from './edit'
import { EditCard } from './EditCard'

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver'] }
const NOW = new Date('2026-11-05T15:00:00+08:00')
const PAGE: Page = { ask: () => undefined, edit: () => undefined, box: () => undefined }
const EDIT = edit as EditReply
const MONDAY_8 = { day: 'monday', at: '08:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null } as const
const WEEKDAYS_8 = { ...MONDAY_8, day: 'weekdays' } as const
const MORNING: UseCaseView = { ...(versioned as UseCaseView), use_case_id: 'uc_01JB8', name: 'Morning new-ticket check', version: 2, schedule: MONDAY_8, next_run_at: '2026-11-09T00:00:00Z' }
const WATCHLIST = statuses as WatchlistView
const SAVED: EditKept = { picks: { useCaseId: null, day: null, at: null }, phase: { kind: 'saved', target: { use_case_id: 'uc_01JB8', name: 'Morning new-ticket check', watchlist: false, before: { day: 'weekdays', at: '08:00' }, after: { day: 'monday', at: '08:00' } }, after: { day: 'monday', at: '08:00' }, version: 2 } }

const version = (n: number, via: VersionView['via']): VersionView => ({ version: n, at: '2026-11-05T01:10:00Z', by: 'alice', via, change: null, undid: null, running: false, publisher_unknown: false })

const WEEKDAYS: Schedule = { day: 'weekdays', at: '08:00' }
const read = (schedule: Schedule | null, version = 2): Read => ({ kind: 'read', schedule, version })

interface Drawn {
  readonly typed?: string
  readonly kept?: EditKept
  readonly useCase?: UseCaseView
  readonly versions?: readonly VersionView[]
  readonly about?: string | null
}

function draw(reply: EditReply, { typed = 'make the morning check run on Mondays only', kept, useCase = { ...MORNING, version: 1, schedule: WEEKDAYS_8 }, versions, about = null }: Drawn = {}): string {
  const session = createDevSession({ getItem: () => ALICE.id, setItem: () => undefined })
  const scope = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', scope], ALICE)
  queryClient.setQueryData(keys.watchlist(scope), WATCHLIST)
  queryClient.setQueryData(keys.useCase(scope, useCase.use_case_id), useCase)
  if (versions) queryClient.setQueryData(keys.versions(scope, useCase.use_case_id, useCase.version), versions)
  const memory = newCardMemory()
  if (kept) memory.edit.keep(kept)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <CardMemoryContext.Provider value={memory}>
            <EditCard reply={reply} typed={typed} page={PAGE} say={() => undefined} now={NOW} about={about} />
          </CardMemoryContext.Provider>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<(?:button|a)\b[^>]*>([\s\S]*?)<\/(?:button|a)>/g)].map((m) => text(m[1] ?? ''))
const primaries = (html: string) => (html.match(/class="[^"]*_primary_[^"]*"/g) ?? []).length
const sentence = (html: string) => text(/<p[^>]*id="[^"]*-sentence"[^>]*>([\s\S]*?)<\/p>/.exec(html)?.[1] ?? '')
const pill = (html: string) => text(/<span[^>]*data-edit-pill[^>]*>([\s\S]*?)<\/span>/.exec(html)?.[1] ?? '')
const status = (html: string) => text(/<span[^>]*data-edit-status[^>]*>([\s\S]*?)<\/span>/.exec(html)?.[1] ?? '')

describe('the edit card while it proposes a change', () => {
  it('draws its pill through the one Pill, so it has the sketch’s tint and icon and not plain text', () => {
    expect(draw(EDIT)).toMatch(/<span class="[^"]*pill[^"]*"[^>]*data-edit-pill[^>]*data-tone="wait"/)
  })

  it('shows only what changes, in one When row, the old schedule struck and the new one after it, Not saved, with Never mind and Save change as the one primary', () => {
    const html = draw(EDIT)
    expect(sentence(html), 'the card needs no lead: its head says what changes').toBe('')
    expect(html).toMatch(/<h3 id="[^"]*-heading" tabindex="-1">Change Morning new-ticket check<\/h3>/)
    expect(pill(html)).toBe('Not saved')
    expect(text(html)).toContain('Will do: When Weekdays 8:00 becomes Mon 8:00')
    expect(html, 'the old schedule is struck through').toMatch(/<s[^>]*>Weekdays 8:00<\/s>/)
    expect(buttons(html)).toEqual(['Never mind', 'Save change'])
    expect(primaries(html)).toBe(1)
  })

  it('never guesses a time: “at 9” asks 9:00 or 21:00 before Save, and “at 12” asks 0:00 or 12:00', () => {
    const html = draw(editHour as EditReply)
    expect(text(html)).toContain('Question: When Weekdays 8:00 becomes At 9:00 or 21:00?')
    expect(buttons(html)).toEqual(['9:00', '21:00', 'Never mind', 'Save change'])
    expect(text(draw({ ...(editHour as EditReply), hour: 12 }))).toContain('At 0:00 or 12:00?')
  })

  it('asks the time when it couldn’t read it, with Another time, and keeps the words it didn’t follow as a cross', () => {
    const html = draw(editUnclear as EditReply)
    expect(text(html)).toContain('What time should it run?')
    expect(buttons(html)).toEqual(['8:00', '9:00', '13:00', '17:00', 'Another time', 'Never mind', 'Save change'])
    expect(text(html)).toContain('Can’t do: “in the afternoon” I didn’t follow this part.')
  })

  it('holds Save for two days, with the cross, the reason, and no button that can’t work', () => {
    const html = draw(editClash as EditReply)
    expect(text(html)).toContain('Can’t do: “Mondays and Thursdays” I can only set one day.')
    expect(text(html)).toContain('Ask again without the part with a cross.')
    expect(buttons(html)).toEqual(['Never mind'])
    expect(text(html)).toContain('When Weekdays 8:00 Unchanged')
    expect(primaries(html)).toBe(0)
  })

  it('asks which workflow when the words could mean several, and saves nothing until one is picked', () => {
    const html = draw(editChoices as EditReply)
    expect(sentence(html)).toBe('Which workflow should I change?')
    expect(text(html)).toContain('Question: Workflow Which workflow?')
    expect(buttons(html)).toEqual(['Morning new-ticket check', 'Weekly closed-ticket summary'])
    expect(html, 'it is an edit card like every other state, with a heading that takes focus').toMatch(/<div data-card="edit"><section[^>]*><div[^>]*><h3[^>]*tabindex="-1">Change a workflow<\/h3>/)
  })

  it('reads “it” as the workflow the answer before was about, names it on the card, and lets them pick another', () => {
    const html = draw(editChoices as EditReply, { about: 'uc_01JB8', typed: 'make it daily' })
    expect(text(html)).toContain('Change Morning new-ticket check')
    expect(text(html)).toContain('Weekdays 8:00 becomes Daily 8:00')
    expect(buttons(html)).toEqual(['Pick another workflow', 'Never mind', 'Save change'])
  })

  it('never picks one of several workflows their words fit, even the one talked about before', () => {
    expect(sentence(draw(editChoices as EditReply, { about: 'uc_01JB8', typed: 'make the summary one daily' }))).toBe('Which workflow should I change?')
  })

  it('asks again when a fresh read shows the workflow changed since the answer, so an older card never saves an After worked out from the old schedule', () => {
    const stale = editView(EDIT, NO_PICKS, read({ day: 'monday', at: '09:00' }))
    expect(stale.kind).toBe('stale')
    expect(openSay(EDIT, stale, null)).toBe('Morning new-ticket check changed since I read it, and runs every Monday at 9:00 now. Ask again to change it.')
    expect(editView(EDIT, NO_PICKS, read({ day: 'weekdays', at: '08:00' })).kind, 'unchanged since').toBe('ready')
  })

  it('holds Save until the workflow is read, so a press before the read saves nothing', () => {
    const reading = editView(EDIT, NO_PICKS, { kind: 'reading' })
    expect(pressSave(reading, { kind: 'reading' })).toEqual({ kind: 'wait' })
    const press = pressSave(editView(EDIT, NO_PICKS, read(WEEKDAYS)), read(WEEKDAYS, 2))
    expect(press.kind === 'send' ? [press.target.use_case_id, press.after, press.known] : press, 'once read, it sends the change with the version it read').toEqual(['uc_01JB8', { day: 'monday', at: '08:00' }, 2])
    const html = draw(EDIT)
    expect(html, 'Save shows it is waiting while the workflow is read, which a drawing with no read yet is').toMatch(/aria-busy="true"[^>]*>[\s\S]*?Save change/)
  })

  it('says it couldn’t read the workflow, and offers no Save, when the read fails', () => {
    const failed = editView(EDIT, NO_PICKS, { kind: 'failed' })
    expect(failed.kind).toBe('unread')
    expect(openSay(EDIT, failed, null)).toBe('I couldn’t read Morning new-ticket check just now, so I can’t save this change. Ask again in a moment.')
    expect(pressSave(failed, { kind: 'failed' })).toEqual({ kind: 'none' })
  })

  it('names a check that doesn’t exist, says what the watchlist checks, and offers to watch it', () => {
    const html = draw(editMissing as EditReply)
    expect(sentence(html)).toBe('You don’t have a React check. React isn’t on the Software watchlist, which checks software every Monday.')
    expect(buttons(html)).toEqual(['Watch React'])
    expect(html).not.toContain('<section')
    const named = draw({ ...(editMissing as EditReply), missing: 'the morning check', software: null })
    expect(sentence(named)).toBe('You don’t have a workflow called “morning check”.')
    expect(buttons(named)).toEqual([])
  })

  it('answers a change it can’t make with the workflow’s name, keeps the question asked with it, and opens the workflow', () => {
    const html = draw(editCant as EditReply)
    expect(sentence(html)).toBe('From the chat I can only change when Morning new-ticket check runs.')
    expect(text(html)).toContain('Can’t do: “What needs my attention” Ask this on its own, and I’ll answer it.')
    expect(text(html)).not.toContain('“Pause the morning check”')
    expect(buttons(html)).toEqual(['Open Morning new-ticket check'])
    expect(html).toContain('href="/workflows/uc_01JB8"')
  })

  it('answers a change to the Software watchlist it can’t make with what the chat can do to it, and opens the Watchlist', () => {
    const watchlist = { ...(editCant as EditReply), use_case_id: 'uc_01JC2', name: 'Software watchlist', watchlist: true, software: 'React', parts: [] }
    const html = draw(watchlist)
    expect(sentence(html)).toBe('From the chat I can add software to the Software watchlist, remove it, or change when the watchlist runs.')
    expect(buttons(html)).toEqual(['Open the Watchlist'])
    expect(html).toContain('href="/workflows/uc_01JC2"')
  })

  it('says a day left out of a schedule plainly', () => {
    expect(sentence(draw(editHowOften as EditReply))).toBe('I can’t leave days out of a schedule yet.')
  })

  it('says a day left out plainly when the runtime says the change leaves out days, whatever its cross holds', () => {
    const cross = (text: string, reason: PartView['reason']): PartView => ({ text, mark: 'cant', reason, note: null, choices: [] })
    const leaves = (parts: PartView[]) => ({ ...(editHowOften as EditReply), leaves_out_days: true, parts }) as EditReply
    expect(sentence(draw(leaves([cross('no PH', 'how_often')])))).toBe('I can’t leave days out of a schedule yet.')
    expect(sentence(draw(leaves([cross('w/o PH', 'how_often')])))).toBe('I can’t leave days out of a schedule yet.')
    expect(sentence(draw(leaves([cross('skip the EOM close tickets', 'only_schedule')])))).toBe('I can’t leave days out of a schedule yet.')
    const monthly = { ...(editHowOften as EditReply), leaves_out_days: false, parts: [cross('monthly', 'how_often')] } as EditReply
    expect(sentence(draw(monthly))).toBe('I can’t run things monthly yet.')
  })

  it('says a workflow already runs so, with nothing to save', () => {
    const html = draw({ ...EDIT, after: { day: 'weekdays', at: '08:00' } })
    expect(sentence(html)).toBe('Morning new-ticket check already runs every weekday at 8:00.')
    expect(buttons(html)).toEqual([])
  })

  it('tells them saving the watchlist’s schedule makes them its owner', () => {
    const html = draw(editWatchlist as EditReply, { useCase: { ...MORNING, use_case_id: 'uc_01WL', version: 3, schedule: { ...MONDAY_8, at: '09:00' } } })
    expect(text(html)).toContain('Mon 9:00 becomes Daily 9:00')
    expect(text(html)).toContain('This changes when all 6 software on the watchlist are checked. Saving makes you the owner of this schedule.')
    expect(buttons(html)).toEqual(['Never mind', 'Save change'])
  })
})

describe('the edit card once they have pressed', () => {
  it('saved: Saved, says the version, with Open beside it and Undo, and no primary', () => {
    const html = draw(EDIT, { kept: SAVED, useCase: MORNING })
    expect(pill(html)).toBe('Saved')
    expect(status(html)).toBe('Saved as version 2.')
    expect(text(html)).toContain('Weekdays 8:00 becomes Mon 8:00')
    expect(buttons(html)).toEqual(['Open Morning new-ticket check', 'Undo the change to Morning new-ticket check'])
    expect(primaries(html)).toBe(0)
  })

  it('saved while paused: says it won’t run until they resume it', () => {
    const html = draw(EDIT, { kept: SAVED, useCase: { ...MORNING, state: 'paused', next_run_at: null } })
    expect(status(html)).toBe('Saved as version 2. It’s paused, so it won’t run until you resume it.')
  })

  it('changed again on its page since: names where, and takes Undo away so it never throws that change away', () => {
    const html = draw(EDIT, { kept: SAVED, useCase: { ...MORNING, version: 3 }, versions: [version(3, 'page'), version(2, 'chat'), version(1, null)] })
    expect(status(html)).toBe('Saved as version 2. Changed again since, on its page.')
    expect(buttons(html)).toEqual(['Open Morning new-ticket check'])
    const later = draw(EDIT, { kept: SAVED, useCase: { ...MORNING, version: 3 }, versions: [version(3, 'chat'), version(2, 'chat'), version(1, null)] })
    expect(status(later)).toBe('Saved as version 2. Changed again since, in a later answer.')
  })

  it('undone: Undone, back to the schedule before, with no button', () => {
    const undone: EditKept = { ...SAVED, phase: { ...SAVED.phase, kind: 'undone', version: 3 } as EditKept['phase'] }
    const html = draw(EDIT, { kept: undone, useCase: { ...MORNING, version: 3, schedule: WEEKDAYS_8 } })
    expect(pill(html)).toBe('Undone')
    expect(status(html)).toBe('Back to Weekdays 8:00.')
    expect(buttons(html)).toEqual([])
  })

  it('says in the note which version Undo went back to, and which version it saved as', () => {
    expect(undoneNote(2, 3)).toBe('Back to version 1, saved as version 3.')
  })

  it('saved the watchlist’s schedule: keeps no version, so offers no Undo, and says who owns it now', () => {
    const target = { use_case_id: 'uc_01WL', name: 'Keep our software up to date', watchlist: true, before: { day: 'monday' as const, at: '09:00' }, after: { day: 'every_day' as const, at: '09:00' } }
    const kept: EditKept = { picks: SAVED.picks, phase: { kind: 'saved', target, after: { day: 'every_day', at: '09:00' }, version: null } }
    const html = draw(editWatchlist as EditReply, { kept, useCase: { ...MORNING, use_case_id: 'uc_01WL' } })
    expect(status(html)).toBe('Saved.')
    expect(text(html)).toContain('This changed when all 6 software on the watchlist are checked, and made you the owner of this schedule.')
    expect(buttons(html)).toEqual(['Change it on the Software page'])
  })

  it('a save that kept no version says so once the schedule changed again, and stops naming a next run it no longer has', () => {
    const watch = { use_case_id: 'uc_01WL', name: 'Keep our software up to date', watchlist: true, before: { day: 'monday' as const, at: '09:00' }, after: { day: 'every_day' as const, at: '09:00' } }
    const phase = { kind: 'saved' as const, target: watch, after: { day: 'every_day' as const, at: '09:00' }, version: null }
    const since = sinceUnversioned(phase.after, read({ day: 'friday', at: '17:30' }))
    expect(since).toBe('Changed again since.')
    expect(sinceUnversioned(phase.after, read(phase.after)), 'still what they saved').toBeNull()
    expect(sinceUnversioned(phase.after, { kind: 'reading' }), 'not read yet').toBeNull()
    const now = { off: null, next: 'Mon 23 Nov, 9:00' }
    expect(doneSay(phase, now, since, undefined)).toBe('Saved. Changed again since.')
    expect(doneLine(phase, now, since)).toEqual({ words: 'Saved. Changed again since.', undo: false })
  })

  it('a save on a workflow the platform turned off never calls it paused or offers Resume', () => {
    const target = { use_case_id: 'uc_off', name: 'Weekly closed tickets', watchlist: false, before: { day: 'friday' as const, at: '17:00' }, after: { day: 'friday' as const, at: '16:00' } }
    const phase = { kind: 'saved' as const, target, after: target.after, version: 2 }
    const now = { off: 'turned_off' as const, next: null }
    expect(doneSay(phase, now, null, undefined)).toBe('Saved. Weekly closed tickets is turned off, so it won’t run until you turn it back on.')
    expect(doneLine(phase, now, null).words).toBe('Saved as version 2. It’s turned off, so it won’t run until you turn it back on.')
    const paused = { off: 'paused' as const, next: null }
    expect(doneSay(phase, paused, null, undefined)).toBe('Saved. Weekly closed tickets is paused, so it won’t run until you resume it.')
  })

  it('never mind: Not changed, with no button', () => {
    const html = draw(EDIT, { kept: { ...SAVED, phase: { kind: 'kept' } } })
    expect(pill(html)).toBe('Not changed')
    expect(buttons(html)).toEqual([])
  })
})

describe('saving and undoing from the card', () => {
  const answered = (data: unknown) => Promise.resolve({ data, response: { ok: true, status: 200 } })

  it('saves through the workflow’s schedule route, marked as a change from the chat with the version the card read, reads who published the newest version, and reads the workflow and the list again', async () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(keys.useCase('me', 'uc_01JB8'), { ...MORNING, version: 1 })
    queryClient.setQueryData(keys.useCases('me'), [{ ...MORNING, version: 1 }])
    const sent: unknown[] = []
    const client = {
      PUT: (path: string, init: unknown) => (sent.push([path, init]), answered(MORNING)),
      GET: (path: string) => (sent.push([path]), answered({ versions: [version(2, 'chat'), version(1, null)] })),
    } as unknown as ApiClient
    const options = chatScheduleOptions(client, queryClient, 'me')
    const change = { useCaseId: 'uc_01JB8', schedule: { day: 'monday' as const, at: '08:00' }, known: 1, seen: { day: 'weekdays' as const, at: '08:00' } }

    const saved = await options.mutationFn(change)
    options.onSuccess(saved)
    options.onSettled(saved, null, change)

    expect(saved.newest).toEqual(version(2, 'chat'))
    expect(sent).toEqual([
      ['/api/v1/use-cases/{use_case_id}/schedule', { params: { path: { use_case_id: 'uc_01JB8' } }, body: { day: 'monday', at: '08:00', via: 'chat', expected_version: 1, expected_schedule: { day: 'weekdays', at: '08:00' } } }],
      ['/api/v1/use-cases/{use_case_id}/versions'],
    ])
    expect(queryClient.getQueryState(keys.useCase('me', 'uc_01JB8'))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(keys.useCases('me'))?.isInvalidated).toBe(true)
  })

  it('a save a teammate’s change since refused says so, publishes nothing, and reads the workflow again, which turns the card into the answer that names the new schedule', async () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(keys.useCase('me', 'uc_01JB8'), { ...MORNING, version: 1 })
    const refused = { error: { detail: CHANGED_SINCE_OPENED }, response: { ok: false, status: 409 } }
    const client = { PUT: () => Promise.resolve(refused), GET: () => Promise.reject(new Error('nothing to read')) } as unknown as ApiClient
    const options = chatScheduleOptions(client, queryClient, 'me')
    const change = { useCaseId: 'uc_01JB8', schedule: { day: 'monday' as const, at: '08:00' }, known: 1, seen: { day: 'weekdays' as const, at: '08:00' } }

    const failure = await options.mutationFn(change).catch((error: unknown) => error)
    options.onSettled(undefined, failure, change)

    expect(saveProblem(failure, () => 'unused')).toBe('Changed since you opened it. Nothing was saved.')
    expect(saveProblem(new ApiError(503, { detail: 'n8n did not take the change in time, so nothing changed.' }), (error) => (error as Error).message)).toBe('Could not save the change. n8n did not take the change in time, so nothing changed.')
    expect(queryClient.getQueryState(keys.useCase('me', 'uc_01JB8'))?.isInvalidated, 'the workflow is read again').toBe(true)
    const now = editView(EDIT, NO_PICKS, read({ day: 'friday', at: '17:30' }, 2))
    expect(openSay(EDIT, now, null)).toBe('Morning new-ticket check changed since I read it, and runs every Friday at 17:30 now. Ask again to change it.')
    const same = editView(EDIT, NO_PICKS, read(WEEKDAYS, 2))
    expect(pressSave(same, read(WEEKDAYS, 2)), 'read again with the same schedule, Save sends the version and the schedule read now, as a draft keeps its version').toMatchObject({ kind: 'send', known: 2, seen: WEEKDAYS })
  })

  it('saves the watchlist’s schedule through its own route, with the version the card read', async () => {
    const queryClient = new QueryClient()
    const sent: unknown[] = []
    const client = { PUT: (path: string, init: unknown) => (sent.push([path, init]), answered(WATCHLIST)) } as unknown as ApiClient
    await chatWatchlistOptions(client, queryClient, 'me').mutationFn({ useCaseId: WATCHLIST.use_case_id, schedule: { day: 'friday', at: '08:00' }, known: WATCHLIST.version })
    expect(sent).toEqual([['/api/v1/watchlist/schedule', { body: { day: 'friday', at: '08:00', expected_version: WATCHLIST.version } }]])
  })

  it('undoes through the undo route, from the chat', async () => {
    const queryClient = new QueryClient()
    const sent: unknown[] = []
    const client = { POST: (path: string, init: unknown) => (sent.push([path, init]), answered({ ...MORNING, version: 3 })) } as unknown as ApiClient
    await undoOptions(client, queryClient, 'me').mutationFn({ useCaseId: 'uc_01JB8', version: 2 })
    expect(sent).toEqual([['/api/v1/use-cases/{use_case_id}/versions/{version}/undo', { params: { path: { use_case_id: 'uc_01JB8', version: 2 } }, body: { via: 'chat' } }]])
  })

  it('claims a version only when the save published it, so Undo never undoes a version it didn’t make', () => {
    const target = { use_case_id: 'uc_01JB8', name: 'Morning new-ticket check', watchlist: false, before: null, after: null }
    const mine = version(3, 'chat')
    expect(publishedVersion(target, { version: 3 }, mine, 'alice', 2)).toBe(3)
    expect(publishedVersion(target, { version: 3 }, mine, 'alice', undefined), 'with no read of the version before, nothing can be claimed').toBeNull()
    expect(publishedVersion(target, { version: 3 }, { ...mine, by: 'carol' }, 'alice', 2), 'a teammate made the same change first, so nothing was published').toBeNull()
    expect(publishedVersion(target, { version: 3 }, { ...mine, via: 'page' }, 'alice', 2), 'their own change on the page is not this card’s').toBeNull()
    expect(publishedVersion(target, { version: 1 }, version(1, null), 'alice', 1), 'the same schedule saved again, or a version lost after version 1').toBeNull()
    expect(publishedVersion(target, { version: 3 }, undefined, 'alice', 2), 'the versions could not be read').toBeNull()
    expect(publishedVersion({ ...target, watchlist: true }, { version: 4 }, mine, 'alice', 3), 'the watchlist keeps no versions').toBeNull()
  })
})
