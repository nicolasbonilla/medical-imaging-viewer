/**
 * PRB-037 RC-161 (REQ-SAFE-079, REQ-SAFE-080; item 9) — the longitudinal comparison:
 *  - a comparison answered after the reader chose another pair of segmentations is discarded (its counts and its
 *    overlay belonged to the previous pair and were shown under the new one);
 *  - PRB-036 (RC-153) groups lesions that merged ("confluent") or split between the visits; the change table now says so.
 * The real panel with mocked API calls (harness of LongitudinalCompare.capa013.test.tsx).
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const compareLongitudinal = vi.fn();
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    listSegmentationsByFileIds: vi.fn(async (fileIds: string[]) =>
      fileIds[0] === 'file-ser-st1'
        ? [{ segmentation_id: 'seg1', metadata: { description: 'Lesions visit 1' } }]
        : [{ segmentation_id: 'seg2', metadata: { description: 'Lesions visit 2' } },
           { segmentation_id: 'seg2b', metadata: { description: 'Lesions visit 2 (other reader)' } }]),
    loadZoneMapMask: vi.fn(async () => ({ mask: new Uint8Array(8), depth: 2, height: 2, width: 2 })),
    compareLongitudinal: (...a: unknown[]) => compareLongitudinal(...a),
    reviewLongitudinalCandidates: vi.fn(),
    detectSELs: vi.fn(),
  },
}));
vi.mock('@/api/study', () => ({
  studyAPI: {
    listSeries: vi.fn(async (studyId: string) => [{ id: `ser-${studyId}` }]),
    listInstances: vi.fn(async (seriesId: string) => [{ gcs_object_name: `file-${seriesId}` }]),
  },
}));

import i18n from '@/i18n/config';
import { LongitudinalCompare } from './LongitudinalCompare';
import { LongitudinalResultPanel } from './LongitudinalResultPanel';
import { useSegmentationStore } from '@/store/useSegmentationStore';

const ACTIVITY = /activ|aktiv/i;
const STUDIES = [
  { id: 'st1', study_date: '2024-01-10', study_description: 'Brain MRI', modality: 'MR' },
  { id: 'st2', study_date: '2025-01-12', study_description: 'Brain MRI', modality: 'MR' },
] as any[];
const BINDING = { tp1_mask_sha256: 'a'.repeat(64), tp2_mask_sha256: 'b'.repeat(64) };
const EVIDENCE = {
  asset: 'LONG-FCE',
  version: '1.0.0',
  measured_on: '2026-10-22',
  dataset: 'open_ms longitudinal (public), expert-marked change masks',
  segmenter: 'FLAMeS 5-fold ensemble',
  patients: 20,
  stable_patients: 0,
  patients_with_false_candidate: 20,
  false_candidates_per_patient: 8.9,
  false_candidates_per_patient_ci95: [5.8, 12.6],
  after_subtraction_per_patient: 5.4,
  after_subtraction_per_patient_ci95: [3.45, 7.7],
  false_candidates: 178,
  all_candidates: 390,
  false_share_of_candidates: 178 / 390,
  source: 'Paper C pilot, arm A4 (PR #60)',
};
const ACQ_SAME = {
  status: 'same',
  required_fields: ['manufacturer', 'manufacturer_model_name', 'magnetic_field_strength_t', 'mr_acquisition_type', 'slice_thickness_mm'],
  fields_compared: ['manufacturer', 'manufacturer_model_name', 'magnetic_field_strength_t', 'mr_acquisition_type',
    'slice_thickness_mm', 'voxel_spacing_mm', 'repetition_time_ms', 'echo_time_ms', 'inversion_time_ms', 'spacing_between_slices_mm'],
  differing: [],
  missing: [],
};

function change(over: Record<string, unknown>) {
  return {
    centroid_z: 7, centroid_y: 16, centroid_x: 16, volume_tp1_mm3: 0, volume_tp2_mm3: 27,
    volume_tp1_ml: 0, volume_tp2_ml: 0.027, change_mm3: 27, change_percent: 100, iou: 0,
    region_id: null, region_name: null, ...over,
  };
}

/** A response as the backend of PR #62 sends it PLUS the CAPA-013 fields: the legacy flags are
 *  kept on purpose — the view must not turn them into an activity statement. */
