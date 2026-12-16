/**
 * 3D Brain MRI Viewer using NiiVue volume rendering.
 *
 * Two modes:
 * - Volume: single NiiVue canvas with 3D ray-casting (rotate, zoom, pan)
 * - Multiplanar: 2x2 grid — 3D + Axial + Coronal + Sagittal, all synced
 *
 * Downloads NIfTI once with progress tracking, then loads into NiiVue
 * from a blob URL (no repeated network calls on mode switch).
 *
 * PRB-004 review of PR #71 (Class C, HAZ-006):
 *   M1  the lesion mask and both visit masks are requested aligned to the image shown (`?ref_file_id=`) and
 *       drawn only when their voxel order is known (RC-031 marker) and they carry a scanner position (not the
 *       identity fallback); otherwise they are not drawn and the view says which and why;
 *   M2  a segmentation not saved yet is announced, not silently absent;
 *   M3  "go to slice" reaches storage slice k on its own axis (voxel → scanner mm → niivue), as the
 *       selected-lesion path does — not index / (depth − 1) on the axial axis;
 *   m2  the later visit is drawn red (it was the top of "hot": white);
 *   m6  the lesion mask is drawn in its label colours (MAGNIMS regions: the shared mapping).
 * Re-review (39f9d44..4626d17):
 *   R1  a mask download that fails is named ("could not be loaded"), and a mask buffer is cleared as soon as its
 *       request changes — the previous segmentation is never drawn under the new one's name;
 *   R3  unsaved edits on a saved segmentation are stated (3D draws the last saved mask);
 *   R4  an identity-transform mask is drawn when the image's own transform is the identity too;
 *   R7  niivue's view-type and clip-plane keys are off (panel labels and the app's clip-plane controls stay true).
 *
 * @module components/ImageViewer3D
 */

import { useEffect, useRef, useState, useMemo, useCallback } from 'react';
import { useTranslation } from 'react-i18next';
import { Niivue, NVImage, SLICE_TYPE, SHOW_RENDER } from '@niivue/niivue';
import { Loader2, AlertCircle, Box, ZoomIn, ZoomOut, Eye } from 'lucide-react';
import { useViewerStore } from '@/store/useViewerStore';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { createBoundingBoxMZ3, lesionVoxelToNifti } from '@/utils/boundingBoxMesh';
import { ViewportSafetyOverlay } from './ViewportSafetyOverlay';
import { fetchWithSession, getAccessToken } from '@/services/session';
import {
  niftiNameFor, LABEL_MASK_DISPLAY_RANGE, voxelGridOf, maskPlaceableIn3D, segmentationNiftiPath,
  type Mask3DCheck, type VolumeLike,
} from '@/utils/niivueVoxelGrid';
import { regionZoneRgba } from '@/utils/regionColors';
import { maskLabelColormap, type MaskLabelColormap } from '@/utils/maskLabelColormap';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

function getAuthHeaders(): Record<string, string> {
  const token = getAccessToken();   // CAPA-015 re-review N3: only this tab's own token
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function fetchWithProgress(
  url: string,
  headers: Record<string, string>,
  onProgress: (percent: number, loadedMB: number, totalMB: number) => void,
): Promise<ArrayBuffer> {
  // CAPA-015 RC-069: current bearer token + silent refresh / re-login on 401.
  const response = await fetchWithSession(url, { headers });
  if (!response.ok) {
    const text = await response.text().catch(() => '');
    throw new Error(`HTTP ${response.status}: ${text.slice(0, 200) || response.statusText}`);
  }
  const contentLength = response.headers.get('content-length');
  const total = contentLength ? parseInt(contentLength, 10) : 0;
  if (!total || !response.body) {
    onProgress(-1, 0, 0);
    const buffer = await response.arrayBuffer();
    onProgress(100, buffer.byteLength / 1048576, buffer.byteLength / 1048576);
    return buffer;
  }
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let received = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    received += value.length;
    onProgress(Math.round((received / total) * 100), received / 1048576, total / 1048576);
  }
  const merged = new Uint8Array(received);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.length;
  }
  return merged.buffer;
}

const COLORMAPS_3D = [
  { id: 'gray', label: 'Gray' },
  { id: 'hot', label: 'Hot' },
  { id: 'bone', label: 'Bone' },
  { id: 'winter', label: 'Winter' },
  { id: 'viridis', label: 'Viridis' },
  { id: 'cool', label: 'Cool' },
  { id: 'ge_color', label: 'GE Color' },
  { id: 'inferno', label: 'Inferno' },
] as const;

/** Panel labels for 2x2 grid */
const PANEL_CONFIG = [
  { key: '3d', sliceType: SLICE_TYPE.RENDER, label: '3D' },
  { key: 'axial', sliceType: SLICE_TYPE.AXIAL, label: 'Axial' },
  { key: 'coronal', sliceType: SLICE_TYPE.CORONAL, label: 'Coronal' },
  { key: 'sagittal', sliceType: SLICE_TYPE.SAGITTAL, label: 'Sagittal' },
] as const;

/**
 * Register a discrete MAGNIMS zone colormap on a NiiVue instance.
 * Uses addColormap (custom colormap) instead of colormapLabel which
 * doesn't render colors in 3D volume mode.
 *
 * With cal_min=0, cal_max=4 the value→index mapping is:
 *   value 0 → idx 0 (transparent), value 1 → idx ~64 (PV),
 *   value 2 → idx ~128 (JC), value 3 → idx ~191 (IT), value 4 → idx 255 (DWM)
 */
function registerZoneMapColormap(nv: Niivue): void {
  const R = new Array(256).fill(0);
  const G = new Array(256).fill(0);
  const B = new Array(256).fill(0);
  const A = new Array(256).fill(0); // transparent by default (background)
  const I = new Array(256).fill(0);
  for (let i = 0; i < 256; i++) I[i] = i;

  // PRB-010: the one shared region mapping (utils/regionColors.ts, Okabe-Ito), the same as the
  // legends and the 2D overlay (was red / green / blue / yellow).
  // PV indices 32-95, JC 96-159, IT 160-223, DWM 224-255.
  const zone = regionZoneRgba(255);
  const ranges: Array<[number, number, number]> = [[1, 32, 96], [2, 96, 160], [3, 160, 224], [4, 224, 256]];
  for (const [id, from, to] of ranges) {
    for (let i = from; i < to; i++) { R[i] = zone[id].r; G[i] = zone[id].g; B[i] = zone[id].b; A[i] = 255; }
  }

  nv.addColormap('magnims_zones', { R, G, B, A, I });
}

