/**
 * PRB-038 RC-167 (REQ-SAFE-086): requests to the server are bounded and fail with a clear message.
 *  - the shared client waits at most 60 s by default (it had no limit: a request never answered left the screen
 *    waiting for ever), and a timed-out request says so in the user's language;
 *  - analyses the server computes while the request is open get the server's own limit (300 s);
 *  - large uploads and downloads (masks, volumes) have no time limit;
 *  - no call to a route the server does not have (studyAPI.search -> GET /studies/search).
 * The real API modules, with the client's transport replaced.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { AxiosError, type InternalAxiosRequestConfig } from 'axios';

import i18n from '@/i18n/config';
import { apiClient } from './apiClient';
import { DEFAULT_TIMEOUT_MS, LONG_OPERATION_TIMEOUT_MS, TRANSFER_TIMEOUT } from './requestTimeouts';
import { aiReportAPI } from '@/api/aiReport';
import { segmentationAPI } from '@/api/segmentation';
import { clinicalToolsAPI } from '@/api/clinicalTools';
import { dicomwebAPI } from '@/api/dicomweb';
import { imagingAPI } from '@/api/imaging';
import { studyAPI } from '@/api/study';
import * as studyHooks from '@/hooks/useStudies';

const configOf = (spy: ReturnType<typeof vi.spyOn>) => {
  const call = spy.mock.calls[0] as unknown[];
  return call[call.length - 1] as { timeout?: number } | undefined;
};

beforeEach(async () => { await i18n.changeLanguage('en'); });
afterEach(() => { vi.restoreAllMocks(); });

describe('request time limits (RC-167)', () => {
  it('rc167 the shared client waits at most 60 s by default', () => {
    expect(DEFAULT_TIMEOUT_MS).toBe(60_000);
    expect(apiClient.defaults.timeout).toBe(60_000);
    expect(LONG_OPERATION_TIMEOUT_MS).toBe(300_000);   // = Cloud Run --timeout=300 (cloudbuild.yaml)
    expect(TRANSFER_TIMEOUT).toBe(0);
  });

  it('rc167 a request that runs out of time says so plainly, in the user\'s language', async () => {
    const adapter = async (config: InternalAxiosRequestConfig) => {
      throw new AxiosError(`timeout of ${config.timeout}ms exceeded`, 'ECONNABORTED', config);
    };
    await expect(apiClient.get('/api/v1/anything', { adapter })).rejects.toThrow(
      /The server did not answer within 60 s/);
    await i18n.changeLanguage('es');
    await expect(apiClient.get('/api/v1/anything', { adapter })).rejects.toThrow(
      /El servidor no respondió en 60 s/);
  });

  it('rc167 a refusal of the server is not rewritten as a timeout', async () => {
    const adapter = async (config: InternalAxiosRequestConfig) => {
      throw new AxiosError('Request failed with status code 409', 'ERR_BAD_REQUEST', config, null,
        { status: 409, data: { detail: 'x' }, statusText: '', headers: {}, config } as never);
    };
    await expect(apiClient.get('/api/v1/anything', { adapter })).rejects.toThrow(/status code 409/);
  });

  it('rc167 analyses computed while the request is open get the server\'s own limit', async () => {
    const post = vi.spyOn(apiClient, 'post').mockResolvedValue({ data: {} });
    const get = vi.spyOn(apiClient, 'get').mockResolvedValue({ data: {} });
    const cases: Array<[string, () => Promise<unknown>, ReturnType<typeof vi.spyOn>]> = [
      ['report', () => aiReportAPI.generateReport({ template_type: 'ms_followup', language: 'en', findings: {} } as never), post],
      ['compare masks', () => segmentationAPI.compareMasks([]), post],
      ['longitudinal', () => segmentationAPI.compareLongitudinal({ type: 'segmentation', id: 'a' }, { type: 'segmentation', id: 'b' }), post],
      ['regions', () => segmentationAPI.classifyRegions('s'), post],
      ['lesion analysis', () => segmentationAPI.analyzeLesions('s'), get],
      ['FLAMeS run', () => clinicalToolsAPI.runFLAMeS('f'), post],
      ['PACS search', () => dicomwebAPI.searchStudies({ connection_id: 'c' } as never), post],
    ];
    for (const [name, call, spy] of cases) {
      spy.mockClear();
      await call();
      expect(configOf(spy)?.timeout, name).toBe(LONG_OPERATION_TIMEOUT_MS);
    }
  });

  it('rc167 large uploads and downloads have no time limit', async () => {
    const put = vi.spyOn(apiClient, 'put').mockResolvedValue({ data: {} });
    const get = vi.spyOn(apiClient, 'get').mockResolvedValue({ data: { } });
    await segmentationAPI.storeAiDraftOriginal('s', new Uint8Array(8), { depth: 2, height: 2, width: 2 });
    expect(configOf(put)?.timeout).toBe(TRANSFER_TIMEOUT);
    await imagingAPI.get3DVolume('f');
    expect(configOf(get)?.timeout).toBe(TRANSFER_TIMEOUT);
    get.mockClear();
    get.mockResolvedValue({ data: new ArrayBuffer(12 + 8) });
    await segmentationAPI.loadZoneMapMask('s').catch(() => undefined);
    expect(configOf(get)?.timeout).toBe(TRANSFER_TIMEOUT);
    // the mask of the open segmentation (useSegmentationMask): load and save
    const hook = readFileSync(join(__dirname, '..', 'hooks', 'useSegmentationMask.ts'), 'utf8');
    expect(hook).toMatch(/apiClient\.get\(`\$\{API_BASE\}\/\$\{segmentationId\}\/mask\/binary`, \{\s*responseType: 'arraybuffer',\s*timeout: TRANSFER_TIMEOUT,/);
    expect(hook).toMatch(/apiClient\.put\(`\$\{API_BASE\}\/\$\{segId\}\/mask\/binary`, buffer, \{ headers, timeout: TRANSFER_TIMEOUT \}\)/);
  });

  it('rc167 no call to the study search route the server does not have', () => {
    expect((studyAPI as Record<string, unknown>).search).toBeUndefined();
    expect((studyHooks as Record<string, unknown>).useStudySearch).toBeUndefined();
  });
});
