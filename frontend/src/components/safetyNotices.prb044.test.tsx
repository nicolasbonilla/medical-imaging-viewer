/**
 * PRB-044 RC-166 (REQ-SAFE-085 (b)) - the safety notices of the viewer, and the names of the regions in the lesion card, are
 * in the language of the screen.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    getDISAssessment: vi.fn(async () => ({ segmentation_id: 'seg-1', evaluation_status: 'not_evaluated',
      not_evaluated_reason: 'segmentation_not_confirmed', message: 'Not evaluated', dis_criteria_version: 'McDonald 2024' })),
    getSegmentation: vi.fn(async () => ({ segmentation_id: 'seg-1', metadata: {} })),
  },
}));
vi.mock('sonner', () => ({ toast: { loading: vi.fn(), success: vi.fn(), error: vi.fn() } }));

import i18n from '@/i18n/config';
import { LesionDashboard } from './LesionDashboard';
import { SegmentationConflictDialog } from './SegmentationConflictDialog';
import { ViewportSafetyOverlay } from './ViewportSafetyOverlay';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { MAGNIMS_LESION_LABELS } from '@/types/segmentation';
import { regionText } from '@/utils/regionText';

beforeEach(async () => { await i18n.changeLanguage('en'); });
afterEach(async () => { await i18n.changeLanguage('en'); });

const lesion = (n: number, region: string) => ({ lesion_id: n, region_id: n, region, confidence: null, volume_mm3: 36,
  volume_ml: 0.036, voxel_count: 12, centroid: { z: n, y: n, x: n }, distances_mm: { to_ventricle: 1, to_cortex: 9, to_infratentorial: 30 } });

describe('PRB-044: notices in the language of the screen', () => {
  it.each([
    ['en', 'PATIENT NOT IDENTIFIED', 'ORIENTATION UNKNOWN', 'Laterality not labelled'],
    ['es', 'PACIENTE SIN IDENTIFICAR', 'ORIENTACIÓN DESCONOCIDA', 'Lateralidad sin etiquetar'],
    ['de', 'PATIENT NICHT IDENTIFIZIERT', 'ORIENTIERUNG UNBEKANNT', 'Seite nicht gekennzeichnet'],
  ])('rc166 prb044 the viewer says it in %s', async (lng, patient, orientation, side) => {
    await i18n.changeLanguage(lng);
    render(<ViewportSafetyOverlay />);
    expect(screen.getByTestId('viewport-identity-missing')).toHaveTextContent(patient);
    expect(screen.getByTestId('viewport-orientation-unknown')).toHaveTextContent(orientation);
    expect(screen.getByTestId('viewport-safety-overlay')).toHaveTextContent(side);
  });

  it.each([
    ['en', 'Segmentation changed elsewhere', 'Replace the newer version with mine', 'Discard my edits and load the newer version…', 'Discard and load'],
    ['es', 'La segmentación ha cambiado en otro sitio', 'Sustituir la versión más reciente por la mía', 'Descartar mis cambios y cargar la versión más reciente…', 'Descartar y cargar'],
    ['de', 'Die Segmentierung wurde an anderer Stelle geändert', 'Die neuere Version durch meine ersetzen', 'Meine Änderungen verwerfen und die neuere Version laden…', 'Verwerfen und laden'],
  ])('rc166 prb044 two versions of a drawing: what each button does is said in %s', async (lng, title, mine, discard, sure) => {
    await i18n.changeLanguage(lng);
    const [overwrite, reload, keep] = [vi.fn(), vi.fn(), vi.fn()];
    render(<SegmentationConflictDialog conflict="This segmentation was modified by another session." onOverwrite={overwrite}
      onDiscardReload={reload} onDismiss={keep} />);
    expect(screen.getByRole('dialog', { name: title })).toBeInTheDocument();
    if (lng !== 'en') expect(document.body.textContent).not.toMatch(/another session|Overwrite|Discard|Keep editing|edits/);
    expect(screen.getByRole('button', { name: mine })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: discard }));
    expect(reload).not.toHaveBeenCalled();                               // asked twice: it destroys what was drawn
    expect(screen.getByText(i18n.t('saveConflict.discardWarning'))).toBeInTheDocument();      // and that it cannot be undone is said
    if (lng !== 'en') expect(document.body.textContent).not.toMatch(/undone|Discard|edits/);
    fireEvent.click(screen.getByRole('button', { name: sure }));
    expect(reload).toHaveBeenCalledTimes(1);
    expect(overwrite).not.toHaveBeenCalled();
  });

  it('rc166 prb044 the lesion card names the regions in the language of the screen', async () => {
    await i18n.changeLanguage('es');
    useSegmentationStore.setState({
      currentSegmentation: { segmentation_id: 'seg-1', file_id: 'f.nii.gz', total_slices: 2, metadata: { file_id: 'f.nii.gz',
        created_at: 'T0', modified_at: 'T1', labels: MAGNIMS_LESION_LABELS, analysis_data: { classification: {
          segmentation_id: 'seg-1', method: 'msmask', total_classified: 2, classified_lesion_footprint_sha256: 'aa',
          classification_summary: { Juxtacortical: 1, 'Deep White Matter': 1 },
          lesions: [lesion(1, 'Juxtacortical'), lesion(2, 'Deep White Matter')] } } } },
      activeSegmentation: { id: 'seg-1', labels: MAGNIMS_LESION_LABELS }, hasUnsavedMaskChanges: false,
      maskDigestCallback: vi.fn().mockResolvedValue('ab'.repeat(32)), maskValuesCallback: vi.fn(() => [1]),
    } as never);
    const { container } = render(<LesionDashboard segmentationId="seg-1" />);
    expect((await screen.findAllByText(/Yuxtacortical/)).length).toBeGreaterThan(1);      // the summary and the table
    expect(screen.getAllByText(/Sustancia Blanca Profunda/).length).toBeGreaterThan(1);
    expect(container.textContent).not.toMatch(/Juxtacortical|Deep White Matter/);
  });

  it('rc166 prb044 two regions in one component, and a name written by a person', async () => {
    await i18n.changeLanguage('de');
    const t = i18n.getFixedT('de');
    expect(regionText(t, 'Periventricular + Juxtacortical')).toBe('Periventrikulär + Juxtakortikal');
    expect(regionText(t, 'My label')).toBe('My label');
  });
});
