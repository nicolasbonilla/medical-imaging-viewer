/**
 * useSegmentationMask Hook - ITK-SNAP Style Local-First Segmentation
 *
 * Architecture:
 * 1. Load entire 3D mask once at startup
 * 2. All painting happens locally in memory (instant, no network)
 * 3. Save only when user explicitly clicks "Save"
 * 4. Undo/redo via per-stroke slice snapshots
 * 5. Draw-over rules to prevent accidental label overwriting
 *
 * @module hooks/useSegmentationMask
 */

import { useState, useRef, useCallback } from 'react';
import { apiClient } from '@/services/apiClient';
import { TRANSFER_TIMEOUT } from '@/services/requestTimeouts';   // RC-167: masks are large transfers
import { brushCovers, type BrushShape } from '@/utils/brushFootprint';
import { useSegmentationStore } from '@/store/useSegmentationStore';

const API_BASE = '/api/v1/segmentation';
const MAX_UNDO = 50;

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type DrawOverMode = 'all' | 'emptyOnly' | 'activeLabel';

export interface LocalPaintStroke {
  x: number;
  y: number;
  sliceIndex: number;
  brushSize: number;
  labelId: number;
  erase: boolean;
  /** Which existing labels can be overwritten */
  drawOverMode?: DrawOverMode;
  /** When drawOverMode is 'activeLabel', which label may be overwritten */
  drawOverLabel?: number;
  /** RC-162: the brush shape the cursor shows ('circle' when absent) — the paint covers exactly those voxels. */
  brushShape?: BrushShape;
}

export interface SegmentationMaskState {
  isLoading: boolean;
  isDirty: boolean;
  isSaving: boolean;
  error: string | null;
  dimensions: { depth: number; height: number; width: number } | null;
  annotatedVoxels: number;
  /**
   * A-2 concurrency: set when the server refused the save (409) because another
   * session persisted a newer mask since this one loaded. The local edits are
   * KEPT (never silently discarded) and isDirty stays true; the UI must let the
   * clinician choose to Overwrite (deliberate) or Discard-and-reload (explicit).
   * null = no conflict.
   */
  conflict: string | null;
}

interface UndoEntry {
  sliceIndex: number;
  /** Copy of the full H*W slice BEFORE the stroke was applied */
  previousData: Uint8Array;
}

export interface UseSegmentationMaskReturn {
  state: SegmentationMaskState;
  /** Load a stored mask. RC-158: a load started earlier and answered after a newer load, initEmptyMask or clearMask
   *  is discarded (resolves false and changes nothing). */
  loadMask: (segmentationId: string) => Promise<boolean>;
  /** RC-157: whether a mask is held in memory now (read from the ref, never a value of an earlier render). */
  hasMask: () => boolean;
  /** Initialize an empty mask locally (no server call). For local-first creation. */
  initEmptyMask: (depth: number, height: number, width: number) => void;
  /** Update the segmentation ID after server-side creation. */
  updateSegmentationId: (id: string) => void;
  /**
   * Replace the WHOLE local mask with externally computed data (in-browser AI draft).
   * Must match the dimensions set by initEmptyMask exactly; otherwise nothing changes and
   * false is returned (fail closed). Marks the mask dirty and resets undo/redo.
   */
  importMask: (data: Uint8Array, dims: { depth: number; height: number; width: number }) => boolean;
  /** The current local mask bytes (depth, height, width) — read-only use, e.g. hashing for a review binding. */
  getMaskSnapshot: () => Uint8Array | null;
  paintStroke: (stroke: LocalPaintStroke) => void;
  getSliceMask: (sliceIndex: number) => Uint8Array | null;
  /** Save the mask. On a 409 conflict returns false and sets state.conflict
   * (the local edits are preserved). */
  saveMask: () => Promise<boolean>;
  /** A-2: deliberately overwrite the newer server version with the local edits
   * (the clinician's explicit "keep mine"). Clears the conflict on success. */
  overwriteSave: () => Promise<boolean>;
  /** A-2: DESTRUCTIVE — discard local edits + undo history and reload the
   * server's newer version. The UI MUST confirm before calling this. */
  discardAndReload: () => Promise<boolean>;
  /** A-2: dismiss the conflict banner without saving (keep editing locally). */
  dismissConflict: () => void;
  clearMask: () => void;
  getVoxel: (x: number, y: number, z: number) => number;
  isLoaded: boolean;
  markClean: () => void;
  /** Call on mousedown before painting — captures a slice snapshot for undo. False: nothing can be drawn now (no mask, or
   *  the server is about to replace it — RC-170). */
  beginStroke: (sliceIndex: number) => boolean;
  /** Call on mouseup / mouseleave */
  endStroke: () => void;
  /** Undo the last stroke. Returns true if successful. */
  undo: () => boolean;
  /** Redo the last undone stroke. Returns true if successful. */
  redo: () => boolean;
  canUndo: boolean;
  canRedo: boolean;
}

