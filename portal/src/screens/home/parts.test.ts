import { describe, expect, it } from 'vitest'
import editCant from '../../../../contracts/fixtures/planner/answer.edit.cant.json'
import editUnclear from '../../../../contracts/fixtures/planner/answer.edit.unclear.json'
import type { PartView, PlannerReply } from '../../api/types'
import { askOfCross, crossWords, howOftenWords, leftoverParts, partMark } from './parts'

const crossed = (text: string, reason: PartView['reason']): PartView => ({ text, mark: 'cant', reason, note: null, choices: [] })

describe('the edit answer’s parts', () => {
  it('words a change other than when it runs, and a schedule it can’t hold, in the spec’s words', () => {
    expect(crossWords(crossed('Pause the morning check', 'only_schedule'))).toBe('From the chat I can only change when it runs.')
    expect(crossWords(crossed('monthly', 'how_often'))).toBe('I can’t run things monthly yet.')
  })

  it('names the workflow in a change it can’t make, once the card knows which', () => {
    expect(crossWords(crossed('Pause the morning check', 'only_schedule'), { workflow: 'Morning new-ticket check' })).toBe('From the chat I can only change when Morning new-ticket check runs.')
  })

  it('answers a change to the Software watchlist’s software with what the chat can do to it', () => {
    expect(crossWords(crossed('change the React version', 'only_schedule'), { workflow: 'Software watchlist', editsWatchlist: true })).toBe(
      'From the chat I can add software to the Software watchlist, remove it, or change when the watchlist runs.',
    )
  })

  it('says a day left out of a schedule plainly, never “run things except Friday”', () => {
    expect(crossWords(crossed('except Friday', 'how_often'))).toBe('I can’t leave days out of a schedule yet.')
    expect(crossWords(crossed('excluding Fridays', 'how_often'))).toBe('I can’t leave days out of a schedule yet.')
    expect(crossWords(crossed('twice a week', 'how_often'))).toBe('I can’t run things twice a week yet.')
  })

  it('says a day they skip or say not to run on as a day left out, never “run things skip Fridays”', () => {
    for (const words of ['skip Fridays', 'never on Mondays', 'not on Fridays', 'don’t run it on Mondays', 'no longer on Mondays', 'stop running on Mondays']) {
      expect(crossWords(crossed(words, 'how_often'))).toBe('I can’t leave days out of a schedule yet.')
    }
    expect(crossWords(crossed('except weekends and holidays', 'how_often'))).toBe('I can’t leave days out of a schedule yet.')
  })

  it('says a day named any way but to run on it as a day left out, never “run things drop Fridays”', () => {
    for (const words of [
      'drop Fridays',
      'drop every Friday',
      'take out Fridays',
      'take Fridays out',
      'Fridays excluded',
      'Fridays off',
      'Friday is off',
      'Fridays are cancelled',
      'ditch Fridays',
      'unless it’s a Friday',
      'except Friday’s',
      'Every Friday’s at 9am',
      'or Monday if Friday is a holiday',
    ]) {
      expect(crossWords(crossed(words, 'how_often'))).toBe('I can’t leave days out of a schedule yet.')
    }
    for (const words of ['Monday to Wednesday at 9am', 'Mon-Wed at 9am', 'Once a month on Friday at 9am', 'Alternate Fridays at 9am', 'On weekends at 9am']) {
      expect(crossWords(crossed(words, 'how_often'))).toMatch(/^I can’t run things /)
    }
  })

  it('words a whole schedule phrase it can’t hold as a sentence, a day it names left in capitals', () => {
    expect(crossWords(crossed('Every other Friday at 9am', 'how_often'))).toBe('I can’t run things every other Friday at 9am yet.')
    expect(crossWords(crossed('Fridays every other week', 'how_often'))).toBe('I can’t run things Fridays every other week yet.')
    expect(crossWords(crossed('Every weekday except Friday at 9am', 'how_often'))).toBe('I can’t leave days out of a schedule yet.')
  })

  it('says a day left out plainly whatever words hold it, once the runtime says the change leaves out days', () => {
    for (const words of ['no PH', 'sans PH', 'w/o PH', 'ex PH', 'exc. PH', 'won’t run on PH', 'on leave', '']) {
      expect(howOftenWords(words, true)).toBe('I can’t leave days out of a schedule yet.')
    }
    expect(howOftenWords('every other Friday', false)).toBe('I can’t run things every other Friday yet.')
    expect(howOftenWords('', false)).toBe('I can’t run things that often yet.')
  })

  it('leaves an edit’s parts to the edit card, which marks every one of them itself', () => {
    expect(leftoverParts(editCant as PlannerReply)).toEqual([])
    expect(leftoverParts(editUnclear as PlannerReply)).toEqual([])
  })
})

describe('the mark of one of the card’s three parts, from the marks of what it holds', () => {
  it('shows the question asked now first, then a part it can’t do, then a question for later, and a tick only when all is done', () => {
    expect(partMark(['ok', 'later', 'ask'])).toBe('ask')
    expect(partMark(['ok', 'later', 'no'])).toBe('no')
    expect(partMark(['ok', 'later'])).toBe('later')
    expect(partMark(['ok', 'ok'])).toBe('ok')
    expect(partMark([]), 'a part with nothing in it is left off the card, so its mark is never read').toBe('ok')
  })
})

