/**
 * RC-162 (REQ-SAFE-082, PRB-037 item 13): the ONE rule for the voxels a brush covers — used by the paint
 * (useSegmentationMask.paintStroke) and by the cursor the 2D canvas draws (SegmentationCanvasLocal), so the outline
 * the clinician sees is the area that is painted.
 *
 * Before: the paint was always a disc (dx² + dy² <= r²) while the cursor showed a square of `size` voxels for the
 * default shape 'square' (and an ellipse of radius size / 2 for 'circle', half a voxel off the disc).
 */
export type BrushShape = 'circle' | 'square';

/** Half width in voxels around the centre voxel: a brush covers at most 2r + 1 voxels per axis. */
export function brushRadius(size: number): number {
  return Math.max(0, Math.floor(size / 2));
}

/** Whether a brush of `size` and `shape` centred on a voxel covers the voxel at offset (dx, dy) from it. */
export function brushCovers(dx: number, dy: number, size: number, shape: BrushShape): boolean {
  const r = brushRadius(size);
  if (Math.abs(dx) > r || Math.abs(dy) > r) return false;
  return shape === 'square' ? true : dx * dx + dy * dy <= r * r;
}

/**
 * The cursor outline, in voxel units, for a brush centred on voxel (x, y): a square that encloses exactly the covered
 * voxels (left/top edge of voxel x - r to the right/bottom edge of voxel x + r), or the circle through the outer
 * edges of the disc's extreme voxels (centre of voxel (x, y), radius r + 0.5).
 */
export function brushCursorOutline(x: number, y: number, size: number, shape: BrushShape):
  | { kind: 'square'; left: number; top: number; width: number; height: number }
  | { kind: 'circle'; cx: number; cy: number; radius: number } {
  const r = brushRadius(size);
  if (shape === 'square') return { kind: 'square', left: x - r, top: y - r, width: 2 * r + 1, height: 2 * r + 1 };
  return { kind: 'circle', cx: x + 0.5, cy: y + 0.5, radius: r + 0.5 };
}
