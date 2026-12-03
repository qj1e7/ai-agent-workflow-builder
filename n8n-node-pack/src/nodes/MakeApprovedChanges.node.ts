import type { IExecuteFunctions, INodeExecutionData, INodeType, INodeTypeDescription } from 'n8n-workflow';
import { NodeOperationError } from 'n8n-workflow';
import { callApi } from '../api';

export class MakeApprovedChanges implements INodeType {
  description: INodeTypeDescription = {
    displayName: 'Make the approved changes',
    name: 'wabMakeApprovedChanges',
    icon: 'file:write.svg',
    group: ['output'],
    version: 1,
    subtitle: 'Jira',
    description: 'Our block. Makes the changes an Approver approved. Our platform holds the keys and checks for approval as it writes.',
    defaults: { name: 'Make the approved changes' },
    inputs: ['main'],
    outputs: ['main'],
    properties: [],
  };

  async execute(this: IExecuteFunctions): Promise<INodeExecutionData[][]> {
    const answer = await callApi(this, 'calls/write', {});
    const { made, of, results } = answer;
    if (typeof made !== 'number' || typeof of !== 'number') {
      throw new NodeOperationError(this.getNode(), 'Our platform sent an answer this block cannot read.');
    }
    // A test run ends at its first write as passed (spike DG-S2): nothing passes on, so no block after it runs.
    if (answer.test === true) {
      this.customData.set('wab_test', `Test run passed. It would make ${of} change${of === 1 ? '' : 's'}. Nothing was written.`);
      return [[]];
    }
    // Shown red on the block, so the error workflow reports the run as failed.
    if (made < of) throw new NodeOperationError(this.getNode(), `${made} of ${of} made`);
    return [[{ json: { made, of, results: results ?? [] } }]];
  }
}
