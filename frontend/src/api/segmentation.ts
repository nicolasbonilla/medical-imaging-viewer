/**
 * API client for segmentation operations
 */

import { apiClient } from '@/services/apiClient';
import { LONG, LONG_OPERATION_TIMEOUT_MS, TRANSFER, TRANSFER_TIMEOUT } from '@/services/requestTimeouts';   // RC-167
import { drawnLabelsSha256 } from '@/utils/drawnLabels';
import type { PairAttestation } from '@/services/qualityGate/gate';
import type {
  AIProvenance,
  ReaderStudyAssignment,
  ClinicianReview,
  CreateSegmentationRequest,
  SegmentationResponse,
  PaintStroke,
  LabelInfo,
  OverlayImageResponse,
  LesionAnalysisResult,
  DISAssessment,
  DISExternalEvidence,
  LongitudinalResult,
  SELResult,
  RegionClassificationResult,
  ClassificationMethod,
  ZoneMapResult,
  LesionAnnotation,
  CVSSummary,
  PRLSummary,
} from '@/types';

const API_PREFIX = '/api/v1';

export const segmentationAPI = {
  /**
   * Create a new segmentation for a file
   */
  async createSegmentation(request: CreateSegmentationRequest): Promise<SegmentationResponse> {
    const response = await apiClient.post<SegmentationResponse>(
      `${API_PREFIX}/segmentation/create`,
      request
    );
    return response.data;
  },

  /**
   * Record the clinician's explicit review of a saved AI draft (REQ-SAFE-030). Radiologists only. Bound to the
   * exact stored mask: `maskSha256` is the SHA-256 of the mask the clinician reviewed (409 if it differs).
   * PRB-029 (RC-091): with the label table the mask was drawn with (409 unless the stored one) and, PRB-030
   * (RC-092), the image under the mask on screen (409 unless on the mask's grid, in the same study) — the result of
   * the shared check of the view on screen (utils/confirmDrawCheck.ts).
   */
  async confirmAiReview(
    segmentationId: string,
    maskSha256: string,
    onScreen: { drawnLabels: ReadonlyArray<Pick<LabelInfo, 'id' | 'name' | 'color'>>; displayedImageFileId: string | null },
  ): Promise<AIProvenance> {
    const response = await apiClient.post<{ success: boolean; ai_provenance: AIProvenance }>(
      `${API_PREFIX}/segmentation/${segmentationId}/ai-review/confirm`,
      { mask_sha256: maskSha256, drawn_labels_sha256: await drawnLabelsSha256(onScreen.drawnLabels),
        displayed_image_file_id: onScreen.displayedImageFileId },
    );
    return response.data.ai_provenance;
  },

  /**
   * RC-131 (REQ-FUNC-119): keep the AI draft exactly as the model produced it, once, right after the draft's record
   * is created and before the clinician's version is saved. Same binary format as the mask upload. Write-once on the
   * server (409 on a repeat; 409 when the voxels are not the produced draft's).
   */
  async storeAiDraftOriginal(
    segmentationId: string,
    mask: Uint8Array,
    dims: { depth: number; height: number; width: number },
  ): Promise<void> {
    const buffer = new ArrayBuffer(12 + mask.length);
    const view = new DataView(buffer);
    view.setUint32(0, dims.depth, true);
    view.setUint32(4, dims.height, true);
    view.setUint32(8, dims.width, true);
    new Uint8Array(buffer, 12).set(mask);
    await apiClient.put(`${API_PREFIX}/segmentation/${segmentationId}/ai-draft/original`, buffer,
      { headers: { 'Content-Type': 'application/octet-stream' }, timeout: TRANSFER_TIMEOUT });
  },

  /**
   * RC-132 (REQ-FUNC-120): record the caller's saved segmentation as their own reading of the image BEFORE the AI
   * draft (radiologists, own segmentation drawn without AI, the saved mask `maskSha256`; write-once).
   */
  async recordUnaidedReading(segmentationId: string, maskSha256: string): Promise<{ segmentation_id: string; at: string }> {
    const response = await apiClient.post<{ success: boolean; unaided_read: { segmentation_id: string; at: string } }>(
      `${API_PREFIX}/segmentation/${segmentationId}/unaided-read`, { mask_sha256: maskSha256 });
    return response.data.unaided_read;
  },

  /** RC-132: is this image in the reader-study set read without the AI draft first, and has the caller read it? */
  async readerStudyAssignment(fileId: string): Promise<ReaderStudyAssignment> {
    const response = await apiClient.get<ReaderStudyAssignment>(`${API_PREFIX}/segmentation/reader-study/assignment`,
      { params: { file_id: fileId } });
    return response.data;
  },

  /**
   * PRB-003 (RC-071): record a radiologist's confirmation of a saved segmentation WITHOUT AI provenance (drawn here,
   * from a server tool, or uploaded). Bound to the exact stored mask: `maskSha256` is the SHA-256 of the mask the
   * radiologist checked (409 if it differs; 403 for other roles; 409 for an AI draft, which has its own review).
   * `regionCorrectionsSha256` acknowledges the region corrections by hand listed in the DIS state (409 without it
   * when there are any; second review of PR #68, N1). `onScreen` (next safety round): the digest of the
   * geometric-fallback regions checked one by one (PRB-028, RC-090; 409 without it when the DIS state lists any) and
   * the image under the mask on screen (PRB-030, RC-092; 409 unless on the mask's grid, in the same study).
   * PRB-040 (RC-169): with the lesions judged typical of multiple sclerosis (first voxels, among the `dis_lesions` of
   * the DIS state) and the regions declared without any; 409 unless every region with lesions that can count has one or
   * the other. DIS then counts the typical lesions only.
   */
  async confirmSegmentationReview(
    segmentationId: string,
    maskSha256: string,
    regionCorrectionsSha256: string | null | undefined,
    drawnLabels: ReadonlyArray<Pick<LabelInfo, 'id' | 'name' | 'color'>>,
    onScreen: {
      geometricRegionsReviewedSha256?: string | null;
      displayedImageFileId: string | null;
      typicalLesions: ReadonlyArray<readonly [number, number, number]>;
      regionsWithoutTypicalLesion: ReadonlyArray<number>;
    },
  ): Promise<ClinicianReview> {
    // Release 2026-10-25 (final check of PR #69, R2): the label table the mask was drawn with; the server refuses
    // a confirmation drawn with another table than the stored one.
    const drawnLabelsSha256Hex = await drawnLabelsSha256(drawnLabels);
    const response = await apiClient.post<{ success: boolean; clinician_review: ClinicianReview }>(
      `${API_PREFIX}/segmentation/${segmentationId}/review/confirm`,
      {
        mask_sha256: maskSha256,
        drawn_labels_sha256: drawnLabelsSha256Hex,
        typical_lesions: onScreen.typicalLesions,
        regions_without_typical_lesion: onScreen.regionsWithoutTypicalLesion,
        displayed_image_file_id: onScreen.displayedImageFileId,
        ...(regionCorrectionsSha256 ? { region_corrections_sha256: regionCorrectionsSha256 } : {}),
        ...(onScreen.geometricRegionsReviewedSha256
          ? { geometric_regions_reviewed_sha256: onScreen.geometricRegionsReviewedSha256 } : {}),
      },
    );
    return response.data.clinician_review;
  },

  /**
   * List all segmentations, optionally filtered by file_id
   */
  async listSegmentations(fileId?: string): Promise<SegmentationResponse[]> {
    const params = fileId ? { file_id: fileId } : {};
    const response = await apiClient.get<SegmentationResponse[]>(
      `${API_PREFIX}/segmentation/list`,
      { params }
    );
    return response.data;
  },

  /**
   * List segmentations across multiple file_ids (study-level query)
   */
  async listSegmentationsByFileIds(fileIds: string[]): Promise<SegmentationResponse[]> {
    if (fileIds.length === 0) return [];
    const response = await apiClient.get<SegmentationResponse[]>(
      `${API_PREFIX}/segmentation/list`,
      { params: { file_ids: fileIds.join(',') } }
    );
    return response.data;
  },

  /**
   * Get segmentation by ID
   */
  async getSegmentation(segmentationId: string): Promise<SegmentationResponse> {
    const response = await apiClient.get<SegmentationResponse>(
      `${API_PREFIX}/segmentation/${segmentationId}`
    );
    return response.data;
  },

  /**
   * Apply a paint stroke to the segmentation
   */
  async applyPaintStroke(segmentationId: string, stroke: PaintStroke): Promise<void> {
    await apiClient.post(`${API_PREFIX}/segmentation/${segmentationId}/paint`, stroke);
  },

  /**
   * Get overlay image (base image + segmentation mask)
   */
  async getOverlayImage(
    segmentationId: string,
    sliceIndex: number,
    options?: {
      windowCenter?: number;
      windowWidth?: number;
      colormap?: string;
      showLabels?: number[];
    }
  ): Promise<OverlayImageResponse> {
    const params: Record<string, unknown> = {};
    if (options?.windowCenter !== undefined) params.window_center = options.windowCenter;
    if (options?.windowWidth !== undefined) params.window_width = options.windowWidth;
    if (options?.colormap) params.colormap = options.colormap;
    if (options?.showLabels) params.show_labels = options.showLabels.join(',');

    const response = await apiClient.get<OverlayImageResponse>(
      `${API_PREFIX}/segmentation/${segmentationId}/slice/${sliceIndex}/overlay`,
      { params }
    );
    return response.data;
  },

  /**
   * Update label definitions
   */
  async updateLabels(segmentationId: string, labels: LabelInfo[]): Promise<void> {
    await apiClient.put(`${API_PREFIX}/segmentation/${segmentationId}/labels`, labels);
  },

  /**
   * Delete a segmentation
   */
  async deleteSegmentation(segmentationId: string): Promise<void> {
    await apiClient.delete(`${API_PREFIX}/segmentation/${segmentationId}`);
  },

  /**
   * Save segmentation to persistent storage (Firestore + GCS)
   * Should be called when changing slices or when user explicitly saves
   */
  async saveSegmentation(segmentationId: string): Promise<{ success: boolean; message: string }> {
    const response = await apiClient.post<{ success: boolean; message: string }>(
      `${API_PREFIX}/segmentation/${segmentationId}/save`
    );
    return response.data;
  },

  /**
   * Compare 2+ masks (segmentation or expert instance).
   * Returns pairwise Dice, Hausdorff, volume diff, and per-slice Dice.
   */
  async compareMasks(masks: { type: 'segmentation' | 'instance'; id: string; label: string }[]): Promise<ComparisonResult> {
    const response = await apiClient.post<ComparisonResult>(
      `${API_PREFIX}/segmentation/compare`,
      { masks },
      LONG,
    );
    return response.data;
  },

  /**
   * Analyze lesions using connected components.
   * Returns per-lesion stats, region summary, total burden, DIS info.
   */
  async analyzeLesions(segmentationId: string): Promise<LesionAnalysisResult> {
    const response = await apiClient.get<LesionAnalysisResult>(
      `${API_PREFIX}/segmentation/${segmentationId}/lesion-analysis`,
      LONG,
    );
    return response.data;
  },

  /**
   * Evaluate McDonald 2024 DIS criteria for a segmentation.
   *
   * Optionally supply external evidence the brain MRI cannot provide (spinal
   * cord / optic nerve involvement) and supportive specificity markers (central
   * vein sign, paramagnetic rim lesion, CSF-specific finding). Omitting them
   * returns the cacheable brain-only assessment (identical to before).
   */
  async getDISAssessment(
    segmentationId: string,
    evidence?: DISExternalEvidence,
  ): Promise<DISAssessment> {
    const params: Record<string, boolean> = {};
    if (evidence) {
      for (const [k, v] of Object.entries(evidence)) {
        if (typeof v === 'boolean') params[k] = v;
      }
    }
    const response = await apiClient.get<DISAssessment>(
      `${API_PREFIX}/segmentation/${segmentationId}/dis-assessment`,
      { params, timeout: LONG_OPERATION_TIMEOUT_MS },
    );
    return response.data;
  },

  /**
   * Compare lesion masks from two timepoints.
   * Returns per-lesion changes and burden delta.
   */
  async compareLongitudinal(
    tp1: { type: 'segmentation' | 'instance'; id: string },
    tp2: { type: 'segmentation' | 'instance'; id: string },
    qualityGateAttestation?: PairAttestation,
  ): Promise<LongitudinalResult> {
    const response = await apiClient.post<LongitudinalResult>(
      `${API_PREFIX}/segmentation/longitudinal/compare`,
      { tp1, tp2, ...(qualityGateAttestation ? { quality_gate_attestation: qualityGateAttestation } : {}) },
      LONG,
    );
    return response.data;
  },

  /**
   * Record a radiologist's decision on longitudinal change candidates (CAPA-013, RC-060).
   * Radiologists only (403 otherwise). Bound to the masks compared: `review_binding` is the one the
   * comparison returned; 409 if either segmentation changed since.
   */
  async reviewLongitudinalCandidates(body: {
    tp1: { type: 'segmentation'; id: string };
    tp2: { type: 'segmentation'; id: string };
    review_binding: { tp1_mask_sha256: string; tp2_mask_sha256: string };
    decisions: { candidate_key: string; decision: 'confirmed' | 'rejected' }[];
  }): Promise<{ success: boolean; recorded: number }> {
    const response = await apiClient.post<{ success: boolean; recorded: number }>(
      `${API_PREFIX}/segmentation/longitudinal/review`,
      body,
    );
    return response.data;
  },

  /**
   * Detect Slowly-Expanding Lesion (SEL) CANDIDATES between two timepoints — the
   * vanguard 'smoldering disease' biomarker (Elliott 2019), via the Jacobian of a
   * deformable TP2→TP1 registration. On-demand (heavier than the rigid compare).
   */
  async detectSELs(
    tp1: { type: 'segmentation'; id: string },
    tp2: { type: 'segmentation'; id: string },
    qualityGateAttestation?: PairAttestation,
  ): Promise<SELResult> {
    const response = await apiClient.post<SELResult>(
      `${API_PREFIX}/segmentation/longitudinal/sel`,
      // F2 (fifth review of PR #81): the pair's attestation, as for the comparison; the base body without one
      { tp1, tp2, ...(qualityGateAttestation ? { quality_gate_attestation: qualityGateAttestation } : {}) },
      LONG,
    );
    return response.data;
  },

  /**
   * Auto-classify lesions into MAGNIMS regions (PV, JC, IT, DWM).
   * Paths in order: LST-AI zones, parcellation + EDT, MSMask atlas (MNI-space images only),
   * geometric heuristics; the path used is returned. Region accuracy is unmeasured (HAZ-005).
   * The segmentation mask is reclassified in-place on the server.
   */
  async classifyRegions(
    segmentationId: string,
    options?: { parcellationId?: string; method?: ClassificationMethod },
  ): Promise<RegionClassificationResult> {
    const response = await apiClient.post<RegionClassificationResult>(
      `${API_PREFIX}/segmentation/${segmentationId}/classify-regions`,
      {
        parcellation_id: options?.parcellationId,
        method: options?.method ?? 'auto',
      },
      LONG,
    );
    return response.data;
  },

  /**
   * Get voxel-wise agreement map across N masks.
   * Returns binary data: [D:4][H:4][W:4][count:4][agreement:D*H*W bytes]
   */
  async getAgreementMap(masks: { type: 'segmentation' | 'instance'; id: string }[]): Promise<{
    data: Uint8Array;
    depth: number;
    height: number;
    width: number;
    maskCount: number;
  }> {
    const response = await apiClient.post(
      `${API_PREFIX}/segmentation/agreement-map`,
      { masks },
      { responseType: 'arraybuffer', timeout: LONG_OPERATION_TIMEOUT_MS }
    );
    const buffer = response.data as ArrayBuffer;
    const view = new DataView(buffer);
    const depth = view.getUint32(0, true);
    const height = view.getUint32(4, true);
    const width = view.getUint32(8, true);
    const maskCount = view.getUint32(12, true);
    const data = new Uint8Array(buffer, 16);
    return { data, depth, height, width, maskCount };
  },

  /**
   * Generate a MAGNIMS zone map for a brain MRI.
   * Creates a new segmentation where every brain voxel is classified into
   * PV / JC / IT / DWM zones using a parcellation + EDT, or the MSMask atlas for MNI-space images.
   */
  async generateZoneMap(
    fileId: string,
    parcellationId?: string,
  ): Promise<ZoneMapResult> {
    const response = await apiClient.post<ZoneMapResult>(
      `${API_PREFIX}/segmentation/generate-zone-map`,
      { file_id: fileId, parcellation_id: parcellationId },
      LONG,
    );
    return response.data;
  },

  /**
   * Load a zone map binary mask from the server.
   * Returns the Uint8Array mask data and its dimensions.
   */
  async loadZoneMapMask(
    segmentationId: string,
  ): Promise<{ mask: Uint8Array; depth: number; height: number; width: number }> {
    const response = await apiClient.get(
      `${API_PREFIX}/segmentation/${segmentationId}/mask/binary`,
      { responseType: 'arraybuffer', ...TRANSFER },
    );
    const buffer = response.data as ArrayBuffer;
    if (buffer.byteLength < 12) throw new Error('Invalid zone map data');
    const headerView = new DataView(buffer, 0, 12);
    const depth = headerView.getUint32(0, true);
    const height = headerView.getUint32(4, true);
    const width = headerView.getUint32(8, true);
    const mask = new Uint8Array(buffer, 12);
    return { mask, depth, height, width };
  },

  /**
   * Save CVS/PRL annotations for individual lesions (McDonald 2024 biomarkers).
   * RC-171 (PRB-043): only the fields the reader changed, and which lesions the table on screen numbers (409 when the
   * stored ones are others). The answer carries every reading of the lesions of the drawing, and how many wait because
   * theirs is no longer in it; `putWaitingAside` ends those, signed by this reader (they stay in the history).
   */
  async annotateLesions(
    segmentationId: string,
    annotations: Partial<LesionAnnotation>[],
    lesionFootprintSha256: string | undefined,
    putWaitingAside?: boolean,
  ): Promise<{ lesion_annotations: LesionAnnotation[]; cvs_summary: CVSSummary; prl_summary: PRLSummary; annotations_count: number;
    readings_waiting?: number }> {
    const { data } = await apiClient.post(
      `${API_PREFIX}/segmentation/${segmentationId}/lesion-annotations`,
      { annotations, lesion_footprint_sha256: lesionFootprintSha256 ?? null, ...(putWaitingAside ? { put_aside_waiting: true } : {}) },
    );
    return data;
  },
};

