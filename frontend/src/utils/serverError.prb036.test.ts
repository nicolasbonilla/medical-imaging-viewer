/**
 * PRB-036 — the screens show the server's reason for a refusal.
 * RC-150: the DICOM-SEG button gets "not available" with the reason (501), never a generic "failed (501)" or a file.
 * RC-152 / RC-154: the volumetry and comparison screens read `{error: {message}}` (they read only `detail`, which this
 * server does not send, and showed "Request failed with status code 422").
 */
import { describe, it, expect } from 'vitest';
import {
  messageFromErrorBody, messageFromRequestError, pairNotComparableReason, requestDicomSeg,
} from './serverError';

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

describe('RC-150 DICOM-SEG export outcome', () => {
  it('a 501 is "unavailable" with the server reason, not a failure and not a file', async () => {
    const reason = 'DICOM-SEG export is not available yet: the position, orientation and pixel spacing ...';
    const out = await requestDicomSeg(async () => json(501, { error: { code: 'HTTP_501', message: reason } }), '/x');
    expect(out).toEqual({ kind: 'unavailable', message: reason });
  });

  it('another error carries the server message', async () => {
    const out = await requestDicomSeg(async () => json(500, { error: { message: 'An unexpected error occurred' } }), '/x');
    expect(out).toEqual({ kind: 'failed', message: 'An unexpected error occurred' });
  });

  it('an error without a readable body still says which status', async () => {
    const out = await requestDicomSeg(async () => new Response('<html>', { status: 502 }), '/x');
    expect(out).toEqual({ kind: 'failed', message: 'Export failed (502)' });
  });

  it('a file is returned only on success', async () => {
    const out = await requestDicomSeg(async () => new Response(new Uint8Array([1, 2, 3]), { status: 200 }), '/x');
    expect(out.kind).toBe('ok');
  });
});

describe('RC-152 / RC-154 server reasons', () => {
  it('reads error.message first, then detail', () => {
    expect(messageFromErrorBody({ error: { message: 'Voxel spacing unavailable' }, detail: 'x' }))
      .toBe('Voxel spacing unavailable');
    expect(messageFromErrorBody({ detail: 'old style' })).toBe('old style');
    expect(messageFromErrorBody(null)).toBe('');
  });

  it('an axios-style 422 gives the server reason, not "status code 422"', () => {
    const err = { message: 'Request failed with status code 422',
      response: { data: { error: { message: 'The two masks are on different voxel grids' } } } };
    expect(messageFromRequestError(err)).toBe('The two masks are on different voxel grids');
    expect(messageFromRequestError(new Error('network down'))).toBe('network down');
  });
});

describe('RC-154 a pair that was not compared shows its reason, never figures', () => {
  it('different grids: the reason, no Dice', () => {
    const reason = 'The two masks are on different voxel grids ((10, 20, 20) and (12, 20, 20)): they were not compared.';
    expect(pairNotComparableReason({ comparable: false, not_comparable_reason: reason, dice: null, volume: null }))
      .toBe(reason);
  });
  it('null figures without a reason are still not shown (the screen uses its own sentence)', () => {
    expect(pairNotComparableReason({ dice: null, volume: { diff_percent: 0 } })).toBe('');
    expect(pairNotComparableReason({ dice: 0.8, volume: null })).toBe('');
  });
  it('a compared pair has figures', () => {
    expect(pairNotComparableReason({ comparable: true, dice: 0.0, volume: { diff_percent: 0 } })).toBeNull();
    expect(pairNotComparableReason(null)).toBeNull();
  });
});