/** The masks the 3D view composites, for the "not drawn" notice. */
type Mask3D = 'lesion' | 'visit1' | 'visit2';
type Mask3DProblem = Exclude<Mask3DCheck, { ok: true }>['reason'] | 'unsaved' | 'load';
const MASK_3D_NAME: Record<Mask3D, [string, string]> = {
  lesion: ['viewer.mask3dLesion', 'the segmentation'],
  visit1: ['viewer.mask3dVisit1', 'the earlier visit'],
  visit2: ['viewer.mask3dVisit2', 'the later visit'],
};
const MASK_3D_REASON: Record<Mask3DProblem, [string, string]> = {
  order: ['viewer.mask3dReasonOrder', 'stored in an older voxel order'],
  position: ['viewer.mask3dReasonPosition', 'no scanner position stored with it'],
  unsaved: ['viewer.mask3dReasonUnsaved', 'not saved yet'],
  load: ['viewer.mask3dReasonLoad', 'could not be loaded'],
};

/**
 * Review M1: load a mask volume and decide whether the 3D view may draw it (composited by its own affine).
 * Returns the volume, or the reason it is not drawn.
 */
async function loadMask3D(
  buffer: ArrayBuffer, stem: string, opts: Record<string, unknown>, image?: Niivue,
): Promise<{ vol: NVImage; problem: null } | { vol: null; problem: Exclude<Mask3DProblem, 'unsaved' | 'load'> }> {
  // PRB-005: the bytes themselves (a copy per instance), with an explicit NIfTI name — no blob URL.
  const name = niftiNameFor(buffer, stem);
  const vol = await NVImage.loadFromUrl({ url: name, name, buffer: buffer.slice(0), ...opts });
  const imageVol = image?.volumes?.[0] as unknown as VolumeLike | undefined;
  const check = maskPlaceableIn3D(voxelGridOf(vol as unknown as VolumeLike), (vol as unknown as VolumeLike).hdr.description,
    imageVol ? voxelGridOf(imageVol) : undefined);
  return check.ok ? { vol, problem: null } : { vol: null, problem: check.reason };
}

/** Review m6: the lesion mask's colours — its label table (regions: the shared mapping), else one red. */
function lesionMaskDisplay(nv: Niivue, labelCm: MaskLabelColormap | null): Record<string, unknown> {
  if (!labelCm) return { colormap: 'red', ...LABEL_MASK_DISPLAY_RANGE }; // PRB-006: never the MRI window
  nv.addColormap(labelCm.name, labelCm.colormap);
  return { colormap: labelCm.name, cal_min: labelCm.cal_min, cal_max: labelCm.cal_max };
}

/**
 * Review M3: niivue's crosshair position for storage slice k of the first volume — the centre voxel of that
 * slice taken through the volume's own voxel-to-scanner transform and niivue's mm → fraction, on the one
 * niivue axis along which storage k advances (a sagittally stored volume advances along left-right). The
 * other two coordinates are left where they are.
 */
function crosshairForStorageSlice(nv: Niivue, k: number): { axis: number; frac: number } | null {
  const vol = nv.volumes?.[0] as unknown as VolumeLike | undefined;
  const a = vol?.hdr?.affine;
  const d = vol?.hdr?.dims;
  if (!a || !d || (d[3] | 0) < 1) return null;
  const depth = d[3] | 0;
  const kk = Math.max(0, Math.min(depth - 1, k));
  const ci = ((d[1] | 0) - 1) / 2;
  const cj = ((d[2] | 0) - 1) / 2;
  const fracOf = (kz: number) => {
    const mm = [0, 1, 2].map((r) => a[r][0] * ci + a[r][1] * cj + a[r][2] * kz + a[r][3]);
    return Array.from(nv.mm2frac(mm as [number, number, number], 0) as ArrayLike<number>);
  };
  const here = fracOf(kk);
  const step = fracOf(kk + (kk + 1 < depth ? 1 : -1));
  const deltas = [0, 1, 2].map((n) => Math.abs(step[n] - here[n]));
  const axis = deltas.indexOf(Math.max(...deltas));
  return Number.isFinite(here[axis]) ? { axis, frac: here[axis] } : null;
}

/** Create a NiiVue instance for a specific slice type */
function createNvInstance(sliceType: number): Niivue {
  const nv = new Niivue({
    backColor: [0, 0, 0, 1],
    show3Dcrosshair: sliceType === SLICE_TYPE.RENDER,
    isRadiologicalConvention: false,
    sliceType,
    multiplanarShowRender: SHOW_RENDER.NEVER,
    // Film capture (2026-10-28, RC-023): niivue's colour bar runs along the bottom of the render, under the
    // safety overlay's standing "Laterality not labelled" caveat — both unreadable. Off: the colour scale of an
    // MRI in arbitrary units is not a measurement, and the colormap is named in the sidebar.
    isColorbar: false,
    // RC-023 (HAZ-006, CAPA-010): no laterality glyph in 3D. The orientation cube carries
    // L/R/A/P/S/I letters and niivue draws L/R/A/P/S/I slice letters by DEFAULT
    // (isOrientationTextVisible defaults to true), while laterality labelling is not
    // verified (CAPA-004 CA-4.3). The orientation is reported as text by the safety overlay.
    isOrientCube: false,
    isOrientationTextVisible: false,
    // Re-review R7: niivue's view-type key (V) would turn a panel labelled "Axial" into another view, and its
    // clip-plane keys would move the clip plane behind the app's own clip-plane controls. Off.
    viewModeHotKey: '',
    clipPlaneHotKey: '',
    cycleClipPlaneHotKey: '',
    crosshairWidth: 1,
    crosshairColor: [1, 0, 0, 1],
    textHeight: 0.03,
    clipPlaneColor: [1, 1, 1, 0.5],
    loadingText: '',
  });
  return nv;
}

interface ImageViewer3DProps {
  /** RC-016 (CAPA-010): patient identity annotated on the 3D viewport, as in 2D. */
  patientName?: string;
  patientMRN?: string;
  studyDescription?: string;
}