// ---------------------------------------------------------------------------
// Brush helpers
// ---------------------------------------------------------------------------

/**
 * Apply the brush to a 2D slice with optional draw-over predicate. RC-162: the voxels covered follow the ONE rule
 * the cursor is drawn with (utils/brushFootprint.ts) — a disc for 'circle', a square for 'square'.
 */
function applyBrush(
  slice: Uint8Array,
  width: number,
  height: number,
  centerX: number,
  centerY: number,
  brushSize: number,
  value: number,
  shape: BrushShape,
  canOverwrite?: (currentValue: number) => boolean,
): void {
  const radius = Math.floor(brushSize / 2);

  for (let dy = -radius; dy <= radius; dy++) {
    for (let dx = -radius; dx <= radius; dx++) {
      if (brushCovers(dx, dy, brushSize, shape)) {
        const px = centerX + dx;
        const py = centerY + dy;

        if (px >= 0 && px < width && py >= 0 && py < height) {
          const index = py * width + px;
          if (!canOverwrite || canOverwrite(slice[index])) {
            slice[index] = value;
          }
        }
      }
    }
  }
}

/** RC-170 (PRB-042): the server is about to replace this mask (region classification). Every change a person makes goes
 *  through beginStroke, paintStroke, undo or redo: none of them changes it until the new one is loaded. */
const drawingPaused = (segmentationId: string | null): boolean => segmentationId !== null
  && useSegmentationStore.getState().drawingPausedOn.includes(segmentationId);

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

