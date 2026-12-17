import { describe, expect, it } from 'vitest'
import confluenceWays from '../../../../contracts/fixtures/settings/system.form.confluence-ways.json'
import postgres from '../../../../contracts/fixtures/settings/system.form.postgres.json'
import zendesk from '../../../../contracts/fixtures/settings/system.form.zendesk.json'
import untested from '../../../../contracts/fixtures/settings/system.saved.not_available.json'
import systemsAlice from '../../../../contracts/fixtures/settings/systems.alice.json'
import { ApiError } from '../../api/client'
import type { FieldOut, SystemFormOut, SystemOut, SystemsView } from '../../api/types'
import type { SavedSystem } from './SystemForm'
import {
  addedLine,
  askedFields,
  checkedWords,
  doneWords,
  firstMissing,
  fillInWords,
  healthWords,
  initialValues,
  needsWords,
  nothingCalled,
  payloadOf,
  pickerRows,
  saveFailWords,
  shownFields,
  systemsNeedYou,
  wayOf,
} from './systems'

const VIEW = systemsAlice as SystemsView
const NOW = new Date('2026-12-03T03:00:00Z')
const [JIRA, , ZENDESK] = VIEW.added as [SystemOut, SystemOut, SystemOut]
const UNTESTED = (untested as SavedSystem).system
const ZEN = zendesk as SystemFormOut
const PG = postgres as SystemFormOut

describe('the line under a system’s name', () => {
  it('says who added it and when', () => {
    expect(addedLine(ZENDESK, NOW)).toBe('Added by Alice, today 10:02. Checked today 10:07.')
  })

  it('says a system the platform’s settings gave was there from the start, and who updated it', () => {
    expect(addedLine(JIRA, NOW)).toBe('Added when the platform was set up. Updated by Carol, today 10:07. Checked today 10:07.')
  })

  it('leaves out a check that never happened', () => {
    expect(addedLine({ ...ZENDESK, tested_at: null }, NOW)).toBe('Added by Alice, today 10:02.')
  })
})

describe('how many work', () => {
  it('counts only the ones that work, so one not tested never counts as working', () => {
    expect(healthWords(VIEW.added)).toBe('4 of 4 working.')
    expect(healthWords([...VIEW.added.slice(1), UNTESTED])).toBe('3 of 4 working.')
    expect(healthWords([])).toBe('No systems added yet.')
  })

  it('wants someone only for a system that does not work', () => {
    expect(systemsNeedYou(VIEW.added)).toBe(false)
    expect(systemsNeedYou([{ state: 'not_working' }])).toBe(true)
    expect(systemsNeedYou(undefined)).toBe(false)
  })

  it('says the one word for each state in a check’s result', () => {
    expect(checkedWords(ZENDESK)).toBe('Checked just now. Zendesk answered.')
    expect(checkedWords({ ...ZENDESK, state: 'not_working', state_words: 'Zendesk didn’t accept it.' })).toBe('Checked just now. Zendesk didn’t accept it.')
    expect(checkedWords(UNTESTED)).toBe('Airtable has no test now, so it is Not tested.')
  })
})

describe('the picker', () => {
  it('filters by name, whatever the case', () => {
    expect(pickerRows(VIEW.offered, 'zen').map((row) => row.name)).toEqual(['Zendesk'])
    expect(pickerRows(VIEW.offered, '  GIT ').map((row) => row.name)).toEqual(['GitLab', 'GitHub'])
  })

  it('puts the added ones last and leaves them, and the ones n8n needs something for, unpickable with their reason', () => {
    const rows = pickerRows(VIEW.offered, '')
    expect(rows).toHaveLength(21)
    expect(rows.slice(-4).map((row) => [row.name, row.reason])).toEqual([['Jira', 'Added'], ['Slack', 'Added'], ['Zendesk', 'Added'], ['PagerDuty', 'Added']])
    expect(rows.find((row) => row.name === 'Microsoft Teams')?.reason).toBe("Needs setup. Signing in to Microsoft needs an app the platform doesn’t have yet.")
    expect(rows.filter((row) => row.reason === null).map((row) => row.system)).toContain('gitlab')
  })

  it('says when nothing matches', () => {
    expect(pickerRows(VIEW.offered, 'xyz')).toEqual([])
    expect(nothingCalled(' xyz ')).toBe('Nothing called “xyz” in n8n’s list.')
  })
})

