/**
 * RC-138 (REQ-SAFE-064, HAZ-008; DRAFT — PENDING owner approval): under a met brain-DIS result the dashboard shows the
 * 2024 McDonald rule for people older than 50 years or with vascular risk or migraine, when it applies AND when it
 * could not be checked (never silent), with the backend's text in the user's language; never when it does not apply
 * and never under a not-met result.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';

const getDISAssessment = vi.fn();
const analyzeLesions = vi.fn();
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    getDISAssessment: (...a: unknown[]) => getDISAssessment(...a),
    analyzeLesions: (...a: unknown[]) => analyzeLesions(...a),
    confirmSegmentationReview: vi.fn(),
    getSegmentation: vi.fn(async () => ({ segmentation_id: 'seg-1', metadata: { analysis_data: null } })),
    classifyRegions: vi.fn(),
    annotateLesions: vi.fn(),
    confirmAiReview: vi.fn(),
  },
}));
vi.mock('sonner', () => ({ toast: { loading: vi.fn(), success: vi.fn(), error: vi.fn() } }));

import { LesionDashboard } from './LesionDashboard';
import { useSegmentationStore } from '@/store/useSegmentationStore';

const DIGEST = 'cd'.repeat(32);
const ANALYSIS = {
  segmentation_id: 'seg-1',
  lesions: [
    { id: 1, label_id: 1, region: 'Periventricular', voxel_count: 12, volume_mm3: 36, volume_ml: 0.036,
      size_category: 'small', centroid: { z: 3, y: 3, x: 3 }, bounding_box: {} },
    { id: 2, label_id: 2, region: 'Juxtacortical', voxel_count: 12, volume_mm3: 36, volume_ml: 0.036,
      size_category: 'small', centroid: { z: 7, y: 13, x: 13 }, bounding_box: {} },
  ],
  total_count: 2, total_burden_mm3: 72, total_burden_ml: 0.072, regions: {},
  size_distribution: { small: 2, medium: 0, large: 0 }, unique_labels: [1, 2],
};

const evaluated = (met: boolean, belowSize = 0) => ({
  segmentation_id: 'seg-1', evaluation_status: 'evaluated', dis_met_brain: met, dis_met: met,
  dis_criteria_version: 'McDonald 2024 (Montalban et al., Lancet Neurology 2025)',
  brain_regions_with_lesions: met ? 2 : 1, brain_regions_evaluated: 3, total_dis_regions: 5,
  total_topographies_involved: met ? 2 : 1, dis_met_full: met, dit_waiver_supported: false,
  supportive_specificity_markers: { central_vein_sign: null, paramagnetic_rim_lesion: null, csf_specific: null },
  specificity_marker_present: false, external_evidence_provided: false,
  decision_support_note: 'Radiological decision support only — NOT a diagnosis.', note: 'Brain MRI: 3 of 5.',
  region_details: {
    Periventricular: { label_id: 1, present: met, voxel_count: 12, qualifying_lesion_count: met ? 1 : 0,
                       below_size_lesion_count: belowSize },
    Juxtacortical: { label_id: 2, present: true, voxel_count: 12, qualifying_lesion_count: 1, below_size_lesion_count: 0 },
    Infratentorial: { label_id: 3, present: false, voxel_count: 0, qualifying_lesion_count: 0, below_size_lesion_count: 0 },
  },
  lesion_size_rule: { min_largest_extent_mm: 3, min_volume_mm3: 3, largest_extent: 'x', source: 'MAGNIMS 2021' },
  below_size_lesion_count: belowSize,
  dwm_lesion_count: 0, dwm_voxels: 0, has_active_lesions: false, has_black_holes: false,
  active_voxels: 0, black_hole_voxels: 0,
  segmentation_review: { status: 'confirmed', source: 'origin_not_recorded', reviewed_by: 'dr_rev',
                         reviewed_at: '2026-11-21T10:00:00Z', reviewed_mask_sha256: DIGEST, current_mask_sha256: DIGEST },
});

function seedStore() {
  useSegmentationStore.setState({
    currentSegmentation: {
      segmentation_id: 'seg-1', file_id: 'f.nii.gz', total_slices: 10,
      metadata: { file_id: 'f.nii.gz', created_at: 'T0', modified_at: 'T1', labels: [], analysis_data: null },
    } as never,
    maskDigestCallback: vi.fn().mockResolvedValue(DIGEST),
    hasUnsavedMaskChanges: false,
  } as never);
}

async function showResult(block: Record<string, unknown>) {
  seedStore();
  analyzeLesions.mockResolvedValue(ANALYSIS);
  getDISAssessment.mockResolvedValue(block);
  render(<LesionDashboard segmentationId="seg-1" />);
  fireEvent.click(screen.getByRole('button', { name: 'Analyze' }));
  return screen.findByTestId('dis-result');
}

beforeEach(() => {
  getDISAssessment.mockReset();
  analyzeLesions.mockReset();
});

const NOTE_APPLIES = 'This rule applies to this person: in people older than 50 years ... This brain MRI count does not provide it.';
const NOTE_UNKNOWN = 'Whether this rule applies could not be checked (age or vascular risk not known): ...';
const withRule = (met: boolean, applies: boolean | null) => ({
  ...evaluated(met),
  additional_evidence_2024: {
    applies, age_basis: 'study_date', evidence_supplied: null,
    note: applies === true ? NOTE_APPLIES : applies === null ? NOTE_UNKNOWN : null,
    note_i18n: applies === true ? { en: NOTE_APPLIES } : applies === null ? { en: NOTE_UNKNOWN } : null,
  },
});

describe('RC-138 the 2024 McDonald rule over 50 years, vascular risk or migraine', () => {
  it('rc138 shown under a met result when the rule applies', async () => {
    await showResult(withRule(true, true));
    expect(screen.getByTestId('dis-additional-evidence-2024')).toHaveTextContent('This rule applies to this person');
  });

  it('rc138 shown under a met result when it could not be checked (never silent)', async () => {
    await showResult(withRule(true, null));
    expect(screen.getByTestId('dis-additional-evidence-2024')).toHaveTextContent('could not be checked');
  });

  it('rc138 not shown when the rule does not apply', async () => {
    await showResult(withRule(true, false));
    expect(screen.queryByTestId('dis-additional-evidence-2024')).not.toBeInTheDocument();
  });

  it('rc138 not shown under a not-met result', async () => {
    await showResult(withRule(false, true));
    expect(screen.queryByTestId('dis-additional-evidence-2024')).not.toBeInTheDocument();
  });

  it('rc138 an older result without the block still renders (no crash, no line)', async () => {
    await showResult(evaluated(true));
    expect(screen.queryByTestId('dis-additional-evidence-2024')).not.toBeInTheDocument();
  });
});
