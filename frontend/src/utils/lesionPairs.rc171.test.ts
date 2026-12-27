/** PRB-043 RC-171 (REQ-SAFE-088 (b)) — one number per lesion: which row of the Lesion Table each classified lesion is. */
import { describe, expect, it } from 'vitest';
import type { ClassifiedLesion, LesionInfo } from '@/types';
import { rowsOfLesionTable } from './lesionPairs';

const at = (voxel_count: number, z: number, y = 5, x = 5) => ({ voxel_count, centroid: { z, y, x } });
const classified = (...lesions: ReturnType<typeof at>[]) => lesions.map((l, i) => ({ ...l, lesion_id: i + 1 }) as ClassifiedLesion);
const table = (...lesions: ReturnType<typeof at>[]) => lesions.map((l, i) => ({ ...l, id: i + 1 }) as LesionInfo);
const numbers = (c: ClassifiedLesion[] | undefined, t: LesionInfo[] | undefined) =>
  Array.from(rowsOfLesionTable(c, t), ([lesion, row]) => [lesion, row.id]);

describe('RC-171: one number per lesion', () => {
  it('rc171 the order of appearance is translated to the number of the Lesion Table', () => {
    expect(numbers(classified(at(12, 3), at(90, 8.4), at(30, 20)), table(at(90, 8.4), at(30, 20), at(12, 3))))
      .toEqual([[1, 3], [2, 1], [3, 2]]);
  });

  it('rc171 a lesion that is not in the Lesion Table, or could be two, has no number', () => {
    expect(numbers(classified(at(12, 3), at(30, 20)), table(at(12, 3), at(31, 20)))).toEqual([[1, 1]]);
    expect(numbers(classified(at(12, 3), at(12, 3)), table(at(12, 3)))).toEqual([]);
    expect(numbers(classified(at(12, 3)), table(at(12, 3), at(12, 3)))).toEqual([]);
    expect(numbers(classified(at(12, 3)), undefined)).toEqual([]);
    expect(numbers(undefined, table(at(12, 3)))).toEqual([]);
    const without = [{ lesion_id: 1, voxel_count: 12 }] as unknown as ClassifiedLesion[];      // stored by an old version
    expect(numbers(without, table(at(12, 3)))).toEqual([]);
  });
});