export function useSegmentationMask(): UseSegmentationMaskReturn {
  const [state, setState] = useState<SegmentationMaskState>({
    isLoading: false,
    isDirty: false,
    isSaving: false,
    error: null,
    dimensions: null,
    annotatedVoxels: 0,
    conflict: null,
  });

  // 3D mask data
  const maskRef = useRef<Uint8Array | null>(null);
  const segmentationIdRef = useRef<string | null>(null);
  const dimensionsRef = useRef<{ depth: number; height: number; width: number } | null>(null);
  // A-2 concurrency baseline: the GCS object generation this client observed for
  // the loaded mask (X-Mask-Generation). Round-tripped as `If-Match` on save so a
  // stale overwrite is refused (409) instead of clobbering another session's work.
  // null = unknown (no header / local tier) -> save falls back to the server-side
  // instance baseline. Refreshed from the save response so sequential saves match.
  const baseGenerationRef = useRef<string | null>(null);

  // RC-158 (PRB-037 item 4): every change of the mask in memory counts one edit. A save reads the count BEFORE it
  // copies the mask; when it ends, the mask is marked saved only if no edit was made meanwhile — a stroke painted
  // while the upload was running stays "unsaved" (it was not in the copy that was stored).
  const editCountRef = useRef(0);
  // RC-158 (PRB-037 item 5): every load, initEmptyMask and clearMask takes a new number; the answer of a load whose
  // number is no longer the latest is discarded (a slow load of segmentation A could replace the mask of B).
  const loadSeqRef = useRef(0);

  // Undo / redo stacks (slice-level snapshots, one per stroke)
  const undoStackRef = useRef<UndoEntry[]>([]);
  const redoStackRef = useRef<UndoEntry[]>([]);
  // Counter to trigger re-renders when undo/redo availability changes
  const [undoVersion, setUndoVersion] = useState(0);

  // -----------------------------------------------------------------------
  // Load
  // -----------------------------------------------------------------------

  const loadMask = useCallback(async (segmentationId: string): Promise<boolean> => {
    const seq = ++loadSeqRef.current;   // RC-158
    setState(prev => ({ ...prev, isLoading: true, error: null }));

    try {
      const response = await apiClient.get(`${API_BASE}/${segmentationId}/mask/binary`, {
        responseType: 'arraybuffer',
        timeout: TRANSFER_TIMEOUT,
      });
      if (seq !== loadSeqRef.current) return false;   // RC-158: a newer load, a new or a closed mask since

      const buffer = response.data as ArrayBuffer;
      if (buffer.byteLength < 12) throw new Error('Invalid binary data: too short');

      const headerView = new DataView(buffer, 0, 12);
      const depth = headerView.getUint32(0, true);
      const height = headerView.getUint32(4, true);
      const width = headerView.getUint32(8, true);

      const maskData = new Uint8Array(buffer, 12);
      const expectedSize = depth * height * width;
      if (maskData.length !== expectedSize) {
        throw new Error(`Invalid mask size: expected ${expectedSize}, got ${maskData.length}`);
      }

      maskRef.current = maskData;
      segmentationIdRef.current = segmentationId;
      dimensionsRef.current = { depth, height, width };
      editCountRef.current += 1;   // RC-158: the mask in memory was replaced

      // A-2: capture THIS client's concurrency baseline (may be absent on the
      // local tier / older backend, in which case save uses the instance baseline).
      const gen = response.headers?.['x-mask-generation'];
      baseGenerationRef.current = gen != null ? String(gen) : null;

      // Reset undo stacks on new mask load
      undoStackRef.current = [];
      redoStackRef.current = [];
      setUndoVersion(0);

      let annotated = 0;
      for (let i = 0; i < maskData.length; i++) {
        if (maskData[i] > 0) annotated++;
      }

      setState(prev => ({
        ...prev,
        isLoading: false,
        isDirty: false,
        dimensions: { depth, height, width },
        annotatedVoxels: annotated,
        conflict: null,   // a fresh load reconciles any prior conflict
        error: null,
      }));

      return true;
    } catch (error: any) {
      if (seq !== loadSeqRef.current) return false;   // RC-158: superseded — its failure is not this mask's
      console.error('[useSegmentationMask] Failed to load mask:', error);
      setState(prev => ({
        ...prev,
        isLoading: false,
        error: error.message || 'Failed to load mask',
      }));
      return false;
    }
  }, []);

  // -----------------------------------------------------------------------
  // Init empty (local-first creation, no server call)
  // -----------------------------------------------------------------------

  const initEmptyMask = useCallback((depth: number, height: number, width: number): void => {
    loadSeqRef.current += 1;   // RC-158: a load still running belongs to the mask this one replaces
    editCountRef.current += 1;
    const size = depth * height * width;
    maskRef.current = new Uint8Array(size); // All zeros
    segmentationIdRef.current = null; // No server ID yet
    dimensionsRef.current = { depth, height, width };
    baseGenerationRef.current = null; // local-only mask: first save is create-only

    undoStackRef.current = [];
    redoStackRef.current = [];
    setUndoVersion(0);

    setState({
      isLoading: false,
      isDirty: false,
      isSaving: false,
      error: null,
      dimensions: { depth, height, width },
      annotatedVoxels: 0,
      conflict: null,
    });
  }, []);

  const updateSegmentationId = useCallback((id: string): void => {
    segmentationIdRef.current = id;
  }, []);

  const importMask = useCallback(
    (data: Uint8Array, dims: { depth: number; height: number; width: number }): boolean => {
      const current = dimensionsRef.current;
      const expected = dims.depth * dims.height * dims.width;
      if (
        !maskRef.current ||
        !current ||
        current.depth !== dims.depth ||
        current.height !== dims.height ||
        current.width !== dims.width ||
        data.length !== expected ||
        maskRef.current.length !== expected
      ) {
        console.error('[useSegmentationMask] importMask refused: dimensions do not match the open mask', {
          current,
          dims,
          length: data.length,
        });
        return false;
      }
      const copy = new Uint8Array(data); // never alias the caller's buffer
      let annotated = 0;
      for (let i = 0; i < copy.length; i++) if (copy[i] > 0) annotated++;
      maskRef.current = copy;
      editCountRef.current += 1;   // RC-158
      undoStackRef.current = [];
      redoStackRef.current = [];
      setUndoVersion(0);
      setState(prev => ({ ...prev, isDirty: true, annotatedVoxels: annotated, error: null }));
      return true;
    },
    [],
  );

  const getMaskSnapshot = useCallback((): Uint8Array | null => maskRef.current, []);
  const hasMask = useCallback((): boolean => maskRef.current !== null, []);

  // -----------------------------------------------------------------------
  // Undo / Redo
  // -----------------------------------------------------------------------

  /** Capture a snapshot of the current slice BEFORE painting begins. */
  const beginStroke = useCallback((sliceIndex: number): boolean => {
    const mask = maskRef.current;
    const dims = dimensionsRef.current;
    if (!mask || !dims || drawingPaused(segmentationIdRef.current)) return false;

    const { height, width } = dims;
    const sliceOffset = sliceIndex * height * width;
    // Copy current slice data (before any modification)
    const snapshot = mask.slice(sliceOffset, sliceOffset + height * width);

    undoStackRef.current.push({ sliceIndex, previousData: snapshot });
    if (undoStackRef.current.length > MAX_UNDO) {
      undoStackRef.current.shift();
    }
    // New action invalidates redo history
    redoStackRef.current = [];
    setUndoVersion(v => v + 1);
    return true;
  }, []);

  const endStroke = useCallback((): void => {
    // Currently a no-op marker; could be used for stroke batching in the future
  }, []);

  const undo = useCallback((): boolean => {
    const mask = maskRef.current;
    const dims = dimensionsRef.current;
    if (!mask || !dims || undoStackRef.current.length === 0 || drawingPaused(segmentationIdRef.current)) return false;

    const entry = undoStackRef.current.pop()!;
    const { sliceIndex, previousData } = entry;
    const { height, width } = dims;
    const sliceOffset = sliceIndex * height * width;

    // Save current state to redo stack
    const currentSlice = mask.slice(sliceOffset, sliceOffset + height * width);
    redoStackRef.current.push({ sliceIndex, previousData: currentSlice });

    // Restore the previous state
    mask.set(previousData, sliceOffset);
    editCountRef.current += 1;   // RC-158

    setState(prev => ({ ...prev, isDirty: true }));
    setUndoVersion(v => v + 1);
    return true;
  }, []);

  const redo = useCallback((): boolean => {
    const mask = maskRef.current;
    const dims = dimensionsRef.current;
    if (!mask || !dims || redoStackRef.current.length === 0 || drawingPaused(segmentationIdRef.current)) return false;

    const entry = redoStackRef.current.pop()!;
    const { sliceIndex, previousData } = entry;
    const { height, width } = dims;
    const sliceOffset = sliceIndex * height * width;

    // Save current state to undo stack
    const currentSlice = mask.slice(sliceOffset, sliceOffset + height * width);
    undoStackRef.current.push({ sliceIndex, previousData: currentSlice });

    // Restore the redo state
    mask.set(previousData, sliceOffset);
    editCountRef.current += 1;   // RC-158

    setState(prev => ({ ...prev, isDirty: true }));
    setUndoVersion(v => v + 1);
    return true;
  }, []);

  // -----------------------------------------------------------------------
  // Paint
  // -----------------------------------------------------------------------

  const paintStroke = useCallback((stroke: LocalPaintStroke): void => {
    const mask = maskRef.current;
    const dims = dimensionsRef.current;
    if (!mask || !dims) {
      console.warn('[useSegmentationMask] Cannot paint: mask not loaded');
      return;
    }
    if (drawingPaused(segmentationIdRef.current)) return;

    const { depth, height, width } = dims;
    const { x, y, sliceIndex, brushSize, labelId, erase, drawOverMode, drawOverLabel, brushShape = 'circle' } = stroke;

    if (sliceIndex < 0 || sliceIndex >= depth) return;

    const sliceOffset = sliceIndex * height * width;
    const sliceData = new Uint8Array(mask.buffer, mask.byteOffset + sliceOffset, height * width);

    const value = erase ? 0 : labelId;

    // Build draw-over predicate
    let canOverwrite: ((v: number) => boolean) | undefined;
    if (drawOverMode === 'emptyOnly') {
      // Only paint on empty pixels (or allow erasing our own label)
      canOverwrite = (v) => v === 0 || (erase && v === labelId);
    } else if (drawOverMode === 'activeLabel') {
      const target = drawOverLabel ?? labelId;
      canOverwrite = (v) => v === 0 || v === target;
    }
    // 'all' (default): no predicate → overwrites everything

    applyBrush(sliceData, width, height, x, y, brushSize, value, brushShape, canOverwrite);
    editCountRef.current += 1;   // RC-158

    setState(prev => ({ ...prev, isDirty: true }));
  }, []);

  // -----------------------------------------------------------------------
  // Read
  // -----------------------------------------------------------------------

  const getSliceMask = useCallback((sliceIndex: number): Uint8Array | null => {
    const mask = maskRef.current;
    const dims = dimensionsRef.current;
    if (!mask || !dims) return null;

    const { depth, height, width } = dims;
    if (sliceIndex < 0 || sliceIndex >= depth) return null;

    const sliceOffset = sliceIndex * height * width;
    return new Uint8Array(mask.buffer, mask.byteOffset + sliceOffset, height * width);
  }, []);

  const getVoxel = useCallback((x: number, y: number, z: number): number => {
    const mask = maskRef.current;
    const dims = dimensionsRef.current;
    if (!mask || !dims) return 0;

    const { depth, height, width } = dims;
    if (x < 0 || x >= width || y < 0 || y >= height || z < 0 || z >= depth) return 0;

    return mask[z * (height * width) + y * width + x];
  }, []);

  // -----------------------------------------------------------------------
  // Save
  // -----------------------------------------------------------------------

  // Shared write path. `force=true` (deliberate overwrite) sends X-Overwrite so
  // the server writes unconditionally; otherwise the client's A-2 baseline is
  // round-tripped as If-Match and a stale write comes back 409.
  const putMask = useCallback(async (force: boolean): Promise<boolean> => {
    const mask = maskRef.current;
    const dims = dimensionsRef.current;
    const segId = segmentationIdRef.current;
    if (!mask || !dims || !segId) return false;

    setState(prev => ({ ...prev, isSaving: true, error: null }));

    try {
      const { depth, height, width } = dims;
      const headerSize = 12;
      const buffer = new ArrayBuffer(headerSize + mask.length);
      const view = new DataView(buffer);

      view.setUint32(0, depth, true);
      view.setUint32(4, height, true);
      view.setUint32(8, width, true);

      // RC-158: the edits contained in this copy — read before copying
      const editsInCopy = editCountRef.current;
      new Uint8Array(buffer, headerSize).set(mask);

      const headers: Record<string, string> = { 'Content-Type': 'application/octet-stream' };
      if (force) {
        headers['X-Overwrite'] = 'true';
      } else if (baseGenerationRef.current != null) {
        headers['If-Match'] = baseGenerationRef.current;
      }

      const response = await apiClient.put(`${API_BASE}/${segId}/mask/binary`, buffer, { headers, timeout: TRANSFER_TIMEOUT });

      let annotated = 0;
      for (let i = 0; i < mask.length; i++) {
        if (mask[i] > 0) annotated++;
      }

      // A-2: refresh the baseline to the generation the server now holds so this
      // client's OWN next save matches instead of false-conflicting. If the server
      // could not report a generation (local tier / capture miss), CLEAR the
      // baseline rather than keep a now-stale token — the next save then omits
      // If-Match and defers to the freshly-advanced instance baseline instead of
      // spuriously 412-ing against a generation we know is out of date.
      const newGen = (response?.data as { generation?: number | null })?.generation;
      baseGenerationRef.current = newGen != null ? String(newGen) : null;

      // P-4.3: the server reports whether the save was DURABLE. A non-durable
      // save (ephemeral local fallback) must NOT clear the dirty flag — keep the
      // local edit as backup and surface a warning so the user retries. `durable`
      // absent (older backend) is treated as durable for backward compatibility.
      const durable = (response?.data as { durable?: boolean })?.durable !== false;
      if (!durable) {
        const msg =
          (response?.data as { message?: string })?.message ||
          'Save was not durable — your changes may be lost. Please retry.';
        console.warn('[useSegmentationMask] Non-durable save:', msg);
        setState(prev => ({
          ...prev,
          isSaving: false,
          annotatedVoxels: annotated,
          error: msg,
        }));
        return false;
      }

      // RC-158: saved = the copy that was stored is the mask in memory now. A stroke painted during the upload keeps
      // the mask unsaved (Save stays available, the dot stays, leaving asks).
      const unsavedSince = editCountRef.current !== editsInCopy;
      setState(prev => ({
        ...prev,
        isSaving: false,
        isDirty: unsavedSince,
        annotatedVoxels: annotated,
        error: null,
        conflict: null,
      }));

      return true;
    } catch (error: any) {
      // A-2: 409 = another session persisted a newer mask since we loaded. Do NOT
      // discard the local edits or clear isDirty — surface a conflict so the
      // clinician chooses Overwrite or Discard-and-reload. This is the whole point
      // of the guard: never lose the annotator's work to a silent last-writer-wins.
      if (error?.response?.status === 409) {
        const msg =
          (error.response?.data as { detail?: string })?.detail ||
          'This segmentation was modified by another session since you opened it. ' +
          'Your edits are kept — choose to overwrite the newer version or reload it.';
        console.warn('[useSegmentationMask] Save conflict (409):', msg);
        setState(prev => ({ ...prev, isSaving: false, conflict: msg }));
        return false;
      }
      console.error('[useSegmentationMask] Failed to save:', error);
      setState(prev => ({
        ...prev,
        isSaving: false,
        error: error.message || 'Failed to save mask',
      }));
      return false;
    }
  }, []);

  const saveMask = useCallback((): Promise<boolean> => putMask(false), [putMask]);

  // A-2: the clinician deliberately keeps their edits over the newer server
  // version. Unconditional write (X-Overwrite). Only reachable from the conflict UI.
  const overwriteSave = useCallback((): Promise<boolean> => putMask(true), [putMask]);

  // A-2: DESTRUCTIVE reconciliation — discard local edits + undo history and
  // reload the server's newer mask. loadMask already resets maskRef, the undo
  // stacks, and the conflict flag. The UI MUST confirm before calling this.
  const discardAndReload = useCallback(async (): Promise<boolean> => {
    const segId = segmentationIdRef.current;
    if (!segId) return false;
    return loadMask(segId);
  }, [loadMask]);

  const dismissConflict = useCallback((): void => {
    setState(prev => ({ ...prev, conflict: null }));
  }, []);

  // -----------------------------------------------------------------------
  // Clear / Clean
  // -----------------------------------------------------------------------

  const clearMask = useCallback((): void => {
    loadSeqRef.current += 1;   // RC-158: a load still running is for the mask closed here
    editCountRef.current += 1;
    maskRef.current = null;
    segmentationIdRef.current = null;
    dimensionsRef.current = null;
    baseGenerationRef.current = null;
    undoStackRef.current = [];
    redoStackRef.current = [];
    setUndoVersion(0);
    setState({
      isLoading: false,
      isDirty: false,
      isSaving: false,
      error: null,
      dimensions: null,
      annotatedVoxels: 0,
      conflict: null,
    });
  }, []);

  const markClean = useCallback((): void => {
    setState(prev => ({ ...prev, isDirty: false }));
  }, []);

  // -----------------------------------------------------------------------
  // Return
  // -----------------------------------------------------------------------

  return {
    state,
    loadMask,
    hasMask,
    initEmptyMask,
    updateSegmentationId,
    importMask,
    getMaskSnapshot,
    paintStroke,
    getSliceMask,
    saveMask,
    overwriteSave,
    discardAndReload,
    dismissConflict,
    clearMask,
    getVoxel,
    isLoaded: maskRef.current !== null,
    markClean,
    beginStroke,
    endStroke,
    undo,
    redo,
    canUndo: undoStackRef.current.length > 0,
    canRedo: redoStackRef.current.length > 0,
  };
}

export default useSegmentationMask;