describe('the form n8n describes', () => {
  it('starts every field empty but a default, and never prefills a secret', () => {
    expect(initialValues(ZEN.fields)).toEqual({ subdomain: '', email: '', apiToken: '' })
    expect(initialValues(PG.fields)).toEqual({ host: '', database: 'postgres', user: 'postgres', password: '', ssl: 'disable', port: '5432' })
  })

  it('counts the fields shown, in words', () => {
    expect(needsWords('Zendesk', 3, false)).toBe('n8n says Zendesk needs 3 things.')
    expect(needsWords('Linear', 1, false)).toBe('n8n says Linear needs one thing.')
    expect(needsWords('Confluence', 2, true)).toBe('Confluence needs 2 things.')
  })

  it('names the first required field still empty, and nothing once they are filled', () => {
    expect(fillInWords(firstMissing(ZEN.fields, initialValues(ZEN.fields)) as FieldOut)).toBe('Fill in Subdomain first')
    expect(firstMissing(ZEN.fields, { subdomain: 'c', email: ' ', apiToken: 'k' })?.label).toBe('Email')
    expect(firstMissing(ZEN.fields, { subdomain: 'c', email: 'e', apiToken: 'k' })).toBeUndefined()
    expect(firstMissing(PG.fields, initialValues(PG.fields))?.label).toBe('Host')
    expect(firstMissing(PG.fields, { ...initialValues(PG.fields), host: 'db.devnet.example' })?.label).toBe('Password')
  })

  it('hides a field until each field it depends on holds one of its values', () => {
    const fields: FieldOut[] = [
      { name: 'auth', label: 'Sign in with', kind: 'choice', required: true, default: null, placeholder: null, choices: [{ value: 'key', label: 'A key' }, { value: 'user', label: 'A user' }], shown_when: [] },
      { name: 'key', label: 'Key', kind: 'secret', required: true, default: null, placeholder: null, choices: [], shown_when: [{ field: 'auth', values: ['key'] }] },
    ]
    expect(shownFields(fields, { auth: 'user', key: '' }).map((f) => f.name)).toEqual(['auth'])
    expect(firstMissing(fields, { auth: 'user', key: '' })).toBeUndefined()
    expect(shownFields(fields, { auth: 'key', key: '' }).map((f) => f.name)).toEqual(['auth', 'key'])
    expect(firstMissing(fields, { auth: 'key', key: '' })?.name).toBe('key')
  })

  it('sends numbers as numbers, a switch as a yes or no, and leaves out an optional field left empty', () => {
    const values = { ...initialValues(PG.fields), password: 'pw', host: ' ' }
    expect(payloadOf(PG.fields, values)).toEqual({ database: 'postgres', user: 'postgres', password: 'pw', ssl: 'disable', port: 5432 })
    const withSwitch: FieldOut[] = [{ name: 'tls', label: 'Use TLS', kind: 'switch', required: false, default: true, placeholder: null, choices: [], shown_when: [] }]
    expect(payloadOf(withSwitch, initialValues(withSwitch))).toEqual({ tls: true })
  })

  it('sends none of a field that is hidden', () => {
    const fields: FieldOut[] = [
      { name: 'a', label: 'A', kind: 'text', required: false, default: null, placeholder: null, choices: [], shown_when: [{ field: 'b', values: ['x'] }] },
      { name: 'b', label: 'B', kind: 'text', required: false, default: null, placeholder: null, choices: [], shown_when: [] },
    ]
    expect(payloadOf(fields, { a: 'seen', b: 'y' })).toEqual({ b: 'y' })
  })
})

describe('what is said when a save ends', () => {
  it('says a new system is added and works, and an updated one is updated', () => {
    expect(doneWords('Zendesk', 'new', 'passed')).toBe('Zendesk is added. It is Working.')
    expect(doneWords('Zendesk', 'working', 'passed')).toBe('Zendesk is updated.')
    expect(doneWords('Zendesk', 'not_working', 'passed')).toBe('Zendesk is working again.')
  })

  it('never says Working for a system nothing could test', () => {
    expect(doneWords('Airtable', 'new', 'not_available')).toBe('Airtable is added. It is Not tested.')
    expect(doneWords('Airtable', 'not_working', 'not_available')).toBe('Airtable is updated. It is Not tested.')
  })

  it('gives the platform’s own words for a refusal or a try-again, and its usual words for anything else', () => {
    const fallback = () => 'The platform could not be reached.'
    expect(saveFailWords(new ApiError(422, { detail: 'Zendesk didn’t accept it. n8n said: Bad token' }), fallback)).toBe('Zendesk didn’t accept it. n8n said: Bad token')
    expect(saveFailWords(new ApiError(503, { detail: 'n8n didn’t answer. Try again in a moment.' }), fallback)).toBe('n8n didn’t answer. Try again in a moment.')
    expect(saveFailWords(new TypeError('Failed to fetch'), fallback)).toBe(fallback())
  })
})

describe('the way a typed address connects', () => {
  const form = confluenceWays as SystemFormOut
  const way = (address: string) => {
    const found = wayOf(form, { address })
    return found === null ? 'not yet' : (found.at ?? 'elsewhere')
  }

  it.each(['', '  ', 'codesparks', 'codesparks.', 'codesparks.atl', 'codesparks.atlassian.ne', 'https://codesparks.at'])('waits while “%s” could still become a site of Atlassian', (typed) => {
    expect(way(typed)).toBe('not yet')
  })

  it.each(['codesparks.atlassian.net', 'https://CODESPARKS.Atlassian.net/wiki', 'codesparks.atlassian.net.'])('takes “%s” as a site of Atlassian', (typed) => {
    expect(way(typed)).toBe('atlassian.net')
  })

  it.each(['wiki.codesparks.example', 'https://wiki.company.net/wiki', 'notatlassian.net', 'wiki.atlassian.net.example', 'http://mock-confluence:8400/wiki'])('takes “%s” as one the company hosts', (typed) => {
    expect(way(typed)).toBe('elsewhere')
  })

  it('sends only what the address asks for, whatever was typed before it', () => {
    const values = { address: 'codesparks.atlassian.net', accessToken: 'typed-before', clientId: 'an-id', clientSecret: 'a-secret' }
    expect(payloadOf(askedFields(form, values), values)).toEqual({ address: 'codesparks.atlassian.net', clientId: 'an-id', clientSecret: 'a-secret' })
  })
})
