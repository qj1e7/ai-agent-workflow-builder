import { describe, expect, it } from 'vitest'
import checked from '../../../../contracts/fixtures/builder/change.checked.json'
import open from '../../../../contracts/fixtures/builder/change.open.json'
import workflowChange from '../../../../contracts/fixtures/builder/workflow-change.json'
import type { ChangeView, WorkflowChangeOut } from '../../api/types'
import { changeWords } from './sandboxChange'

const offer = (change: Partial<ChangeView> & Pick<ChangeView, 'state' | 'said'>, base: ChangeView): WorkflowChangeOut => ({ ...(workflowChange as WorkflowChangeOut), change: { ...base, ...change } })
const CHECKED = checked as ChangeView
const OPEN = open as ChangeView

describe('what a change says beside the workflow it changes', () => {
  it('says the workflow stays turned off, not paused, while the platform has it turned off', () => {
    const said = 'Open in your sandbox copy. The workflow stays paused.'
    expect(changeWords(offer({ state: 'open', said }, OPEN))?.text).toBe(said)
    expect(changeWords(offer({ state: 'open', said }, OPEN), true)?.text).toBe('Open in your sandbox copy. The workflow stays turned off.')
  })

  it('changes only the paused words, and only while the workflow is turned off', () => {
    const said = 'Version 3 is saved. The workflow stays paused, so it runs once someone resumes it.'
    expect(changeWords(offer({ state: 'open', said }, OPEN), true)?.text).toBe('Version 3 is saved. The workflow stays turned off, so it runs once someone resumes it.')
    expect(changeWords(offer({ state: 'open', said }, OPEN))?.text).toBe(said)
  })

  it('does not say it is ready to deploy beside a check that has to be fixed first', () => {
    const fixFirst = { ...CHECKED, can_deploy: false, why_not_deploy: 'Fix 1 check first.' }
    expect(changeWords(offer({ ...fixFirst }, CHECKED))?.text).toBe('Checked on practice systems.')
    expect(changeWords(offer({ ...CHECKED }, CHECKED))?.text).toBe('Checked on practice systems. Deploy it to live when it’s ready.')
  })
})
