/**
 * RC-170 (PRB-042): why nothing is drawn now. While the server classifies the regions of the open mask, the mask it makes
 * replaces the one on screen; what was drawn meanwhile was replaced with the rest, without a word.
 */
import { useTranslation } from 'react-i18next';
import { useSegmentationStore } from '@/store/useSegmentationStore';

export function DrawingPausedNotice() {
  const { t } = useTranslation();
  const paused = useSegmentationStore((s) => s.drawingPausedOn.includes(s.currentSegmentation?.segmentation_id ?? ''));
  if (!paused) return null;
  return (
    <div
      className="flex items-center gap-1 bg-amber-400 text-black px-2 py-1 rounded text-xs font-medium"
      role="status"
      data-testid="drawing-paused"
    >
      {t('classify.drawingPaused', 'The regions are being classified: drawing is paused until the classified mask is loaded.')}
    </div>
  );
}
