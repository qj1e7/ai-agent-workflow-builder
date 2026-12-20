import { describe, expect, it } from 'vitest'
import type { ConnectionOut } from '../../api/types'
import { keyDestination, MODEL_CHECKING_WORDS, MODEL_UNCHECKED_WORDS, modelHealth } from './ModelTab'
import { OTHER_ADDRESS } from './settings'

const NOW = new Date('2026-11-09T03:00:00Z')
const model = (state: ConnectionOut['state']): ConnectionOut => ({
  id: 'model',
  name: 'AI model',
  practice: false,
  state,
  checked_at: '2026-11-09T02:00:00Z',
  last_ok_at: '2026-11-08T03:00:00Z',
  problem: state === 'working' ? null : 'Anthropic is not answering.',
  key_ends_in: 'x7',
  expires_at: null,
  fix: null,
})

describe('the saved model’s health (F21)', () => {
  it('never says it works while the health check has failed, and offers to try again', () => {
    const health = modelHealth(undefined, 'error', NOW)
    expect(health).toMatchObject({ label: 'Saved', tone: 'off', text: MODEL_UNCHECKED_WORDS, checked: null, retry: true })
  })

  it('says Saved and that it is checking while the health check is still loading', () => {
    expect(modelHealth(undefined, 'pending', NOW)).toMatchObject({ label: 'Saved', text: MODEL_CHECKING_WORDS, retry: false })
  })

  it('says Working only from the health check, with when it was checked', () => {
    expect(modelHealth(model('working'), 'success', NOW)).toMatchObject({ label: 'Working', tone: 'ok', text: null, checked: 'Checked today, 10:00', failing: false })
  })

  it('keeps the last known answer when a later read fails, and says when it was found', () => {
    expect(modelHealth(model('not_answering'), 'error', NOW)).toMatchObject({ label: 'Not working right now', tone: 'wait', failing: true, checked: 'Checked today, 10:00' })
  })

  it('says Not checked when nothing has been tried with the saved model yet', () => {
    expect(modelHealth(model('not_checked'), 'success', NOW)).toMatchObject({ label: 'Not checked', tone: 'off', failing: false })
  })
})

describe('where a typed key goes (F12)', () => {
  it('differs for each provider and each address, so changing either clears the key', () => {
    expect(keyDestination('openai', '')).not.toBe(keyDestination('anthropic', ''))
    expect(keyDestination(OTHER_ADDRESS, 'https://a.example')).not.toBe(keyDestination(OTHER_ADDRESS, 'https://b.example'))
    expect(keyDestination(OTHER_ADDRESS, ' https://a.example ')).toBe(keyDestination(OTHER_ADDRESS, 'https://a.example'))
  })
})
