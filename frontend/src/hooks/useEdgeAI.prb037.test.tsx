/**
 * PRB-037 RC-162 (REQ-SAFE-082, HAZ-004; item 16) — the screening hook uses only the answer to its latest request: a
 * score computed for an earlier slice that arrives after a newer request is discarded (it was shown for the slice on
 * screen). The worker is replaced by a stand-in that records requests and answers on demand.
 */
import { describe, it, expect, vi, beforeAll, afterAll } from 'vitest';
import { renderHook, act } from '@testing-library/react';

type Msg = { type: string; requestId: number };
const workers: FakeWorker[] = [];
class FakeWorker {
  sent: Msg[] = [];
  onmessage: ((e: { data: unknown }) => void) | null = null;
  constructor() { workers.push(this); }
  postMessage(m: Msg) { this.sent.push(m); }
  terminate() {}
  answer(data: Record<string, unknown>) { act(() => { this.onmessage?.({ data }); }); }
}

beforeAll(() => {
  vi.stubGlobal('Worker', FakeWorker);
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, headers: { get: () => 'application/octet-stream' } })));
});
afterAll(() => vi.unstubAllGlobals());

import { useEdgeAI } from './useEdgeAI';

const score = (abnormal: number) => ({ normal: 1 - abnormal, abnormal, inferenceTimeMs: 3 });

describe('RC-162: only the answer to the latest screening request is used', () => {
  it('rc162 the score of an earlier slice arriving after a newer request is discarded', () => {
    const { result } = renderHook(() => useEdgeAI());
    act(() => { result.current.loadModel(); });
    const worker = workers[workers.length - 1];
    const load = worker.sent.find((m) => m.type === 'load')!;
    worker.answer({ type: 'loaded', requestId: load.requestId });
    expect(result.current.isModelLoaded).toBe(true);

    act(() => { result.current.classify(new Float32Array(4), 2, 2); });   // slice A
    act(() => { result.current.classify(new Float32Array(4), 2, 2); });   // slice B (now on screen)
    const [a, b] = worker.sent.filter((m) => m.type === 'classify');
    expect(a.requestId).not.toBe(b.requestId);

    worker.answer({ type: 'result', requestId: a.requestId, payload: score(0.9) });
    expect(result.current.result).toBeNull();                            // A's score is not shown for B
    expect(result.current.isClassifying).toBe(true);

    worker.answer({ type: 'result', requestId: b.requestId, payload: score(0.2) });
    expect(result.current.result?.abnormal).toBeCloseTo(0.2, 9);
  });

  it('rc162 an answer without a request id is discarded', () => {
    const { result } = renderHook(() => useEdgeAI());
    act(() => { result.current.loadModel(); });
    const worker = workers[workers.length - 1];
    worker.answer({ type: 'loaded', requestId: worker.sent[0].requestId });
    act(() => { result.current.classify(new Float32Array(4), 2, 2); });
    worker.answer({ type: 'result', payload: score(0.9) });
    expect(result.current.result).toBeNull();
  });
});
