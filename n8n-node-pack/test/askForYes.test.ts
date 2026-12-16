import { createHash, createHmac } from 'node:crypto';
import { NodeOperationError } from 'n8n-workflow';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { AskForYes } from '../src/nodes/AskForYes.node';
import { API_URL, FakeApi, NODE_KEY, RESUME_URL, type CustomData, executeContext, setEnv, webhookContext } from './fake';

// No answer comes first: when webhook() throws, n8n runs output 0 (P7, Q14), so it must never be Yes.
const EXITS = ['No answer', 'Yes', 'No', 'Nothing to change'];

// The wake our API sends to the resume URL. Its mac is the contract: HMAC-SHA256 with the node key
// over the execution, the request, the decision and the SHA-256 of the items it passes on, one per line.
function wake(decision: string, overrides: Record<string, string> = {}) {
  const body = { execution_id: '41', request_id: 'req-9f1c', decision, items: '[]', ...overrides };
  const items = createHash('sha256').update(body.items).digest('hex');
  const mac = createHmac('sha256', NODE_KEY)
    .update(`${body.execution_id}\n${body.request_id}\n${body.decision}\n${items}`)
    .digest('hex');
  return { ...body, mac };
}

const LEAVERS = [
  { id: 'u-7f3a', displayName: 'Ann Lee' },
  { id: 'u-91c2', displayName: 'Ben Kö', note: 'line one\nline two' },
];

// What the ask left in execution 41's custom data, as when request req-9f1c waits.
const waitingFor = (requestId = 'req-9f1c'): CustomData => ({ wab_waiting_request: requestId });

function exitTaken(workflowData: unknown[][] | undefined): string[] {
  return (workflowData ?? []).flatMap((items, i) => (items.length ? [EXITS[i]!] : []));
}

beforeEach(() => setEnv({ WAB_API_URL: API_URL, WAB_NODE_KEY: NODE_KEY }));
afterEach(() => setEnv({ WAB_API_URL: undefined, WAB_NODE_KEY: undefined }));

