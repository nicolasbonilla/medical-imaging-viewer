/**
 * RC-167 (REQ-SAFE-086, PRB-038): the time limits of requests to the app's server. Kept apart from apiClient so a
 * test that replaces apiClient still gets them.
 *  - DEFAULT_TIMEOUT_MS: ordinary requests (set on the apiClient instance);
 *  - LONG_OPERATION_TIMEOUT_MS: analyses the server computes while the request is open (report, comparisons,
 *    longitudinal, region classification, lesion analysis, volumetry, PACS queries): the server's own limit
 *    (Cloud Run --timeout=300 in cloudbuild.yaml), so the client never gives up on an answer the server would send;
 *  - TRANSFER_TIMEOUT (0 = none): large binary uploads and downloads (masks, volumes, maps), whose time grows with
 *    the size and the connection, not with a fault.
 */
export const DEFAULT_TIMEOUT_MS = 60_000;
export const LONG_OPERATION_TIMEOUT_MS = 300_000;
export const TRANSFER_TIMEOUT = 0;
export const LONG = { timeout: LONG_OPERATION_TIMEOUT_MS } as const;
export const TRANSFER = { timeout: TRANSFER_TIMEOUT } as const;
