import { describe, expect, it } from 'vitest'
import checked from '../../../../contracts/fixtures/builder/change.checked.json'
import checks from '../../../../contracts/fixtures/builder/change.checks.json'
import open from '../../../../contracts/fixtures/builder/change.open.json'
import workflowChange from '../../../../contracts/fixtures/builder/workflow-change.json'
import type { ChangeView, WorkflowChangeOut } from '../../api/types'
import { changeWords, sureDiscard } from './sandboxChange'

const offer = (change: ChangeView): WorkflowChangeOut => ({ ...(workflowChange as WorkflowChangeOut), change })

describe('what a change says beside the workflow it changes', () => {
  it('says the platform’s words as they come, a turned-off workflow’s included', () => {
    const said = 'Open in n8n. The workflow stays turned off.'
    expect(changeWords(offer({ ...(open as ChangeView), said }))?.text).toBe(said)
  })

  it('says it is ready to deploy only when the platform says so', () => {
    expect(changeWords(offer(checks as ChangeView))?.text).toBe('Checked on practice copies.')
    expect(changeWords(offer(checked as ChangeView))?.text).toBe('Checked on practice copies. Deploy it to live when it’s ready.')
  })
})

describe('Discard on a change, before it asks', () => {
  const carols = open as ChangeView

  it('names whose change it is when it is someone else’s, so nobody drops a copy they never saw (walk Z1, W1)', () => {
    expect(sureDiscard(carols, 'alice')).toBe('Discard Carol’s change and its sandbox copy?')
    expect(sureDiscard({ ...carols, back_to: 1 }, 'alice')).toBe('Discard Carol’s change?')
  })

  it('asks the opener plainly', () => {
    expect(sureDiscard(carols, 'carol')).toBe('Discard this change and its sandbox copy?')
    expect(sureDiscard({ ...carols, back_to: 1 }, 'carol')).toBe('Discard this change?')
  })
})
