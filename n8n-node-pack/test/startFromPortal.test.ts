import { createHmac, randomUUID } from 'node:crypto';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { START_PATH, StartFromPortal } from '../src/nodes/StartFromPortal.node';
import { START_SECRET, setEnv, webhookContext } from './fake';

const now = () => Math.floor(Date.now() / 1000);

const WORKFLOW = 'wf-7';
const WEBHOOK = '5b0c9a51-2f3e-4c1d-9a7b-6e8f0d1c2b3a';

// The start our API sends to one workflow's trigger. The signature is the contract in the pack's
// README: HMAC-SHA256 with WAB_START_SECRET over the workflow id, the trigger's webhook id, the
// nonce, the kind and the expiry as the decimal string of Unix seconds, joined by \n.
function signedStart(
  overrides: { nonce?: string; kind?: string; expires?: number; secret?: string; workflowId?: string; webhookId?: string } = {},
) {
  const body = { nonce: overrides.nonce ?? randomUUID(), kind: overrides.kind ?? 'run_now', expires: overrides.expires ?? now() + 300 };
  const signature = createHmac('sha256', overrides.secret ?? START_SECRET)
    .update(
      [overrides.workflowId ?? WORKFLOW, overrides.webhookId ?? WEBHOOK, body.nonce, body.kind, body.expires].join('\n'),
    )
    .digest('hex');
  return { body, headers: { 'x-wab-signature': signature } };
}

async function deliver(
  start: { body: unknown; headers: Record<string, string> },
  trigger: { workflowId?: string | null; webhookId?: string | null } = {},
) {
  const webhookId = trigger.webhookId === null ? undefined : (trigger.webhookId ?? WEBHOOK);
  const workflowId = trigger.workflowId === null ? undefined : (trigger.workflowId ?? WORKFLOW);
  const { ctx, response } = webhookContext({ ...start, workflowId, webhookId });
  const out = await new StartFromPortal().webhook.call(ctx);
  return { out, status: response.status };
}

beforeEach(() => setEnv({ WAB_START_SECRET: START_SECRET }));
afterEach(() => setEnv({ WAB_START_SECRET: undefined }));

describe('Start from the Portal', () => {
  it('is a trigger with one fixed path and no fields', () => {
    const { description } = new StartFromPortal();
    expect(description.group).toEqual(['trigger']);
    expect(description.webhooks).toEqual([
      { name: 'default', httpMethod: 'POST', responseMode: 'onReceived', path: START_PATH, isFullPath: false },
    ]);
    expect(description.properties).toEqual([]);
  });

  it("tells a person in n8n's editor that only the Portal starts it, so Execute workflow waits for nothing", () => {
    const { description } = new StartFromPortal();
    expect(description.eventTriggerDescription).toBe(
      'Only the Portal starts this workflow, so this waits for nothing. Stop it and save. In a sandbox copy, press Done in the Portal to try it.',
    );
    expect(description.triggerPanel).toEqual({
      header: 'Starts only from the Portal',
      executionsHelp:
        'Execute workflow here waits for a start that never comes. In a sandbox copy, save and press Done in the Portal to try it on practice systems. A live workflow starts with Run now or Test run in the Portal.',
    });
  });

  it.each(['run_now', 'test', 'retry'])('starts one execution for a signed %s start, passing on no signature', async (kind) => {
    const start = signedStart({ kind });
    const { out, status } = await deliver(start);
    expect(status).toBeUndefined();
    expect(out.workflowData).toEqual([[{ json: { nonce: start.body.nonce, kind, workflow_id: WORKFLOW } }]]);
  });

  it("refuses a start signed for another workflow, at this workflow's trigger", async () => {
    const forA = signedStart({ workflowId: 'wf-A' });
    expect((await deliver(forA, { workflowId: 'wf-B' })).status).toBe(401);
    expect((await deliver(forA, { workflowId: 'wf-A' })).status).toBeUndefined();
  });

  it("refuses a start signed for another trigger's webhook id", async () => {
    const start = signedStart({ webhookId: 'another-trigger' });
    const { out, status } = await deliver(start);
    expect(status).toBe(401);
    expect(out).toEqual({ noWebhookResponse: true });
  });

  it.each([
    ['webhook id', { webhookId: null }],
    ['workflow id', { workflowId: null }],
  ])('refuses every start while the trigger has no %s', async (_name, trigger) => {
    const { out, status } = await deliver(signedStart(), trigger);
    expect(status).toBe(503);
    expect(out).toEqual({ noWebhookResponse: true });
  });

  it.each([
    ['up to a minute past its expiry', -59],
    ['up to six minutes ahead', 359],
  ])('allows a minute of clock difference: a start %s is accepted', async (_name, offset) => {
    expect((await deliver(signedStart({ expires: now() + offset }))).status).toBeUndefined();
  });

  it.each([
    ['no signature', () => ({ ...signedStart(), headers: {} })],
    ['a signature made with another secret', () => signedStart({ secret: 'not-our-secret' })],
    ['a body changed after signing', () => {
      const start = signedStart({ kind: 'test' });
      return { ...start, body: { ...start.body, kind: 'run_now' } };
    }],
    ['an expiry more than a minute in the past', () => signedStart({ expires: now() - 61 })],
    ['an expiry more than six minutes away', () => signedStart({ expires: now() + 361 })],
    ['a kind we never send', () => signedStart({ kind: 'schedule' })],
    ['a nonce with a line break', () => signedStart({ nonce: 'a\nrun_now' })],
    ['a body that is not an object', () => ({ ...signedStart(), body: 'start' })],
  ])('answers 401 and starts nothing for %s', async (_case, start) => {
    const { out, status } = await deliver(start());
    expect(status).toBe(401);
    expect(out).toEqual({ noWebhookResponse: true });
  });

  it('answers 401 to a nonce it has already started with', async () => {
    const start = signedStart();
    expect((await deliver(start)).status).toBeUndefined();
    const again = await deliver(start);
    expect(again.status).toBe(401);
    expect(again.out).toEqual({ noWebhookResponse: true });
  });

  it('still refuses a used nonce in the minute after its expiry, and keeps starting others', async () => {
    vi.useFakeTimers();
    try {
      const start = signedStart();
      expect((await deliver(start)).status).toBeUndefined();
      vi.setSystemTime(Date.now() + 330_000);
      expect((await deliver(start)).status).toBe(401);
      vi.setSystemTime(Date.now() + 60_000);
      expect((await deliver(signedStart())).status).toBeUndefined();
      expect((await deliver(start)).status).toBe(401);
    } finally {
      vi.useRealTimers();
    }
  });

  it('answers 500 and starts nothing when its check throws', async () => {
    const start = signedStart();
    const { ctx, response } = webhookContext({ ...start, workflowId: WORKFLOW, webhookId: WEBHOOK, failsWith: new Error('boom') });
    expect(await new StartFromPortal().webhook.call(ctx)).toEqual({ noWebhookResponse: true });
    expect(response.status).toBe(500);
  });

  it('refuses every start while WAB_START_SECRET is not set', async () => {
    const start = signedStart();
    setEnv({ WAB_START_SECRET: undefined });
    const { out, status } = await deliver(start);
    expect(status).toBe(503);
    expect(out).toEqual({ noWebhookResponse: true });
  });
});