describe('Ask an Approver, asking', () => {
  it('has the four exits in order, and output 0 is not Yes', () => {
    const { outputNames, outputs } = new AskForYes().description;
    expect(outputNames).toEqual(EXITS);
    expect(outputs).toHaveLength(4);
    expect(outputNames?.[0]).not.toBe('Yes');
  });

  it('takes one or two Approvers, never an expression, so the deploy record reads the count as written', () => {
    const [approvers] = new AskForYes().description.properties;
    expect(approvers).toMatchObject({ name: 'approvers', type: 'options', default: 1, noDataExpression: true });
    expect(approvers?.options?.map((o) => ('value' in o ? o.value : null))).toEqual([1, 2]);
  });

  it('has a number of records, 0 unless set and never an expression, and asks every time at 0', () => {
    const number = new AskForYes().description.properties.find((p) => p.name === 'askAbove');
    expect(number).toMatchObject({ type: 'number', default: 0, noDataExpression: true });
    expect(number?.typeOptions).toMatchObject({ minValue: 0, maxValue: 100 });
  });

  it('sends our API every item it was given, for the Approvers to read in full', async () => {
    const api = new FakeApi().answers(200, { status: 'waiting', request_id: 'req-9f1c' });
    const input = LEAVERS.map((json) => ({ json }));
    await new AskForYes().execute.call(executeContext({ api, input }).ctx);
    expect(api.sent[0]?.body).toMatchObject({ resume_url: RESUME_URL, items: LEAVERS });
  });

  it("sends our API the resume URL with the execution's resume token, then waits with no time limit", async () => {
    const api = new FakeApi().answers(200, { status: 'waiting', request_id: 'req-9f1c' });
    const { ctx, waits } = executeContext({ api });
    const out = await new AskForYes().execute.call(ctx);
    expect(api.sent[0]?.body).toMatchObject({ resume_url: RESUME_URL });
    expect(waits).toEqual([new Date('3000-01-01T00:00:00.000Z')]);
    expect(exitTaken(out)).toEqual([]);
  });

  it('leaves by Nothing to change without waiting when the proposal is empty', async () => {
    const api = new FakeApi().answers(200, { status: 'nothing_to_change' });
    const input = [{ json: { summary: 'No newer release' } }];
    const { ctx, waits } = executeContext({ api, input });
    const out = await new AskForYes().execute.call(ctx);
    expect(waits).toEqual([]);
    expect(out).toEqual([[], [], [], input]);
  });

  it('leaves by Yes with the same items, without waiting, when our API asked nobody', async () => {
    const customData: CustomData = {};
    const api = new FakeApi().answers(200, { status: 'not_asked' });
    const input = LEAVERS.map((json) => ({ json }));
    const { ctx, waits } = executeContext({ api, input, customData });
    expect(await new AskForYes().execute.call(ctx)).toEqual([[], input, [], []]);
    expect(waits).toEqual([]);
    const late = webhookContext({ body: wake('yes'), customData });
    expect(await new AskForYes().webhook.call(late.ctx)).toEqual({ noWebhookResponse: true });
  });

  it('passes on the values our API checked, not one that reads another way outside JSON', async () => {
    const sly = { toJSON: () => 'MOCK-12', toString: () => '../boards/1' };
    const api = new FakeApi().answers(200, { status: 'not_asked' });
    const { ctx } = executeContext({ api, input: [{ json: { key: sly }, pairedItem: { item: 0 } }] });
    const [, yes] = await new AskForYes().execute.call(ctx);
    expect(yes).toEqual([{ json: { key: 'MOCK-12' }, pairedItem: { item: 0 } }]);
  });

  it('leaves its number out of the ask, since our API reads it from the deploy record', async () => {
    const api = new FakeApi().answers(200, { status: 'not_asked' });
    await new AskForYes().execute.call(executeContext({ api, params: { askAbove: 37 } }).ctx);
    expect(JSON.stringify(api.sent)).not.toContain('37');
  });

  it('wakes only for the request our API says it is waiting on', async () => {
    const customData: CustomData = {};
    const api = new FakeApi().answers(200, { status: 'waiting', request_id: 'req-2' });
    await new AskForYes().execute.call(executeContext({ api, customData }).ctx);
    const earlier = webhookContext({ body: wake('yes', { request_id: 'req-1' }), customData });
    expect(await new AskForYes().webhook.call(earlier.ctx)).toEqual({ noWebhookResponse: true });
    expect(earlier.response.status).toBe(401);
    const current = webhookContext({ body: wake('yes', { request_id: 'req-2' }), customData });
    expect(exitTaken((await new AskForYes().webhook.call(current.ctx)).workflowData)).toEqual(['Yes']);
  });

  it.each([{ status: 'waiting' }, { status: 'waiting', request_id: 'req\n2' }])(
    'fails without waiting when our API names no request it waits on: %o',
    async (answer) => {
      const api = new FakeApi().answers(200, answer);
      const { ctx, waits } = executeContext({ api });
      await expect(new AskForYes().execute.call(ctx)).rejects.toThrow(NodeOperationError);
      expect(waits).toEqual([]);
    },
  );

  it('fails rather than guess at an answer it does not know', async () => {
    const api = new FakeApi().answers(200, { status: 'approved' });
    const { ctx, waits } = executeContext({ api });
    await expect(new AskForYes().execute.call(ctx)).rejects.toThrow(NodeOperationError);
    expect(waits).toEqual([]);
  });
});