/** Comparison result types */
export interface PairwiseComparison {
  label_a: string;
  label_b: string;
  /** RC-154 (PRB-036 F5): false when the two masks are on different voxel grids — then every figure is null. */
  comparable?: boolean;
  /** Why the pair was not compared (only when `comparable` is false). */
  not_comparable_reason?: string;
  dice: number | null;
  /** Normalised Dice (nDSC, Shifts) — load-corrected Dice, comparable across lesion loads. */
  ndsc?: number;
  hausdorff_mm: number | null;
  /** Average symmetric surface distance (mm) — MSSEG-2/Anima mean-boundary metric. */
  assd_mm?: number | null;
  /** Absolute volume difference (fraction of the reference volume B) — MSSEG/ISBI. */
  avd?: number;
  volume: {
    volume_a_mm3: number;
    volume_b_mm3: number;
    diff_mm3: number;
    diff_percent: number;
  } | null;
  per_slice_dice: number[];
  /** Lesion-wise detection metrics (ISBI-2015/MSSEG-2016). B = reference, A = prediction. */
  lesion_detection?: LesionDetectionMetrics;
}

/** Lesion-WISE detection metrics — a distinct quality axis from Dice (voxel overlap). */
export interface LesionDetectionMetrics {
  ref_lesion_count: number;
  pred_lesion_count: number;
  true_positives: number;
  false_positives: number;
  false_negatives: number;
  /** Sensitivity / lesion true-positive rate = detected reference lesions / reference lesions. */
  sensitivity_ltpr: number;
  /** Precision / lesion positive-predictive value = predictions hitting a real lesion / predictions. */
  precision_lppv: number;
  /** Lesion false-positive rate = false-positive predictions / predictions (= 1 - precision). */
  false_positive_rate_lfpr?: number;
  lesion_f1: number;
  /** Detection sensitivity (LTPR) stratified by reference-lesion size band. */
  size_stratified_sensitivity?: {
    unit: 'mm3' | 'voxels' | string;
    buckets: Array<{
      bucket: string;
      min: number;
      max: number | null;
      n_ref: number;
      detected: number;
      sensitivity_ltpr: number | null;
    }>;
  };
  min_overlap_ratio: number;
  connectivity: number;
}

export interface ComparisonResult {
  comparisons: PairwiseComparison[];
  mask_count: number;
}
