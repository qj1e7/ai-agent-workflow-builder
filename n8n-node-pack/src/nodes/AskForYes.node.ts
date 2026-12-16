import { createHash } from 'node:crypto';
import type {
  IDataObject,
  IExecuteFunctions,
  INodeExecutionData,
  INodeType,
  INodeTypeDescription,
  IWebhookFunctions,
  IWebhookResponseData,
} from 'n8n-workflow';
import { NodeOperationError } from 'n8n-workflow';
import { callApi } from '../api';
import { answerSafely, isToken, refuse, signedBy } from '../signing';

// Our API keeps the clock and wakes the execution with no_answer when the request expires.
const WAIT_WITHOUT_LIMIT = new Date('3000-01-01T00:00:00.000Z');

/**
 * The exits, in order. The wake's decision and the ask's answer each pick one by name. When a
 * node's webhook() throws, n8n runs output 0, so output 0 is No answer and never Yes.
 */
const EXITS = {
  no_answer: 'No answer',
  yes: 'Yes',
  no: 'No',
  nothing_to_change: 'Nothing to change',
} as const;
// n8n saves an execution's custom data with its run data and gives it back to the wake.
const WAITING_REQUEST = 'wab_waiting_request';
type Exit = keyof typeof EXITS;
const EXIT_ORDER = Object.keys(EXITS) as Exit[];
type Decision = Exclude<Exit, 'nothing_to_change'>;
const isDecision = (value: string): value is Decision => value === 'yes' || value === 'no' || value === 'no_answer';

function leaveBy(exit: Exit, items: INodeExecutionData[]): INodeExecutionData[][] {
  return EXIT_ORDER.map((e) => (e === exit ? items : []));
}

export class AskForYes implements INodeType {
  description: INodeTypeDescription = {
    displayName: 'Ask an Approver',
    name: 'wabAskForYes',
    icon: 'file:ask.svg',
    group: ['transform'],
    version: 1,
    subtitle: 'Teams',
    description:
      'Our block. Asks one or two Approvers, one after the other, in Teams, before the steps after Yes. Nobody whose work the run is can approve it.',
    defaults: { name: 'Ask an Approver' },
    inputs: ['main'],
    outputs: ['main', 'main', 'main', 'main'],
    outputNames: EXIT_ORDER.map((e) => EXITS[e]),
    webhooks: [{ name: 'default', httpMethod: 'POST', responseMode: 'onReceived', path: '', restartWebhook: true }],
    properties: [
      {
        displayName: 'Approvers',
        name: 'approvers',
        type: 'options',
        noDataExpression: true,
        default: 1,
        description: 'How many Approvers approve, one after the other. Two must be two different people.',
        options: [
          { name: 'One Approver', value: 1 },
          { name: 'Two Approvers, One After the Other', value: 2 },
        ],
      },
      {
        // Only the deploy record's copy counts. Our API reads the number there, never from this block's call.
        displayName: 'Ask Only Above',
        name: 'askAbove',
        type: 'number',
        noDataExpression: true,
        typeOptions: { minValue: 0, maxValue: 100, numberPrecision: 0 },
        default: 0,
        description:
          'The number of records, from 1 to 100, a run can change with nobody asked. 0 asks on every run. A step our platform cannot count for asks on every run too.',
      },
    ],
  };

  async execute(this: IExecuteFunctions): Promise<INodeExecutionData[][]> {
    // Not getSignedResumeUrl(): n8n checks a wake to this node against the execution's resume token,
    // which only $execution.resumeUrl carries (checked on n8n 2.42.6).
    const resumeUrl = this.evaluateExpression('{{ $execution.resumeUrl }}', 0);
    if (typeof resumeUrl !== 'string') throw new NodeOperationError(this.getNode(), 'n8n gave this block no resume URL.');
    // The Approvers see these items in full, and Yes passes on the copy our API kept, so the blocks
    // right after its Yes exit get exactly what they saw.
    const items = this.getInputData().map((item) => item.json);
    const answer = await callApi(this, 'calls/ask', { resume_url: resumeUrl, items });
    if (answer.status === 'nothing_to_change') return leaveBy('nothing_to_change', this.getInputData());
    // The run holds no more records than the step's number, so nobody is asked and nothing waits. Yes
    // passes on the values our API counted and checked, so a value that turns into something else as
    // JSON, such as a date, goes on as it was sent.
    if (answer.status === 'not_asked') return leaveBy('yes', this.getInputData().map(asSent));
    if (answer.status !== 'waiting' || !isToken(answer.request_id)) {
      throw new NodeOperationError(this.getNode(), 'Our platform gave an answer to the ask that this block does not know.');
    }
    this.customData.set(WAITING_REQUEST, answer.request_id);
    await this.putExecutionToWait(WAIT_WITHOUT_LIMIT);
    return EXIT_ORDER.map(() => []);
  }

  // The decision only picks an exit. Make the approved changes checks our API's own records.
  webhook(this: IWebhookFunctions): Promise<IWebhookResponseData> {
    return Promise.resolve(answerSafely(this, answerWake));
  }
}

function answerWake(ctx: IWebhookFunctions): IWebhookResponseData {
  const key = process.env.WAB_NODE_KEY?.trim();
  const body = ctx.getBodyData() as unknown;
  if (!key || body === null || typeof body !== 'object' || Array.isArray(body)) {
    return refuse(ctx, 401, 'Not a signed answer.');
  }
  const { execution_id, request_id, decision, items, mac } = body as Record<string, unknown>;
  if (!isToken(execution_id) || !isToken(request_id) || !isToken(decision) || typeof items !== 'string') {
    return refuse(ctx, 401, 'Not a signed answer.');
  }
  // Only the request this execution waits on now, so a wake from an earlier ask cannot resume a later one.
  // The mac covers the items too, so nobody can swap what Yes passes on.
  if (
    execution_id !== ctx.getExecutionId() ||
    ctx.customData.get(WAITING_REQUEST) !== request_id ||
    !signedBy(key, [execution_id, request_id, decision, sha256(items)], mac)
  ) {
    return refuse(ctx, 401, 'Not a signed answer.');
  }
  if (!isDecision(decision)) return refuse(ctx, 400, 'Not a decision this block knows.');
  const told = [{ json: { request_id, decision } }];
  if (decision !== 'yes') return { workflowData: leaveBy(decision, told) };
  const seen = passedOn(items);
  if (seen === null) return refuse(ctx, 400, 'Not items this block can pass on.');
  return { workflowData: leaveBy('yes', seen.length ? seen : told) };
}

function asSent(item: INodeExecutionData): INodeExecutionData {
  return { ...item, json: JSON.parse(JSON.stringify(item.json)) as IDataObject };
}

function sha256(text: string): string {
  return createHash('sha256').update(text, 'utf8').digest('hex');
}

/** The items the Approvers saw, each linked to the input item it came from, or null when they are not a list of objects. */
function passedOn(text: string): INodeExecutionData[] | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return null;
  }
  if (!Array.isArray(parsed)) return null;
  const objects = parsed.filter((item): item is IDataObject => item !== null && typeof item === 'object' && !Array.isArray(item));
  if (objects.length !== parsed.length) return null;
  return objects.map((json, index) => ({ json, pairedItem: { item: index } }));
}
