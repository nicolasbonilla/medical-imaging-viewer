/**
 * RC-157 (REQ-SAFE-078, PRB-037 items 1 and 2): unsaved segmentation work is never dropped without the clinician's
 * explicit agreement.
 *
 * The mask being edited lives in the standard 2D view (ImageViewer2D → useSegmentationData → useSegmentationMask).
 * Selecting another image, switching to 3D or to several panels, opening or creating another segmentation, or leaving
 * the viewer unmounts that view or replaces its segmentation: strokes not saved were lost without a question. Every
 * such action asks first, through this one check.
 *
 * Unsaved work = brush strokes not saved (or kept after a refused save), label edits not saved, or a new segmentation
 * that exists only in this browser.
 */
import i18n from '@/i18n/config';
import { useSegmentationStore } from '@/store/useSegmentationStore';

type WorkState = Pick<ReturnType<typeof useSegmentationStore.getState>,
  'currentSegmentation' | 'hasUnsavedMaskChanges' | 'isDirty'>;

/** Pure form, for store selectors (components re-render when it changes). */
export function segmentationWorkUnsaved(s: WorkState): boolean {
  if (!s.currentSegmentation) return false;
  return s.hasUnsavedMaskChanges || s.isDirty || s.currentSegmentation.segmentation_id.startsWith('local-');
}

export function hasUnsavedSegmentationWork(): boolean {
  return segmentationWorkUnsaved(useSegmentationStore.getState());
}

/** True when the action may go on: nothing unsaved, or the clinician agreed to lose it. */
export function confirmDiscardUnsavedWork(): boolean {
  if (!hasUnsavedSegmentationWork()) return true;
  return window.confirm(i18n.t('segmentation.discardUnsavedConfirm',
    'The open segmentation has changes that are not saved. If you continue, they are lost. Continue without saving?'));
}
