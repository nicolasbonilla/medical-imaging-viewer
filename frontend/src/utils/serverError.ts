/**
 * Reading the reason the server gave for a refused request (PRB-036).
 *
 * The server answers errors as `{ error: { code, message } }` (exception handlers) and, for some older routes,
 * `{ detail }`. Screens that showed only "failed (status)" hid the reason — a refused DICOM-SEG export (RC-150), a
 * volumetry refused for lack of voxel spacing (RC-152) or a comparison of masks on different grids (RC-154).
 */

/** The server's own message from a parsed error body, or '' when there is none. */
export function messageFromErrorBody(body: unknown): string {
  if (!body || typeof body !== 'object') return '';
  const b = body as { error?: { message?: unknown }; detail?: unknown };
  const fromError = b.error && typeof b.error.message === 'string' ? b.error.message : '';
  if (fromError) return fromError;
  return typeof b.detail === 'string' ? b.detail : '';
}

/** The server's message from a failed fetch Response (never throws). */
export async function messageFromFailedResponse(res: Response): Promise<string> {
  try {
    return messageFromErrorBody(await res.json());
  } catch {
    return '';
  }
}

/** The server's message from an axios-style error (`err.response.data`), else the error's own message. */
export function messageFromRequestError(err: unknown): string {
  const e = err as { response?: { data?: unknown }; message?: unknown } | null;
  const fromServer = messageFromErrorBody(e?.response?.data);
  if (fromServer) return fromServer;
  if (e && typeof e.message === 'string') return e.message;
  return String(err);
}

export type DicomSegOutcome =
  | { kind: 'ok'; blob: Blob }
  | { kind: 'unavailable'; message: string }
  | { kind: 'failed'; message: string };

/**
 * RC-150 (REQ-SAFE-073, PRB-036 F1): ask the server for the DICOM-SEG file. A 501 is the server saying the export is
 * not available (the geometry of the source series is not stored) — returned as `unavailable` with the server's
 * reason, never as a generic failure and never as a file.
 */
export async function requestDicomSeg(
  fetcher: (url: string) => Promise<Response>,
  url: string,
): Promise<DicomSegOutcome> {
  const res = await fetcher(url);
  if (res.ok) return { kind: 'ok', blob: await res.blob() };
  const message = await messageFromFailedResponse(res);
  if (res.status === 501) return { kind: 'unavailable', message };
  return { kind: 'failed', message: message || `Export failed (${res.status})` };
}

/**
 * RC-154 (REQ-SAFE-075, PRB-036 F5): why a compared pair has NO figures, or null when it has them. A pair on different
 * voxel grids comes back with `comparable: false`, its reason and null figures; the screen shows the reason and never
 * a Dice or a volume difference for it. A pair missing its Dice or volume is treated the same way (never "0.000").
 */
export function pairNotComparableReason(
  pair: { comparable?: boolean; not_comparable_reason?: string; dice?: number | null; volume?: unknown } | null,
): string | null {
  if (!pair) return null;
  if (pair.comparable === false || pair.dice == null || pair.volume == null) {
    return pair.not_comparable_reason || '';
  }
  return null;
}
