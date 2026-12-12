import type { IExecuteFunctions, INodeExecutionData, INodeType, INodeTypeDescription } from 'n8n-workflow';
import { NodeOperationError } from 'n8n-workflow';
import { callApi } from '../api';

export class RecordTheRun implements INodeType {
  description: INodeTypeDescription = {
    displayName: 'Record the run',
    name: 'wabRecordTheRun',
    icon: 'file:record.svg',
    group: ['transform'],
    version: 1,
    subtitle: 'Portal',
    description:
      'Our block. Records the run in the Portal and checks that this version was approved, then passes its items on. The platform puts it after each trigger.',
    defaults: { name: 'Record the run' },
    inputs: ['main'],
    outputs: ['main'],
    properties: [],
  };

  async execute(this: IExecuteFunctions): Promise<INodeExecutionData[][]> {
    const { goes_on: goesOn } = await callApi(this, 'calls/record', {});
    if (typeof goesOn !== 'boolean') {
      throw new NodeOperationError(this.getNode(), 'Our platform sent an answer this block cannot read.');
    }
    // A run that ends at its first call, as a skipped one does, passes nothing on, so no block after it runs.
    return goesOn ? [this.getInputData()] : [[]];
  }
}
