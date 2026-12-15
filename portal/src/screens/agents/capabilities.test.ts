import { describe, expect, it } from 'vitest'
import capabilitiesFixture from '../../../../contracts/fixtures/planner/capabilities.json'
import connectionsFixture from '../../../../contracts/fixtures/settings/connections.json'
import type { CapabilitiesView, CapabilityView, ConnectionOut } from '../../api/types'
import { boxOf, capabilityNote, settingsPathFor } from './capabilities'

const LINES = (capabilitiesFixture as unknown as CapabilitiesView).capabilities
const line = (connection: CapabilityView['connection'], needsModel: boolean): CapabilityView => ({ ...LINES[0]!, connection, needs_model: needsModel })
const connections = (states: Record<string, ConnectionOut['state']>): ConnectionOut[] =>
  (connectionsFixture.connections as unknown as ConnectionOut[]).map((c) => ({ ...c, state: states[c.id] ?? 'working' }))

describe('the Settings tab that holds a line’s fix', () => {
  it('is the AI model tab when the model is what is missing, even for a line that also uses Jira', () => {
    expect(settingsPathFor(line('jira', true), connections({ model: 'not_set_up' }))).toBe('/settings?tab=model')
    expect(settingsPathFor(line(null, true))).toBe('/settings?tab=model')
  })

  it('is Connections when the line’s own connection is what is broken, whatever the model says', () => {
    expect(settingsPathFor(line('jira', true), connections({ jira: 'not_answering', model: 'not_set_up' }))).toBe('/settings?tab=systems')
    expect(settingsPathFor(line('jira', false), connections({ jira: 'not_answering' }))).toBe('/settings?tab=systems')
    expect(settingsPathFor(line('jira', true))).toBe('/settings?tab=systems')
  })
})

describe('the box a line is drawn in', () => {
  const explain = LINES.find((entry) => entry.id === 'workflows.explain')
  const drafter = LINES.find((entry) => entry.id === 'workflows.draft')

  it('puts a ready duty of the platform in Every workflow can, and says nothing more on its line', () => {
    expect(explain?.plain).toBe('Explain any workflow')
    expect(explain?.state).toBe('ready')
    expect(boxOf(explain!)).toBe('workflow')
    expect(capabilityNote(explain!, undefined, new Date('2026-11-16T09:00:00+08:00'))).toBe('')
  })

  it('puts the drafter, which drafts only what the Planner’s blocks can’t lay out, with what agents can do', () => {
    expect(drafter?.platform).toBe(true)
    expect(boxOf(drafter!)).toBe('agents')
  })

  it('puts a ready line that uses a tool in Agents can', () => {
    expect(boxOf({ ...LINES[0]!, state: 'ready', platform: false })).toBe('agents')
  })

  it('never puts a line that is not ready in a box of what can be done', () => {
    expect(boxOf({ ...explain!, state: 'needs_setup' })).toBe('setup')
    expect(boxOf({ ...explain!, state: 'down' })).toBe('down')
    expect(boxOf({ ...explain!, state: 'planned' })).toBeNull()
    expect(boxOf({ ...explain!, state: 'unsupported' })).toBeNull()
  })
})

describe('a line that is down', () => {
  it('says why first, in the platform’s words, then what to do', () => {
    const down: CapabilityView = {
      ...LINES[0]!,
      state: 'down',
      why: 'Anthropic refused the last call: your credit or quota is used up.',
      fix: 'Add credit with the provider, then try again.',
      last_ok_at: null,
      platform: false,
      tools: [],
      agents: [],
    }
    expect(capabilityNote(down, undefined, new Date('2026-11-16T09:00:00+08:00'))).toBe(
      'Anthropic refused the last call: your credit or quota is used up. Add credit with the provider, then try again.',
    )
  })
})
