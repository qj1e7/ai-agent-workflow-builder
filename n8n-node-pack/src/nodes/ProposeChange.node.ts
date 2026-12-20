import { NodeOperationError } from 'n8n-workflow';
import type {
  IExecuteFunctions,
  ILoadOptionsFunctions,
  INodeExecutionData,
  INodePropertyOptions,
  INodeType,
  INodeTypeDescription,
} from 'n8n-workflow';
import { callApi, loadOptions } from '../api';

const TEXT_FIELDS = { title: 'Title', body: 'Details', subject: 'About' } as const;
const BRACES = /\{\{[\s\S]*?\}\}/;

/**
 * n8n fills in {{ }} only in a setting that starts with =. Without it, the braces stay as plain
 * text, and the Approver would read, and Jira would get, "release {{ $json.name }}". So the step
 * stops before anything joins the proposal, and says which setting to fix.
 */
function unfilled(this: IExecuteFunctions): string | undefined {
  const saved = this.getNode().parameters;
  for (const [name, label] of Object.entries(TEXT_FIELDS)) {
    const value = saved[name];
    if (typeof value === 'string' && !value.startsWith('=') && BRACES.test(value)) return label;
  }
  return undefined;
}

export class ProposeChange implements INodeType {
  description: INodeTypeDescription = {
    displayName: 'Propose a change',
    name: 'wabProposeChange',
    icon: 'file:propose.svg',
    group: ['transform'],
    version: 1,
    subtitle: 'Jira',
    description: 'Our block. Adds a change to the run’s proposal and writes nothing. Make the approved changes makes it.',
    defaults: { name: 'Propose a change' },
    inputs: ['main'],
    outputs: ['main'],
    properties: [
      {
        displayName: 'Change',
        name: 'action',
        type: 'options',
        noDataExpression: true,
        typeOptions: { loadOptionsMethod: 'getWriteActions' },
        default: '',
      },
      {
        displayName: 'Place',
        name: 'place',
        type: 'options',
        noDataExpression: true,
        typeOptions: { loadOptionsMethod: 'getPlaces', loadOptionsDependsOn: ['action'] },
        default: '',
        description: 'An allowed place for this change, as set in the Portal',
      },
      { displayName: 'Title', name: 'title', type: 'string', default: '' },
      { displayName: 'Details', name: 'body', type: 'string', typeOptions: { rows: 4 }, default: '' },
      {
        displayName: 'About',
        name: 'subject',
        type: 'string',
        default: '',
        description: 'What the change is about, such as "langgraph 1.2.0", so the same change is never made twice',
      },
    ],
  };

  methods = {
    loadOptions: {
      async getWriteActions(this: ILoadOptionsFunctions): Promise<INodePropertyOptions[]> {
        return loadOptions(this, 'write_actions');
      },
      async getPlaces(this: ILoadOptionsFunctions): Promise<INodePropertyOptions[]> {
        return loadOptions(this, 'places', { action: this.getCurrentNodeParameter('action') as string });
      },
    },
  };

  async execute(this: IExecuteFunctions): Promise<INodeExecutionData[][]> {
    const label = unfilled.call(this);
    if (label !== undefined) {
      throw new NodeOperationError(
        this.getNode(),
        `${label} still holds {{ }} that n8n did not fill in, so the change would show and write them as plain text. Start it with = to make it an expression.`,
      );
    }
    const field = (name: string) => this.getNodeParameter(name, 0) as string;
    await callApi(this, 'calls/propose', {
      action: field('action'),
      place: field('place'),
      title: field('title'),
      body: field('body'),
      subject: field('subject'),
    });
    return [this.getInputData()];
  }
}
