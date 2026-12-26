// @vitest-environment node
/** PRB-043 RC-171 (REQ-SAFE-088): the request that stores a CVS / PRL reading says which lesions the table numbers. */
import { describe, it, expect, vi, beforeEach } from 'vitest';

const post = vi.fn();
vi.mock('@/services/apiClient', () => ({ apiClient: { post: (...a: unknown[]) => post(...a) } }));

import { segmentationAPI } from './segmentation';

beforeEach(() => {
  post.mockReset();
  post.mockResolvedValue({ data: { lesion_annotations: [] } });
});

describe('RC-171: the request of a reading', () => {
  it('rc171 carries the lesions of the table and only the fields given', async () => {
    await segmentationAPI.annotateLesions('seg-1', [{ lesion_id: 2, prl_status: 'negative' }], 'aa');
    expect(post.mock.calls[0][0]).toMatch(/\/segmentation\/seg-1\/lesion-annotations$/);
    expect(post.mock.calls[0][1]).toEqual({
      annotations: [{ lesion_id: 2, prl_status: 'negative' }], lesion_footprint_sha256: 'aa' });
  });

  it('rc171 a table that does not say which lesions it numbers sends none, and the server refuses it', async () => {
    await segmentationAPI.annotateLesions('seg-1', [{ lesion_id: 1, cvs_status: 'positive' }], undefined);
    expect(post.mock.calls[0][1]).toHaveProperty('lesion_footprint_sha256', null);
  });
});
