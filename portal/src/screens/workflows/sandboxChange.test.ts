import { describe, expect, it } from 'vitest'
import checked from '../../../../contracts/fixtures/builder/change.checked.json'
import checks from '../../../../contracts/fixtures/builder/change.checks.json'
import open from '../../../../contracts/fixtures/builder/change.open.json'
import workflowChange from '../../../../contracts/fixtures/builder/workflow-change.json'
import type { ChangeView, WorkflowChangeOut } from '../../api/types'
import { changeWords } from './sandboxChange'

const offer = (change: ChangeView): WorkflowChangeOut => ({ ...(workflowChange as WorkflowChangeOut), change })

describe('what a change says beside the workflow it changes', () => {
  it('says the platform’s words as they come, a turned-off workflow’s included', () => {
    const said = 'Open in your sandbox copy. The workflow stays turned off.'
    expect(changeWords(offer({ ...(open as ChangeView), said }))?.text).toBe(said)
  })

  it('says it is ready to deploy only when the platform says so', () => {
    expect(changeWords(offer(checks as ChangeView))?.text).toBe('Checked on practice systems.')
    expect(changeWords(offer(checked as ChangeView))?.text).toBe('Checked on practice systems. Deploy it to live when it’s ready.')
  })
})
