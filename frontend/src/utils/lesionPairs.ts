/**
 * RC-171 (PRB-043): which row of the Lesion Table each lesion of the region classification is.
 *
 * The server numbers the classification in the order the lesions appear and the Lesion Table by volume, so lesion 3 of one
 * was not lesion 3 of the other on the same panel. Both measure every lesion the same way: the same voxels count and the
 * same centre are the same lesion. A lesion without a pair, or with more than one, gets no number rather than a wrong one.
 */
import type { ClassifiedLesion, LesionInfo } from '@/types';

const measure = (l: Pick<LesionInfo, 'voxel_count'> & Partial<Pick<LesionInfo, 'centroid'>>): string | null =>
  (l.centroid ? [l.voxel_count, l.centroid.z, l.centroid.y, l.centroid.x].join('|') : null);

/** The row of the Lesion Table of each classified lesion, by the number the classification gives it. */
export function rowsOfLesionTable(
  classified: ClassifiedLesion[] | undefined,
  table: LesionInfo[] | undefined,
): Map<number, LesionInfo> {
  const rows = new Map<string, LesionInfo[]>();
  const times = new Map<string, number>();
  for (const row of table ?? []) {
    const key = measure(row);
    if (key) rows.set(key, [...(rows.get(key) ?? []), row]);
  }
  for (const lesion of classified ?? []) {
    const key = measure(lesion);
    if (key) times.set(key, (times.get(key) ?? 0) + 1);
  }
  const found = new Map<number, LesionInfo>();
  for (const lesion of classified ?? []) {
    const key = measure(lesion);
    const same = key && times.get(key) === 1 ? rows.get(key) : undefined;
    if (same?.length === 1) found.set(lesion.lesion_id, same[0]);
  }
  return found;
}