function result(over: Record<string, unknown> = {}) {
  return {
    changes: [
      change({ status: 'new', clinically_significant: true, subtraction_confirmed: true, subtraction_signal: 1.2,
        candidate_key: 'c_00000000000000a1' }),
      change({ status: 'new', clinically_significant: true, subtraction_confirmed: false, subtraction_signal: 0.1,
        centroid_z: 3, candidate_key: 'c_00000000000000a2' }),
      change({ status: 'enlarged', volume_tp1_mm3: 20, volume_tp2_mm3: 30, change_percent: 50, centroid_z: 5,
        candidate_key: 'c_00000000000000a3' }),
      change({ status: 'stable', volume_tp1_mm3: 27, change_percent: 0, centroid_z: 2 }),
    ],
    total_lesions_tp1: 2, total_lesions_tp2: 4,
    burden_tp1_mm3: 47, burden_tp2_mm3: 111, burden_tp1_ml: 0.047, burden_tp2_ml: 0.111,
    burden_delta_mm3: 64, burden_delta_percent: 136.2,
    status_counts: { new: 2, resolved: 0, enlarged: 1, shrunk: 0, stable: 1 },
    new_lesion_min_diameter_mm: 3,
    // legacy flags (PR #62 backend)
    new_clinically_significant_count: 2, enlarging_count: 1, dit_candidate: true, activity_candidate: true,
    change_candidates: { new: 2, enlarging: 1, total: 3, confirmed: 0, rejected: 0, awaiting_review: 3 },
    registration_verified: false, adjudication_required: true, spacing_resolved: true,
    registration_applied: true, registration_advisory_qc: { translation_mm: 1.2, rotation_deg: 0.4 },
    caveat: 'New/enlarging/resolved counts are UNADJUDICATED CANDIDATES. Backend English caveat.',
    subtraction_available: true,
    subtraction_summary: { new_total: 2, new_subtraction_confirmed: 1, min_signal_sd: 0.5 },
    abstained: false, acquisition_check: ACQ_SAME,
    false_candidate_evidence: EVIDENCE,
    review_binding: BINDING,
    ...over,
  };
}


async function choosePair(qc: QueryClient) {
  const view = render(<QueryClientProvider client={qc}><LongitudinalCompare studies={STUDIES} /></QueryClientProvider>);
  fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: 'st1' } });
  await waitFor(() => expect(screen.getAllByRole('combobox')).toHaveLength(3));
  fireEvent.change(screen.getAllByRole('combobox')[1], { target: { value: 'seg1' } });
  fireEvent.change(screen.getAllByRole('combobox')[2], { target: { value: 'st2' } });
  await waitFor(() => expect(screen.getAllByRole('combobox')).toHaveLength(4));
  fireEvent.change(screen.getAllByRole('combobox')[3], { target: { value: 'seg2' } });
  return view;
}

beforeEach(async () => {
  compareLongitudinal.mockReset();
  useSegmentationStore.getState().clearLongitudinalOverlay();
  await act(async () => { await i18n.changeLanguage('en'); });
});

describe('RC-161: a comparison answered for a pair no longer selected is discarded', () => {
  it('rc161 the reader picks another visit-2 segmentation while the comparison runs: its result is not shown', async () => {
    let answer!: (v: unknown) => void;
    compareLongitudinal.mockImplementation(() => new Promise((r) => { answer = r; }));
    const view = await choosePair(new QueryClient({ defaultOptions: { queries: { retry: false } } }));
    fireEvent.click(screen.getByRole('button', { name: /compare/i }));
    await waitFor(() => expect(compareLongitudinal).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getAllByRole('combobox')[3], { target: { value: 'seg2b' } });
    await act(async () => { answer(result()); await new Promise((r) => setTimeout(r, 20)); });
    expect(screen.queryByTestId('longitudinal-candidates')).toBeNull();
    expect(view.container.textContent).not.toMatch(/\bmL\b/);
    expect(useSegmentationStore.getState().longitudinalTp1Mask).toBeNull();      // no overlay of the old pair
  });

  it('rc161 the same pair still selected: the result is shown (positive control)', async () => {
    compareLongitudinal.mockResolvedValue(result());
    await choosePair(new QueryClient({ defaultOptions: { queries: { retry: false } } }));
    fireEvent.click(screen.getByRole('button', { name: /compare/i }));
    await waitFor(() => expect(screen.getByTestId('longitudinal-candidates')).toBeInTheDocument());
    expect(useSegmentationStore.getState().longitudinalOverlayRegistered).toBe(false);   // the stored masks, said so
  });
});

describe('RC-161: merged and split lesions are named in the change table', () => {
  it('rc161 a confluent and a split change carry their badges', () => {
    const data = result({ changes: [
      change({ status: 'enlarged', volume_tp1_mm3: 20, volume_tp2_mm3: 60, confluent: true, candidate_key: 'c_1' }),
      change({ status: 'stable', volume_tp1_mm3: 30, volume_tp2_mm3: 30, split: true, centroid_z: 4 }),
    ] });
    render(<LongitudinalResultPanel result={data as never} tp1SegId="seg1" tp2SegId="seg2" onReviewed={() => {}} />);
    const toggle = screen.queryByRole('button', { name: /change table|candidat/i });
    if (toggle && !screen.queryByRole('table')) fireEvent.click(toggle);
    expect(screen.getByTestId('longitudinal-confluent')).toHaveTextContent('Confluent');
    expect(screen.getByTestId('longitudinal-split')).toHaveTextContent('Split');
  });
});