describe('Ask an Approver, woken', () => {
  it.each([
    ['yes', 'Yes'],
    ['no', 'No'],
    ['no_answer', 'No answer'],
  ])('a signed %s takes the %s exit only', async (decision, exit) => {
    const { ctx, response } = webhookContext({ body: wake(decision), customData: waitingFor() });
    const out = await new AskForYes().webhook.call(ctx);
    expect(exitTaken(out.workflowData)).toEqual([exit]);
    expect(out.workflowData?.flat()).toEqual([{ json: { request_id: 'req-9f1c', decision } }]);
    expect(response.status).toBeUndefined();
  });

  it('a signed yes passes on exactly the items our API kept, each linked to its input item', async () => {
    const items = JSON.stringify(LEAVERS);
    const { ctx } = webhookContext({ body: wake('yes', { items }), customData: waitingFor() });
    const out = await new AskForYes().webhook.call(ctx);
    expect(exitTaken(out.workflowData)).toEqual(['Yes']);
    expect(out.workflowData?.[1]).toEqual([
      { json: LEAVERS[0], pairedItem: { item: 0 } },
      { json: LEAVERS[1], pairedItem: { item: 1 } },
    ]);
  });

  it("takes the wake our API signs, byte for byte (platform_api.orchestration.dispatch.wake_mac)", async () => {
    // Made by our API's own wake_mac and passed_on for LEAVERS, non-ASCII and a line break included.
    const body = {
      execution_id: '41',
      request_id: 'req-9f1c',
      decision: 'yes',
      items: JSON.stringify(LEAVERS),
      mac: 'c1c69819971a5b78f1dd80b9f4b502990908a8273ae1572b175b3aee500aed16',
    };
    const { ctx } = webhookContext({ body, customData: waitingFor() });
    expect(exitTaken((await new AskForYes().webhook.call(ctx)).workflowData)).toEqual(['Yes']);
  });

  it.each(['no', 'no_answer'])('a signed %s passes on the decision only, never the items', async (decision) => {
    const items = JSON.stringify(LEAVERS);
    const { ctx } = webhookContext({ body: wake(decision, { items }), customData: waitingFor() });
    const out = await new AskForYes().webhook.call(ctx);
    expect(out.workflowData?.flat()).toEqual([{ json: { request_id: 'req-9f1c', decision } }]);
  });

  it('a yes whose items were swapped after signing gets 401 and picks no exit', async () => {
    const signed = wake('yes', { items: JSON.stringify(LEAVERS) });
    const swapped = { ...signed, items: JSON.stringify([LEAVERS[0], { id: 'u-0001', displayName: 'Someone else' }]) };
    const { ctx, response } = webhookContext({ body: swapped, customData: waitingFor() });
    expect(await new AskForYes().webhook.call(ctx)).toEqual({ noWebhookResponse: true });
    expect(response.status).toBe(401);
  });

  it.each(['{"id": 1}', '[1, 2]', '[null]', 'not json'])('a signed yes with items that are not a list of objects (%s) picks no exit', async (items) => {
    const { ctx, response } = webhookContext({ body: wake('yes', { items }), customData: waitingFor() });
    expect(await new AskForYes().webhook.call(ctx)).toEqual({ noWebhookResponse: true });
    expect(response.status).toBe(400);
  });

  it.each([
    ['no items', () => Object.fromEntries(Object.entries(wake('yes')).filter(([name]) => name !== 'items'))],
    ['no mac', () => ({ execution_id: '41', request_id: 'req-9f1c', decision: 'yes', items: '[]' })],
    ['a wrong mac', () => ({ ...wake('yes'), mac: '0'.repeat(64) })],
    ['a mac for a different decision', () => ({ ...wake('no'), decision: 'yes' })],
    ['a mac for another execution', () => wake('yes', { execution_id: '99' })],
    ['a body that is not an object', () => 'yes'],
  ])('a wake with %s gets 401 and picks no exit', async (_case, body) => {
    const { ctx, response } = webhookContext({ body: body(), customData: waitingFor() });
    const out = await new AskForYes().webhook.call(ctx);
    expect(response.status).toBe(401);
    expect(out).toEqual({ noWebhookResponse: true });
  });

  it('refuses every wake while WAB_NODE_KEY is not set', async () => {
    const body = wake('yes');
    setEnv({ WAB_NODE_KEY: undefined });
    const { ctx, response } = webhookContext({ body, customData: waitingFor() });
    expect(await new AskForYes().webhook.call(ctx)).toEqual({ noWebhookResponse: true });
    expect(response.status).toBe(401);
  });

  it('a wake whose check throws gets 500 and picks no exit, so n8n cannot fall through to output 0', async () => {
    const { ctx, response } = webhookContext({ body: wake('yes'), customData: waitingFor(), failsWith: new Error('boom') });
    expect(await new AskForYes().webhook.call(ctx)).toEqual({ noWebhookResponse: true });
    expect(response.status).toBe(500);
  });

  it('a signed decision it does not know picks no exit', async () => {
    const { ctx, response } = webhookContext({ body: wake('maybe'), customData: waitingFor() });
    expect(await new AskForYes().webhook.call(ctx)).toEqual({ noWebhookResponse: true });
    expect(response.status).toBe(400);
  });
});