export default function ImageViewer3D({ patientName, patientMRN, studyDescription }: ImageViewer3DProps = {}) {
  const { t } = useTranslation();
  const containerRef = useRef<HTMLDivElement>(null);

  const currentSeries = useViewerStore((s) => s.currentSeries);
  const render3DMode = useViewerStore((s) => s.render3DMode);
  const colormap3D = useViewerStore((s) => s.colormap3D);
  const clipPlaneEnabled = useViewerStore((s) => s.clipPlaneEnabled);
  const clipPlanePosition = useViewerStore((s) => s.clipPlanePosition);
  const clipPlaneAxis = useViewerStore((s) => s.clipPlaneAxis);
  const currentSegmentation = useSegmentationStore((s) => s.currentSegmentation);
  const selectedLesion = useSegmentationStore((s) => s.selectedLesion);
  const zoneMapSegId = useSegmentationStore((s) => s.zoneMapSegId);
  const zoneMapVisible = useSegmentationStore((s) => s.zoneMapVisible);
  const zoneMapOpacity = useSegmentationStore((s) => s.zoneMapOpacity);
  const currentSliceIndex = useViewerStore((s) => s.currentSliceIndex);

  // Review m6: the label table the lesion mask was saved with.
  const savedLabels = currentSegmentation?.metadata?.labels;
  const labelsKey = (savedLabels ?? []).map((l) => `${l.id}${l.color}`).join(',');
  const lesionLabelCm = useMemo(() => maskLabelColormap(savedLabels),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [labelsKey]);
  // Review M1: masks loaded but not drawn (unknown voxel order / no scanner position), per mask.
  const [masksNotDrawn, setMasksNotDrawn] = useState<Partial<Record<Mask3D, Mask3DProblem>>>({});
  // Re-review R1: masks whose download failed (named "could not be loaded").
  const [maskLoadFailed, setMaskLoadFailed] = useState<Partial<Record<Mask3D, boolean>>>({});
  const markLoad = useCallback((mask: Mask3D, failed: boolean) =>
    setMaskLoadFailed((prev) => (!!prev[mask] === failed ? prev : { ...prev, [mask]: failed })), []);
  // Re-review R3: edits not saved yet on the shown segmentation (3D draws the last saved mask).
  const unsavedEdits = useSegmentationStore((s) => s.hasUnsavedMaskChanges || s.isDirty);

  // Longitudinal overlay state
  const longTp1SegId = useSegmentationStore((s) => s.longitudinalTp1SegId);
  const longTp2SegId = useSegmentationStore((s) => s.longitudinalTp2SegId);
  const longitudinalVisible = useSegmentationStore((s) => s.longitudinalVisible);

  // Downloaded NIfTI data (persists across mode switches)
  const [niftiBuffer, setNiftiBuffer] = useState<ArrayBuffer | null>(null);
  const [segBuffer, setSegBuffer] = useState<ArrayBuffer | null>(null);
  const [zoneMapBuffer, setZoneMapBuffer] = useState<ArrayBuffer | null>(null);
  const [longTp1Buffer, setLongTp1Buffer] = useState<ArrayBuffer | null>(null);
  const [longTp2Buffer, setLongTp2Buffer] = useState<ArrayBuffer | null>(null);

  // Loading state
  const [isLoading, setIsLoading] = useState(false);
  const [loadProgress, setLoadProgress] = useState(0);
  const [loadedMB, setLoadedMB] = useState(0);
  const [totalMB, setTotalMB] = useState(0);
  const [error, setError] = useState<string | null>(null);

  // Volume mode: single instance
  const volumeCanvasRef = useRef<HTMLCanvasElement>(null);
  const volumeNvRef = useRef<Niivue | null>(null);
  const [volumeReady, setVolumeReady] = useState(false);
  const bboxMeshUrlRef = useRef<string | null>(null);

  // Multiplanar mode: 4 instances
  const mpCanvasRefs = useRef<(HTMLCanvasElement | null)[]>([null, null, null, null]);
  const mpNvRefs = useRef<(Niivue | null)[]>([null, null, null, null]);
  const [mpReady, setMpReady] = useState(false);

  const [containerSize, setContainerSize] = useState({ width: 0, height: 0 });

  // Per-panel controls
  const [panelOpacity, setPanelOpacity] = useState([1, 1, 1, 1]);
  const [panelZoom, setPanelZoom] = useState([1, 1, 1, 1]);

  const fileId = currentSeries?.file_id;

  const niftiUrl = useMemo(() => {
    if (!fileId) return null;
    return `${API_BASE_URL}/api/v1/imaging/nifti/${fileId}`;
  }, [fileId]);

  // Review M1: requested aligned to the image shown (server-side realignment of a mask on its grid).
  const segNiftiUrl = useMemo(() => {
    const segId = currentSegmentation?.segmentation_id;
    if (!segId || segId.startsWith('local-')) return null;
    return `${API_BASE_URL}${segmentationNiftiPath(segId, fileId)}`;
  }, [currentSegmentation?.segmentation_id, fileId]);
  // Review M2: a segmentation that exists only in this browser is not in the 3D view — said so.
  const lesionUnsaved = !!currentSegmentation?.segmentation_id?.startsWith('local-');

  const zoneMapNiftiUrl = useMemo(() => {
    if (!zoneMapSegId || zoneMapSegId.startsWith('local-')) return null;
    return `${API_BASE_URL}/api/v1/segmentation/${zoneMapSegId}/nifti`;
  }, [zoneMapSegId]);

  // Callback ref setter for multiplanar canvases
  const setMpCanvasRef = useCallback((index: number) => (el: HTMLCanvasElement | null) => {
    mpCanvasRefs.current[index] = el;
  }, []);

  const handlePanelOpacity = useCallback((index: number, value: number) => {
    const nv = mpNvRefs.current[index];
    if (nv && nv.volumes.length > 0) {
      nv.setOpacity(0, value);
    }
    setPanelOpacity((prev) => { const next = [...prev]; next[index] = value; return next; });
  }, []);

  const handlePanelZoom = useCallback((index: number, delta: number) => {
    const nv = mpNvRefs.current[index];
    if (!nv) return;
    setPanelZoom((prev) => {
      const next = [...prev];
      next[index] = Math.max(0.5, Math.min(4, prev[index] + delta));
      if (index === 0) {
        nv.setScale(next[index]);
      } else {
        const pan = nv.scene.pan2Dxyzmm;
        nv.setPan2Dxyzmm([pan[0], pan[1], pan[2], next[index]]);
      }
      return next;
    });
  }, []);

  // Track container size
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const updateSize = () => {
      const w = container.clientWidth;
      const h = container.clientHeight;
      if (w > 0 && h > 0) setContainerSize({ width: w, height: h });
    };
    updateSize();
    const ro = new ResizeObserver(updateSize);
    ro.observe(container);
    return () => ro.disconnect();
  }, []);

  // ─── EFFECT 1: Download NIfTI data ───
  useEffect(() => {
    if (!niftiUrl) return;
    let cancelled = false;

    const download = async () => {
      setIsLoading(true);
      setError(null);
      setNiftiBuffer(null);
      setLoadProgress(0);
      setLoadedMB(0);
      setTotalMB(0);

      try {
        const headers = getAuthHeaders();
        const buffer = await fetchWithProgress(niftiUrl, headers, (pct, loaded, total) => {
          if (cancelled) return;
          setLoadProgress(pct);
          setLoadedMB(loaded);
          setTotalMB(total);
        });
        if (cancelled) return;
        setNiftiBuffer(buffer);
        setLoadProgress(100);
        setIsLoading(false);
      } catch (err) {
        if (cancelled) return;
        console.error('[3D] Download failed:', err);
        setError(err instanceof Error ? err.message : 'Download failed');
        setIsLoading(false);
      }
    };

    download();
    return () => { cancelled = true; };
  }, [niftiUrl]);

  // ─── EFFECT 1b: Download segmentation NIfTI ───
  useEffect(() => {
    // Re-review R1: the previous mask goes as soon as the request changes — never drawn under the new name.
    setSegBuffer(null);
    markLoad('lesion', false);
    if (!segNiftiUrl) return;
    let cancelled = false;
    const download = async () => {
      try {
        const headers = getAuthHeaders();
        const buffer = await fetchWithProgress(segNiftiUrl, headers, () => {});
        if (!cancelled) setSegBuffer(buffer);
      } catch (err) {
        console.error('[3D] Seg download failed:', err);
        if (!cancelled) markLoad('lesion', true);
      }
    };
    download();
    return () => { cancelled = true; };
  }, [segNiftiUrl]);

  // ─── EFFECT 1c: Download zone map NIfTI ───
  useEffect(() => {
    if (!zoneMapNiftiUrl) { setZoneMapBuffer(null); return; }
    let cancelled = false;
    fetchWithProgress(zoneMapNiftiUrl, getAuthHeaders(), () => {})
      .then(buffer => { if (!cancelled) setZoneMapBuffer(buffer); })
      .catch(err => console.error('[3D] Zone map download failed:', err));
    return () => { cancelled = true; };
  }, [zoneMapNiftiUrl]);

  // ─── EFFECT 1d: Download longitudinal TP1 NIfTI (normalized orientation) ───
  useEffect(() => {
    setLongTp1Buffer(null);   // re-review R1
    markLoad('visit1', false);
    if (!longTp1SegId || longTp1SegId.startsWith('local-')) return;
    let cancelled = false;
    const url = `${API_BASE_URL}${segmentationNiftiPath(longTp1SegId, fileId)}`; // review M1
    fetchWithProgress(url, getAuthHeaders(), () => {})
      .then(buffer => { if (!cancelled) setLongTp1Buffer(buffer); })
      .catch(err => { console.error('[3D] Long TP1 download failed:', err); if (!cancelled) markLoad('visit1', true); });
    return () => { cancelled = true; };
  }, [longTp1SegId, fileId]);

  // ─── EFFECT 1e: Download longitudinal TP2 NIfTI (aligned to current MRI) ───
  useEffect(() => {
    setLongTp2Buffer(null);   // re-review R1
    markLoad('visit2', false);
    if (!longTp2SegId || longTp2SegId.startsWith('local-')) return;
    let cancelled = false;
    // Review M1: ref_file_id realigns TP2 only when it lies on the current MRI's grid (no registration).
    const url = `${API_BASE_URL}${segmentationNiftiPath(longTp2SegId, fileId)}`;
    fetchWithProgress(url, getAuthHeaders(), () => {})
      .then(buffer => { if (!cancelled) setLongTp2Buffer(buffer); })
      .catch(err => { console.error('[3D] Long TP2 download failed:', err); if (!cancelled) markLoad('visit2', true); });
    return () => { cancelled = true; };
  }, [longTp2SegId, fileId]);

  // RC-162: one key per load of the niivue views — each load gets a FRESH canvas (and GL context), as NiivueViewer2D.
  const loadKeyRef = useRef(0);
  const loadKey = useMemo(() => { loadKeyRef.current += 1; return loadKeyRef.current; },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [render3DMode, niftiBuffer, segBuffer, zoneMapBuffer, longTp1Buffer, longTp2Buffer, longitudinalVisible,
      containerSize.width, lesionLabelCm]);

  // ─── EFFECT 2: Volume mode — single NiiVue instance ───
  // RC-162 (PRB-037 item 10): every load runs on its OWN canvas (keyed by `volumeLoadKey`, as NiivueViewer2D) and its
  // instance is torn down (`cleanup`) when the load is replaced or the view unmounts; a load that was replaced while
  // it awaited stops at the next step and tears down what it created. Before, instances piled up on one canvas and an
  // old load could finish over a newer one (the previous volume or mask drawn under the new names).
  useEffect(() => {
    if (render3DMode !== 'volume' || !niftiBuffer || !volumeCanvasRef.current || containerSize.width === 0) return;

    const blobUrls: string[] = [];
    const notDrawn: Partial<Record<Mask3D, Mask3DProblem>> = {};
    let cancelled = false;
    let created: Niivue | null = null;

    const init = async () => {
      try {
        const nv = createNvInstance(SLICE_TYPE.RENDER);
        created = nv;
        await nv.attachToCanvas(volumeCanvasRef.current!);
        if (cancelled) return;
        volumeNvRef.current = nv;

        const mainUrl = URL.createObjectURL(new Blob([niftiBuffer]));
        blobUrls.push(mainUrl);
        // PRB-005: explicit NIfTI name — niivue cannot read a file type from a blob URL on a
        // host name without a dot (localhost, an intranet server name).
        await nv.loadVolumes([{ url: mainUrl, name: niftiNameFor(niftiBuffer, 'image'), colormap: colormap3D, opacity: 1 }]);
        if (cancelled) return;
        nv.setRenderAzimuthElevation(0, 15);

        // Load segmentation overlay if available (review M1: only with known voxel order and position;
        // m6: in its label colours; PRB-006: never the MRI window its header may carry).
        if (segBuffer) {
          const seg = await loadMask3D(segBuffer, 'mask', { opacity: 0.5, ...lesionMaskDisplay(nv, lesionLabelCm) }, nv);
          if (cancelled) return;
          if (seg.vol) nv.addVolume(seg.vol); else notDrawn.lesion = seg.problem;
        }

        // Load zone map overlay if buffer available
        if (zoneMapBuffer) {
          registerZoneMapColormap(nv);
          const zmUrl = URL.createObjectURL(new Blob([zoneMapBuffer]));
          blobUrls.push(zmUrl);
          const zmVol = await NVImage.loadFromUrl({
            url: zmUrl,
            name: niftiNameFor(zoneMapBuffer, 'zones'),
            colormap: 'magnims_zones',
            cal_min: 0,
            cal_max: 4,
            opacity: zoneMapVisible ? zoneMapOpacity : 0,
          });
          if (cancelled) return;
          nv.addVolume(zmVol);
        }

        // Load longitudinal TP1 overlay (blue). NOTE: niivue composites by each volume's
        // own affine — there is NO spatial registration between TP1 and TP2, so overlap is
        // NOT verified alignment (Class C: treat any apparent change as a candidate).
        if (longTp1Buffer && longitudinalVisible) {
          const tp1 = await loadMask3D(longTp1Buffer, 'visit1', { colormap: 'blue', opacity: 0.5, ...LABEL_MASK_DISPLAY_RANGE }, nv);
          if (cancelled) return;
          if (tp1.vol) nv.addVolume(tp1.vol); else notDrawn.visit1 = tp1.problem;
        }

        // Load longitudinal TP2 overlay (red; review m2: was "hot", whose top at range 0..1 is white).
        // NO TP2->TP1 registration is performed: ref_file_id realigns TP2 only when it already lies on
        // the current MRI's grid; niivue only affine-composites. Change is a candidate.
        if (longTp2Buffer && longitudinalVisible) {
          const tp2 = await loadMask3D(longTp2Buffer, 'visit2', { colormap: 'red', opacity: 0.5, ...LABEL_MASK_DISPLAY_RANGE }, nv);
          if (cancelled) return;
          if (tp2.vol) nv.addVolume(tp2.vol); else notDrawn.visit2 = tp2.problem;
        }
        if (cancelled) return;
        setMasksNotDrawn(notDrawn);

        // Clip overlays along with MRI only when zone map is loaded
        // Only clip zone map with brain; longitudinal overlays stay visible through clip plane
        nv.backgroundMasksOverlays = (zoneMapBuffer && !longTp1Buffer) ? 1 : 0;

        setVolumeReady(true);
      } catch (err) {
        if (cancelled) return;
        console.error('[3D] Volume init failed:', err);
        setError(err instanceof Error ? err.message : 'Volume init failed');
      }
    };

    init();

    return () => {
      cancelled = true;
      // RC-162: niivue's own teardown (listeners, observers, animation frame) of the instance this load created
      (created as Niivue | null)?.cleanup?.();
      if (volumeNvRef.current === created) volumeNvRef.current = null;
      bboxMeshUrlRef.current = null;
      setVolumeReady(false);
      setMasksNotDrawn({});
      blobUrls.forEach(url => URL.revokeObjectURL(url));
    };
  }, [render3DMode, niftiBuffer, segBuffer, zoneMapBuffer, longTp1Buffer, longTp2Buffer, longitudinalVisible, containerSize.width, lesionLabelCm]);

  // ─── EFFECT 3: Multiplanar mode — 4 NiiVue instances with sync ───
  useEffect(() => {
    if (render3DMode !== 'multiplanar' || !niftiBuffer || containerSize.width === 0) return;

    // Wait for all 4 canvases to be mounted
    const canvases = mpCanvasRefs.current;
    if (!canvases[0] || !canvases[1] || !canvases[2] || !canvases[3]) return;

    const blobUrls: string[] = [];
    const notDrawn: Partial<Record<Mask3D, Mask3DProblem>> = {};
    let cancelled = false;
    const createdMp: Niivue[] = [];   // RC-162: every instance this load created, torn down with it

    const init = async () => {
      try {
        const nvInstances: Niivue[] = [];

        // Create 4 NiiVue instances
        for (let i = 0; i < 4; i++) {
          if (cancelled) return;
          const nv = createNvInstance(PANEL_CONFIG[i].sliceType);
          createdMp.push(nv);
          await nv.attachToCanvas(canvases[i]!);
          if (cancelled) return;
          mpNvRefs.current[i] = nv;
          nvInstances.push(nv);
        }

        // Load volume into all 4 from blob URLs
        for (let i = 0; i < 4; i++) {
          const url = URL.createObjectURL(new Blob([niftiBuffer]));
          blobUrls.push(url);
          await nvInstances[i].loadVolumes([{ url, name: niftiNameFor(niftiBuffer, 'image'), colormap: colormap3D, opacity: 1 }]); // PRB-005
          if (cancelled) return;

          // Load segmentation overlay (review M1 / m6, PRB-006 — as in volume mode)
          if (segBuffer) {
            const seg = await loadMask3D(segBuffer, 'mask', {
              opacity: i === 0 ? 0.5 : 0.3, ...lesionMaskDisplay(nvInstances[i], lesionLabelCm),
            }, nvInstances[i]);
            if (cancelled) return;
            if (seg.vol) nvInstances[i].addVolume(seg.vol); else notDrawn.lesion = seg.problem;
          }

          // Load zone map overlay (opacity 0 if hidden; Effect 10 handles reactively)
          if (zoneMapBuffer) {
            registerZoneMapColormap(nvInstances[i]);
            const zmUrl = URL.createObjectURL(new Blob([zoneMapBuffer]));
            blobUrls.push(zmUrl);
            const initOpacity = zoneMapVisible ? zoneMapOpacity : 0;
            const zmVol = await NVImage.loadFromUrl({
              url: zmUrl,
              name: niftiNameFor(zoneMapBuffer, 'zones'),
              colormap: 'magnims_zones',
              cal_min: 0,
              cal_max: 4,
              opacity: i === 0 ? initOpacity : initOpacity * 0.7,
            });
            if (cancelled) return;
            nvInstances[i].addVolume(zmVol);
          }

          // Load longitudinal TP1 overlay (blue)
          if (longTp1Buffer && longitudinalVisible) {
            const tp1 = await loadMask3D(longTp1Buffer, 'visit1', {
              colormap: 'blue', opacity: i === 0 ? 0.5 : 0.3, ...LABEL_MASK_DISPLAY_RANGE,
            }, nvInstances[i]);
            if (cancelled) return;
            if (tp1.vol) nvInstances[i].addVolume(tp1.vol); else notDrawn.visit1 = tp1.problem;
          }

          // Load longitudinal TP2 overlay (red; review m2: was "hot", white at range 0..1). The backend
          // realigns it via ref_file_id only when it lies on the current MRI's grid (no registration).
          if (longTp2Buffer && longitudinalVisible) {
            const tp2 = await loadMask3D(longTp2Buffer, 'visit2', {
              colormap: 'red', opacity: i === 0 ? 0.5 : 0.3, ...LABEL_MASK_DISPLAY_RANGE,
            }, nvInstances[i]);
            if (cancelled) return;
            if (tp2.vol) nvInstances[i].addVolume(tp2.vol); else notDrawn.visit2 = tp2.problem;
          }
        }

        if (cancelled) return;
        setMasksNotDrawn(notDrawn);

        // Clip overlays along with MRI when clip plane is active
        for (const nvInst of nvInstances) {
          nvInst.backgroundMasksOverlays = (zoneMapBuffer && !longTp1Buffer) ? 1 : 0;
        }

        // Set 3D panel view angle
        nvInstances[0].setRenderAzimuthElevation(0, 15);

        // Bidirectional sync: each instance broadcasts to all others
        for (let i = 0; i < 4; i++) {
          const others = nvInstances.filter((_, j) => j !== i);
          nvInstances[i].broadcastTo(others, { '2d': true, '3d': true });
        }

        if (cancelled) return;
        setMpReady(true);
      } catch (err) {
        if (cancelled) return;
        console.error('[3D] Multiplanar init failed:', err);
        setError(err instanceof Error ? err.message : 'Multiplanar init failed');
      }
    };

    // Small delay to ensure canvases have dimensions after mount
    const timer = setTimeout(init, 50);

    return () => {
      cancelled = true;
      clearTimeout(timer);
      createdMp.forEach((nv) => nv.cleanup?.());   // RC-162
      bboxMeshUrlRef.current = null;
      mpNvRefs.current = [null, null, null, null];
      setMpReady(false);
      setMasksNotDrawn({});
      blobUrls.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [render3DMode, niftiBuffer, segBuffer, zoneMapBuffer, longTp1Buffer, longTp2Buffer, longitudinalVisible, containerSize.width, lesionLabelCm]);

  // ─── EFFECT 4: Update colormap ───
  useEffect(() => {
    if (render3DMode === 'volume' && volumeReady && volumeNvRef.current) {
      const nv = volumeNvRef.current;
      if (nv.volumes.length > 0) {
        nv.volumes[0].colormap = colormap3D;
        nv.updateGLVolume();
      }
    } else if (render3DMode === 'multiplanar' && mpReady) {
      mpNvRefs.current.forEach((nv) => {
        if (nv && nv.volumes.length > 0) {
          nv.volumes[0].colormap = colormap3D;
          nv.updateGLVolume();
        }
      });
    }
  }, [colormap3D, volumeReady, mpReady, render3DMode]);

  // ─── EFFECT 5: Update clip plane + sync crosshair to clip position ───
  useEffect(() => {
    // Get ALL active NiiVue instances (volume mode: 1, multiplanar: up to 4)
    const nvInstances: Niivue[] = render3DMode === 'volume'
      ? (volumeNvRef.current ? [volumeNvRef.current] : [])
      : mpNvRefs.current.filter((nv): nv is Niivue => nv !== null);
    const ready = render3DMode === 'volume' ? volumeReady : mpReady;

    if (nvInstances.length === 0 || !ready) return;

    if (clipPlaneEnabled) {
      const depthByAxis: Record<string, number> = {
        axial:    clipPlanePosition - 0.5,
        coronal:  0.5 - clipPlanePosition,
        sagittal: 0.5 - clipPlanePosition,
      };
      const depth = depthByAxis[clipPlaneAxis];
      const axisAngles: Record<string, number[]> = {
        axial:    [depth, 0, 90],
        coronal:  [depth, 0, 0],
        sagittal: [depth, 270, 0],
      };
      const clipParams = axisAngles[clipPlaneAxis];

      // Apply to ALL NiiVue instances (not just the 3D panel)
      for (const nv of nvInstances) {
        nv.setClipPlane(clipParams);
      }

      // Sync crosshair in multiplanar
      if (render3DMode === 'multiplanar') {
        const axisIndex = { axial: 2, coronal: 1, sagittal: 0 }[clipPlaneAxis];
        for (const nv of nvInstances) {
          if (nv.volumes.length > 0) {
            nv.scene.crosshairPos[axisIndex] = clipPlanePosition;
            nv.drawScene();
          }
        }
      }
    } else {
      for (const nv of nvInstances) {
        nv.setClipPlane([2, 0, 0]);
      }
      // Clip plane disabled
    }
  }, [clipPlaneEnabled, clipPlanePosition, clipPlaneAxis, volumeReady, mpReady, render3DMode]);

  // ─── EFFECT 6: Mouse wheel on 3D canvas → move clip plane ───
  useEffect(() => {
    if (!clipPlaneEnabled) return;
    const canvas = render3DMode === 'volume' ? volumeCanvasRef.current : mpCanvasRefs.current[0];
    const ready = render3DMode === 'volume' ? volumeReady : mpReady;
    if (!canvas || !ready) return;

    const handleWheel = (e: WheelEvent) => {
      e.preventDefault();
      const delta = e.deltaY > 0 ? 0.02 : -0.02;
      const store = useViewerStore.getState();
      const newPos = Math.max(0, Math.min(1, store.clipPlanePosition + delta));
      store.setClipPlane(true, newPos);
    };

    canvas.addEventListener('wheel', handleWheel, { passive: false });
    return () => canvas.removeEventListener('wheel', handleWheel);
  }, [clipPlaneEnabled, render3DMode, volumeReady, mpReady]);

  // ─── EFFECT 7: Navigate crosshair to selected lesion centroid ───
  useEffect(() => {
    if (!selectedLesion) return;
    const nv = render3DMode === 'volume' ? volumeNvRef.current : mpNvRefs.current[0];
    const ready = render3DMode === 'volume' ? volumeReady : mpReady;
    if (!nv || !ready || nv.volumes.length === 0) return;

    // RC-037: the centroid is (z, y, x) on the (k, a0, a1) mask -> NIfTI voxel (y, x, z).
    const [i, j, k] = lesionVoxelToNifti(
      selectedLesion.centroid.z, selectedLesion.centroid.y, selectedLesion.centroid.x,
    );
    const vol = nv.volumes[0];
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const va = vol as any;
    const dims = vol.dims;
    const affine: number[][] | undefined = va.hdr?.affine;

    // Convert file voxel coords → mm via affine, then mm → frac via NiiVue
    let frac: [number, number, number];
    if (affine) {
      const mm: [number, number, number] = [
        affine[0][0] * i + affine[0][1] * j + affine[0][2] * k + affine[0][3],
        affine[1][0] * i + affine[1][1] * j + affine[1][2] * k + affine[1][3],
        affine[2][0] * i + affine[2][1] * j + affine[2][2] * k + affine[2][3],
      ];
      frac = nv.mm2frac(mm, 0) as [number, number, number];
    } else if (dims && dims.length >= 4) {
      frac = [
        i / Math.max(1, dims[1] - 1),
        j / Math.max(1, dims[2] - 1),
        k / Math.max(1, dims[3] - 1),
      ];
    } else {
      return;
    }

    const setCrosshair = (nvInst: Niivue | null) => {
      if (!nvInst || nvInst.volumes.length === 0) return;
      nvInst.scene.crosshairPos = [...frac] as [number, number, number];
      nvInst.drawScene();
    };

    if (render3DMode === 'volume') {
      setCrosshair(nv);
    } else {
      mpNvRefs.current.forEach(setCrosshair);
    }
  }, [selectedLesion, render3DMode, volumeReady, mpReady]);

  // ─── EFFECT 8: Navigate crosshair from slice index (LongitudinalCompare, ComparisonMetrics) ───
  useEffect(() => {
    // Only react when no selectedLesion — selectedLesion takes priority via Effect 8
    if (selectedLesion) return;
    const nv = render3DMode === 'volume' ? volumeNvRef.current : mpNvRefs.current[0];
    const ready = render3DMode === 'volume' ? volumeReady : mpReady;
    if (!nv || !ready || nv.volumes.length === 0) return;

    // Review M3: storage slice k through voxel → scanner mm → niivue (was index / (depth − 1) on the
    // axial axis: off by up to half a slice, and the wrong axis for a sagittally or coronally stored volume).
    const target = crosshairForStorageSlice(nv, currentSliceIndex);
    if (!target) return;

    const updateCrosshair = (nvInst: Niivue | null) => {
      if (!nvInst || nvInst.volumes.length === 0) return;
      nvInst.scene.crosshairPos[target.axis] = target.frac;
      nvInst.drawScene();
    };

    if (render3DMode === 'volume') {
      updateCrosshair(nv);
    } else {
      mpNvRefs.current.forEach(updateCrosshair);
    }
  }, [currentSliceIndex, selectedLesion, render3DMode, volumeReady, mpReady]);

  // ─── EFFECT 9: 3D bounding box mesh for selected lesion ───
  useEffect(() => {
    const ready = render3DMode === 'volume' ? volumeReady : mpReady;

    // Collect all active NiiVue instances
    const getNvInstances = (): Niivue[] => {
      if (render3DMode === 'volume') {
        return volumeNvRef.current ? [volumeNvRef.current] : [];
      }
      return mpNvRefs.current.filter((nv): nv is Niivue => nv !== null);
    };

    // Remove previous bounding box mesh from all instances
    if (bboxMeshUrlRef.current) {
      for (const nv of getNvInstances()) {
        try { nv.removeMeshByUrl(bboxMeshUrlRef.current); } catch { /* already removed */ }
        nv.opts.meshXRay = 0;
        nv.opts.meshThicknessOn2D = Infinity;
        nv.drawScene();
      }
      bboxMeshUrlRef.current = null;
    }

    if (!selectedLesion || !ready) return;

    const nvInstances = getNvInstances();
    if (nvInstances.length === 0 || nvInstances[0].volumes.length === 0) return;

    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const affine: number[][] | undefined = (nvInstances[0].volumes[0] as any).hdr?.affine;
    if (!affine) return;

    const mz3 = createBoundingBoxMZ3(selectedLesion.bounding_box, affine, 0.3);
    const meshUrl = `bbox-${selectedLesion.id}.mz3`;

    // Set rendering options BEFORE adding mesh so first drawScene uses them
    for (const nv of nvInstances) {
      nv.opts.meshXRay = 0.5;
      nv.opts.meshThicknessOn2D = 500; // large slab to project full bbox outline on 2D slices
    }

    // Add mesh to all NiiVue instances (3D + slice panels), each gets its own buffer copy
    const loadPromises = nvInstances.map(nv =>
      nv.addMeshFromUrl({
        url: meshUrl,
        buffer: mz3.slice(0),
        rgba255: [255, 215, 0, 255],
        opacity: 0.8,
      }).catch(err => console.error('[3D] bbox mesh error:', err))
    );

    Promise.all(loadPromises).then(() => {
      bboxMeshUrlRef.current = meshUrl;
    });

    return () => {
      if (bboxMeshUrlRef.current) {
        for (const nv of getNvInstances()) {
          try { nv.removeMeshByUrl(bboxMeshUrlRef.current); } catch { /* already removed */ }
          nv.opts.meshXRay = 0;
          nv.opts.meshThicknessOn2D = Infinity;
        }
        bboxMeshUrlRef.current = null;
      }
    };
  }, [selectedLesion, render3DMode, volumeReady, mpReady]);

  // ─── EFFECT 10: Reactive zone map visibility/opacity ───
  useEffect(() => {
    const ready = render3DMode === 'volume' ? volumeReady : mpReady;
    if (!ready || !zoneMapBuffer) return;

    const nvInstances = render3DMode === 'volume'
      ? (volumeNvRef.current ? [volumeNvRef.current] : [])
      : mpNvRefs.current.filter((nv): nv is Niivue => nv !== null);

    for (const nv of nvInstances) {
      // Toggle clip-plane masking: overlays clip with MRI only when zone map is visible
      nv.backgroundMasksOverlays = zoneMapVisible ? 1 : 0;

      // Find the zone map volume (uses magnims_zones colormap)
      for (let idx = 1; idx < nv.volumes.length; idx++) {
        if (nv.volumes[idx].colormap !== 'magnims_zones') continue;
        nv.setOpacity(idx, zoneMapVisible ? zoneMapOpacity : 0);
        break;
      }
      nv.drawScene();
    }
  }, [zoneMapVisible, zoneMapOpacity, render3DMode, volumeReady, mpReady, zoneMapBuffer]);

  // ─── Early returns for missing data ───
  if (!currentSeries) {
    return (
      <div className="flex items-center justify-center h-full bg-black">
        <div className="text-center text-gray-400">
          <Box className="w-16 h-16 mx-auto mb-4 opacity-50" />
          <p>{t('viewer.selectImageFor3D', 'Select an image for 3D viewing')}</p>
        </div>
      </div>
    );
  }

  if (!fileId) {
    return (
      <div className="flex items-center justify-center h-full bg-black">
        <div className="text-center text-gray-400">
          <AlertCircle className="w-16 h-16 mx-auto mb-4 opacity-50" />
          <p>{t('viewer.noFileId', 'No file available for 3D rendering')}</p>
        </div>
      </div>
    );
  }

  const isReady = render3DMode === 'volume' ? volumeReady : mpReady;
  // Review M1/M2, re-review R1: every mask the 3D view does not draw is named, with the reason.
  const loadFailures: Partial<Record<Mask3D, Mask3DProblem>> = {};
  if (maskLoadFailed.lesion) loadFailures.lesion = 'load';
  if (longitudinalVisible && maskLoadFailed.visit1) loadFailures.visit1 = 'load';
  if (longitudinalVisible && maskLoadFailed.visit2) loadFailures.visit2 = 'load';
  const notDrawnList = (Object.entries({ ...masksNotDrawn, ...loadFailures, ...(lesionUnsaved ? { lesion: 'unsaved' } : {}) }) as Array<[Mask3D, Mask3DProblem]>)
    .filter(([, why]) => !!why);
  const showUnsavedEdits = unsavedEdits && !!segNiftiUrl && !notDrawnList.some(([mask]) => mask === 'lesion');

  return (
    <div className="relative h-full bg-black">
      {/* RC-016 + RC-023 (CAPA-010): patient identity, orientation state and the standing
          laterality caveat on the 3D viewport too — rendered first and unconditionally. */}
      <ViewportSafetyOverlay
        patientName={patientName}
        patientMRN={patientMRN}
        studyDescription={studyDescription}
        anatomicalOrientation={currentSeries?.metadata?.anatomical_orientation}
      />
      {/* Class C: the TP1/TP2 overlays are composited by niivue's per-volume affine with
          NO spatial registration — apparent overlap/change is a candidate, not a finding. */}
      {longitudinalVisible && (longTp1Buffer || longTp2Buffer) && (
        <div className="pointer-events-none absolute left-1/2 top-2 z-20 -translate-x-1/2 rounded border border-amber-500/50 bg-amber-900/80 px-2 py-0.5 text-[10px] text-amber-100">
          {t('longitudinal.overlayCaveat', 'TP1/TP2 overlay — NOT spatially registered; apparent change is a candidate.')}
        </div>
      )}
      {(notDrawnList.length > 0 || showUnsavedEdits) && (
        // Bottom centre, above the standing laterality caveat (two lines in a narrow view) — clear of the identity
        // block and the orientation banner; measured in a real browser (NiivueViewer2D.prb004.layout.test.tsx).
        <div className="pointer-events-none absolute bottom-14 left-1/2 z-20 flex max-w-md -translate-x-1/2 flex-col gap-1">
          {notDrawnList.length > 0 && (
            <div
              data-testid="niivue-3d-mask-not-shown"
              role="status"
              className="rounded border border-amber-600/60 bg-amber-950/85 px-2 py-1 text-[11px] text-amber-100"
            >
              {t('viewer.mask3dNotShown', 'Not drawn in 3D')}
              {': '}
              {notDrawnList.map(([mask, why], n) => (
                <span key={mask}>
                  {n > 0 && '; '}
                  {t(...MASK_3D_NAME[mask])} — {t(...MASK_3D_REASON[why])}
                </span>
              ))}
              {'.'}
            </div>
          )}
          {showUnsavedEdits && (
            <div
              data-testid="niivue-3d-unsaved-edits"
              role="status"
              className="rounded border border-amber-600/60 bg-amber-950/85 px-2 py-1 text-[11px] text-amber-100"
            >
              {t('viewer.mask3dUnsavedEdits', 'Unsaved edits are not shown in 3D: it draws the last saved segmentation.')}
            </div>
          )}
        </div>
      )}
      <div ref={containerRef} className="absolute inset-0">
        {/* Volume mode: single canvas */}
        {render3DMode === 'volume' && (
          <div className="relative w-full h-full group/vol">
            <canvas
              key={`volume-${loadKey}`}
              data-testid="volume-canvas"
              ref={volumeCanvasRef}
              width={containerSize.width}
              height={containerSize.height}
              style={{ width: '100%', height: '100%', display: 'block' }}
            />
            {volumeReady && (
              <div className="absolute bottom-3 left-3 flex items-center gap-2 px-2 py-1 bg-black/60 rounded-lg opacity-0 group-hover/vol:opacity-100 transition-opacity z-10">
                <Eye className="w-3.5 h-3.5 text-gray-400 shrink-0" />
                <input
                  type="range"
                  min="0"
                  max="1"
                  step="0.05"
                  value={panelOpacity[0]}
                  onChange={(e) => {
                    const val = parseFloat(e.target.value);
                    const nv = volumeNvRef.current;
                    if (nv && nv.volumes.length > 0) nv.setOpacity(0, val);
                    setPanelOpacity((prev) => { const next = [...prev]; next[0] = val; return next; });
                  }}
                  className="w-20 h-1 accent-blue-500 cursor-pointer"
                  title={`Opacity ${Math.round(panelOpacity[0] * 100)}%`}
                />
                <span className="text-[10px] text-gray-400 w-8 text-right">{Math.round(panelOpacity[0] * 100)}%</span>
              </div>
            )}
          </div>
        )}

        {/* Multiplanar mode: 2x2 grid */}
        {render3DMode === 'multiplanar' && (
          <div className="grid grid-cols-2 grid-rows-2 w-full h-full gap-px bg-gray-800">
            {PANEL_CONFIG.map((panel, i) => (
              <div key={panel.key} className="relative bg-black overflow-hidden group/panel">
                <canvas
                  key={`mp-${i}-${loadKey}`}
                  ref={setMpCanvasRef(i)}
                  width={Math.floor(containerSize.width / 2)}
                  height={Math.floor(containerSize.height / 2)}
                  style={{ width: '100%', height: '100%', display: 'block' }}
                />
                {/* Panel label */}
                <div className="absolute top-1 left-2 text-[10px] font-bold text-gray-400 pointer-events-none uppercase tracking-wider">
                  {panel.label}
                </div>
                {/* Per-panel controls */}
                {mpReady && (
                  <div className="absolute bottom-0 left-0 right-0 flex items-center gap-2 px-2 py-1 bg-black/60 opacity-0 group-hover/panel:opacity-100 transition-opacity z-10">
                    <Eye className="w-3 h-3 text-gray-400 shrink-0" />
                    <input
                      type="range"
                      min="0"
                      max="1"
                      step="0.05"
                      value={panelOpacity[i]}
                      onChange={(e) => handlePanelOpacity(i, parseFloat(e.target.value))}
                      className="w-16 h-1 accent-blue-500 cursor-pointer"
                      title={`Opacity ${Math.round(panelOpacity[i] * 100)}%`}
                    />
                    <span className="text-[9px] text-gray-400 w-7 text-right">{Math.round(panelOpacity[i] * 100)}%</span>
                    <div className="ml-auto flex items-center gap-1">
                      <button
                        onClick={() => handlePanelZoom(i, -0.25)}
                        className="p-0.5 text-gray-400 hover:text-white rounded hover:bg-white/10"
                        title="Zoom out"
                      >
                        <ZoomOut className="w-3 h-3" />
                      </button>
                      <span className="text-[9px] text-gray-400 w-8 text-center">{Math.round(panelZoom[i] * 100)}%</span>
                      <button
                        onClick={() => handlePanelZoom(i, 0.25)}
                        className="p-0.5 text-gray-400 hover:text-white rounded hover:bg-white/10"
                        title="Zoom in"
                      >
                        <ZoomIn className="w-3 h-3" />
                      </button>
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Loading overlay */}
      {isLoading && (
        <div className="absolute inset-0 flex items-center justify-center bg-black/80 z-10">
          <div className="flex flex-col items-center gap-4 w-72">
            <Loader2 className="w-10 h-10 text-blue-500 animate-spin" />
            <p className="text-white text-sm font-medium">
              {t('viewer.loading3D', 'Loading 3D volume...')}
            </p>
            <div className="w-full">
              <div className="w-full h-2.5 bg-gray-700 rounded-full overflow-hidden">
                {loadProgress >= 0 ? (
                  <div
                    className="h-full bg-blue-500 rounded-full transition-all duration-200"
                    style={{ width: `${loadProgress}%` }}
                  />
                ) : (
                  <div className="h-full bg-blue-500 rounded-full animate-pulse w-full opacity-40" />
                )}
              </div>
              <div className="flex justify-between mt-1.5">
                <span className="text-gray-400 text-xs">
                  {loadProgress >= 0 ? `${loadProgress}%` : t('viewer.downloading', 'Downloading...')}
                </span>
                {totalMB > 0 && (
                  <span className="text-gray-400 text-xs">
                    {loadedMB.toFixed(1)} / {totalMB.toFixed(1)} MB
                  </span>
                )}
              </div>
            </div>
            <p className="text-gray-500 text-xs text-center">
              {loadProgress === 100
                ? t('viewer.rendering3D', 'Initializing WebGL renderer...')
                : t('viewer.loading3DDesc', 'Downloading NIfTI file for WebGL rendering')}
            </p>
          </div>
        </div>
      )}

      {/* Error overlay */}
      {error && (
        <div className="absolute inset-0 flex items-center justify-center bg-black/80 z-10">
          <div className="text-center p-6 max-w-sm">
            <AlertCircle className="w-12 h-12 text-red-500 mx-auto mb-3" />
            <p className="text-red-400 font-medium">{t('viewer.error3D', '3D rendering failed')}</p>
            <p className="text-gray-400 text-sm mt-2 break-words">{error}</p>
          </div>
        </div>
      )}

      {/* Instructions (volume mode only) */}
      {isReady && !isLoading && render3DMode === 'volume' && (
        <div className="absolute bottom-3 left-3 bg-black/60 backdrop-blur-sm rounded-lg px-3 py-2 text-[10px] text-gray-400 space-y-0.5 z-10 pointer-events-none">
          <div>{t('viewer.3d.dragRotate', 'Left-click drag: Rotate')}</div>
          <div>{t('viewer.3d.scrollZoom', 'Scroll: Zoom')}</div>
          <div>{t('viewer.3d.rightPan', 'Right-click drag: Pan')}</div>
        </div>
      )}
    </div>
  );
}

export { COLORMAPS_3D };
