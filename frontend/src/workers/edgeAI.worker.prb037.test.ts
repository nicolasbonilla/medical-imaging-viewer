/**
 * PRB-037 RC-162 (REQ-SAFE-082, HAZ-004; item 16) — the in-browser screening worker (CLASS C, off by default):
 *  - the model output is read as the model DECLARES it (output tensor named "logits" -> softmax; "probabilities" /
 *    "probs" -> used as given after a check); anything else gives no result. It applied softmax only when a value lay
 *    outside [0, 1]: two logits inside [0, 1] (e.g. 0.2 / 0.9) were taken as probabilities and gave a wrong score;
 *  - every answer carries the id of the request it answers.
 * onnxruntime-web is replaced by a stand-in session (no model file, no WebAssembly).
 */
import { describe, it, expect, vi, beforeAll } from 'vitest';

const fx = vi.hoisted(() => {
  const g = globalThis as unknown as { self: unknown; posted: unknown[] };
  g.posted = [];
  g.self = { postMessage: (m: unknown) => { g.posted.push(m); }, onmessage: null };
  return { session: { outputNames: ['logits'], out: [0.2, 0.9] as number[] } };
});

vi.mock('onnxruntime-web', () => ({
  InferenceSession: {
    create: vi.fn(async () => ({
      get outputNames() { return fx.session.outputNames; },
      run: async () => ({ [fx.session.outputNames[0]]: { data: Float32Array.from(fx.session.out) } }),
    })),
  },
  Tensor: class { constructor(public type: string, public data: unknown, public dims: number[]) {} },
}));

import { declaredOutputKind, interpretOutput } from './edgeAI.worker';

const g = globalThis as unknown as { self: { onmessage: (e: { data: unknown }) => Promise<void> }; posted: Array<Record<string, unknown>> };
async function send(data: Record<string, unknown>) {
  g.posted.length = 0;
  await g.self.onmessage({ data });
  return [...g.posted];
}

describe('RC-162: the screening output is read as the model declares it', () => {
  it('rc162 logits inside [0, 1] are still passed through softmax (they were taken as probabilities)', () => {
    const { normal, abnormal } = interpretOutput('logits', [0.2, 0.9]);
    expect(abnormal).toBeCloseTo(Math.exp(0.9) / (Math.exp(0.2) + Math.exp(0.9)), 6);
    expect(normal + abnormal).toBeCloseTo(1, 9);
    expect(abnormal).not.toBeCloseTo(0.9, 2);
  });

  it('rc162 declared probabilities are used as given, and refused when they are not two probabilities', () => {
    expect(interpretOutput('probabilities', [0.3, 0.7])).toEqual({ normal: 0.3, abnormal: 0.7 });
    expect(() => interpretOutput('probabilities', [2.1, -1.1])).toThrow(/not two probabilities/);
    expect(() => interpretOutput('probabilities', [0.2, 0.2])).toThrow();
  });

  it('rc162 an output that does not say what it is, or of the wrong size, gives no result', () => {
    expect(declaredOutputKind('output')).toBeNull();
    expect(declaredOutputKind('Logits')).toBe('logits');
    expect(declaredOutputKind('probs')).toBe('probabilities');
    expect(() => interpretOutput(null, [0.1, 0.9])).toThrow(/does not declare/);
    expect(() => interpretOutput('logits', [0.1, 0.9, 0.3])).toThrow(/2 finite values/);
    expect(() => interpretOutput('logits', [NaN, 0.9])).toThrow();
  });
});

describe('RC-162: every answer of the worker names its request', () => {
  beforeAll(async () => {
    const answers = await send({ type: 'load', requestId: 7, modelUrl: 'm.onnx', useGPU: false });
    expect(answers.map((a) => [a.type, a.requestId])).toEqual([['progress', 7], ['loaded', 7]]);
  });

  it('rc162 a result carries the classify request id and the softmax of the declared logits', async () => {
    fx.session.outputNames = ['logits'];
    fx.session.out = [0.2, 0.9];
    const [answer] = await send({ type: 'classify', requestId: 11, imageData: new Float32Array(16), width: 4, height: 4 });
    expect(answer.type).toBe('result');
    expect(answer.requestId).toBe(11);
    expect((answer.payload as { abnormal: number }).abnormal).toBeCloseTo(Math.exp(0.9) / (Math.exp(0.2) + Math.exp(0.9)), 5);
  });

  it('rc162 a model whose output does not declare its kind answers an error for that request, no score', async () => {
    fx.session.outputNames = ['output'];
    fx.session.out = [0.2, 0.9];
    const [answer] = await send({ type: 'classify', requestId: 12, imageData: new Float32Array(16), width: 4, height: 4 });
    expect(answer).toMatchObject({ type: 'error', requestId: 12 });
  });
});