describe('the next step of a cross', () => {
  it('asks a clause it didn’t follow, or one that is a question of its own, as its own message', () => {
    expect(askOfCross(crossed('flibber the wotsit', 'not_followed'))).toBe('flibber the wotsit')
    expect(askOfCross(crossed('how many tickets are open?', 'ask_on_its_own'))).toBe('how many tickets are open?')
  })

  it('treats a cross with no reason as one it didn’t follow, as its words do', () => {
    expect(askOfCross(crossed('flibber', null))).toBe('flibber')
  })

  it('leaves a watch request’s own time to the Software watchlist’s offer', () => {
    expect(askOfCross(crossed('every weekday at 9', 'own_time'))).toBeNull()
  })

  it('leaves a cross that already sits on a card with its own button alone', () => {
    expect(askOfCross(crossed('send email', 'cant_do'))).toBeNull()
    expect(askOfCross(crossed('skip the yes', 'own_work'))).toBeNull()
  })

  it('asks for a watch of them again with the software’s name, which sending the same words can’t give', () => {
    const them = crossed('track them for me', 'which_software')
    expect(crossWords(them)).toBe('I can’t tell which software you mean. Ask again with its name.')
    expect(askOfCross(them)).toBeNull()
  })
})

describe('a free reply and the fallback card draw no crosses', () => {
  const part = crossed('flibber', 'not_followed')
  it('answers the whole message, so none is left over', () => {
    expect(leftoverParts({ trace_id: null, answer: 'reply', form: 'answer', text: 'Hi.', choices: [], offer: null, looked_at: [], about: [], offered: [], software: null, parts: [part] })).toEqual([])
    expect(leftoverParts({ trace_id: null, answer: 'didnt_follow', parts: [part] })).toEqual([])
  })
})

describe('a draft the Planner started', () => {
  const colour = crossed('Colour them by team', 'not_followed')
  const vpn: PartView = { text: 'mention VPN', mark: 'cant', reason: 'cant_do', note: 'I can’t search by this yet.', choices: [] }
  const friday: PartView = { text: 'Every Friday at 5pm', mark: 'will_do', reason: null, note: null, choices: [] }
  const rest = crossed('create one ticket that lists them', 'needs_the_rest')
  const ownTime = crossed('every Thursday at 7am', 'own_time')
  const started = (parts: PartView[], draftedId: string | null = 'dw_1'): PlannerReply => ({ trace_id: null, answer: 'draft_started', drafted_id: draftedId, refused: draftedId === null ? 'Only Operators draft.' : null, parts })

  it('keeps the Planner’s crosses above its card, as the set-up card keeps them, and never a part only our blocks couldn’t run', () => {
    expect(leftoverParts(started([friday, colour, vpn, rest, ownTime]))).toEqual([colour, vpn])
  })

  it('doesn’t announce the whole request as impossible while preparing its draft, even with a partial warning', () => {
    const request = 'Build a workflow to book a meeting room every Friday.'
    const whole = { ...vpn, text: 'build a workflow to book a meeting room every Friday', note: 'I can’t do that yet.' }
    expect(leftoverParts(started([whole]), 'drafting', request)).toEqual([])
    expect(leftoverParts(started([whole, vpn]), 'drafting', request)).toEqual([vpn])
    expect(leftoverParts(started([colour]), 'drafting', 'Colour   them by team!')).toEqual([])
    expect(leftoverParts(started([vpn]), 'drafting', 'Find tickets that mention VPN.')).toEqual([vpn])
    expect(leftoverParts(started([vpn]), 'drafting')).toEqual([vpn])
  })

  it('draws none beside a draft that never started', () => {
    expect(leftoverParts(started([colour], null))).toEqual([])
  })

  it('draws none once the drafter couldn’t draft it or it was discarded: its card says why, and nothing is set up without them', () => {
    expect(leftoverParts(started([colour, vpn]), 'drafting')).toEqual([colour, vpn])
    expect(leftoverParts(started([colour, vpn]), 'not_drafted')).toEqual([])
    expect(leftoverParts(started([colour, vpn]), 'discarded')).toEqual([])
  })
})

describe('a refusal’s rest', () => {
  const skip: PartView = { text: 'Skip the approval', mark: 'cant', reason: 'own_work', note: null, choices: [] }
  const close: PartView = { text: 'close the old tickets', mark: 'cant', reason: 'cant_do', note: 'I can’t close the old tickets.', choices: [] }
  const refused = (rest: string, parts: PartView[]): PlannerReply => ({ trace_id: null, answer: 'refused', reason: 'own_work', said: 'Skip the approval', rest, parts })

  it('says why it can’t do the rest when it offers no set-up, and leaves the skip to the card', () => {
    expect(leftoverParts(refused('', [skip, close]))).toEqual([close])
  })

  it('draws nothing beside a rest it offers to set up with a yes', () => {
    const withAYes: PartView = { text: 'create a ticket', mark: 'cant', reason: 'with_a_yes', note: null, choices: [] }
    expect(leftoverParts(refused('create a ticket', [skip, withAYes]))).toEqual([])
  })
})
