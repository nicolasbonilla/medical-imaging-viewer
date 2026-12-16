/**
 * PRB-037, on the real viewer page:
 *  RC-157 (REQ-SAFE-078; items 1, 2): changing the image or the panel layout, or opening / closing a segmentation, while
 *         the open segmentation has unsaved work asks first; Cancel keeps everything as it was.
 *  RC-159 (REQ-SAFE-079; item 3): a saved segmentation opens on the image it was drawn on (its file_id), not over the
 *         image that happens to be shown.
 * Harness of ViewerApp.prb030.test.tsx, with a second image (T1, shown first).
 */
import { describe, it, expect, vi, beforeAll, afterAll, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, cleanup, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

const fx = vi.hoisted(() => {
  const P = '11111111-1111-4111-8111-111111111111';
  const S = '22222222-2222-4222-8222-222222222222';
  const SE = '33333333-3333-4333-8333-333333333333';
  const file = (name: string) => `patients/${P}/studies/${S}/series/${SE}/${name}`;
  const anyApi = (known: Record<string, unknown>) => new Proxy(known, {
    get: (target, key: string) => (key in target ? target[key] : async () => ({})),
  });
  const BINARY = [{ id: 0, name: 'Background', color: '#000000', opacity: 0, visible: false },
                  { id: 1, name: 'Lesion', color: '#FF0000', opacity: 0.5, visible: true }];
  const MAGNIMS = [{ id: 0, name: 'Background', color: '#000000', opacity: 0, visible: false },
                   { id: 1, name: 'Periventricular', color: '#FF0000', opacity: 0.6, visible: true },
                   { id: 2, name: 'Juxtacortical', color: '#00CC00', opacity: 0.6, visible: true },
                   { id: 3, name: 'Infratentorial', color: '#0066FF', opacity: 0.6, visible: true },
                   { id: 4, name: 'Deep White Matter', color: '#FFD700', opacity: 0.6, visible: true }];
  const seg = (labels: unknown[], analysis: Record<string, unknown> | null) => ({
    segmentation_id: 'seg-1', file_id: file('flair.nii.gz'), total_slices: 3,
    metadata: { file_id: file('flair.nii.gz'), description: 'Expert Rater', created_at: 'T0', modified_at: 'T2',
                labels, analysis_data: analysis },
  });
  return {
    anyApi, P, S, SE,
    USER: { id: 'u1', username: 'dr', email: 'dr@example.org', full_name: 'Dr Test', role: 'RADIOLOGIST' },
    PATIENT: { id: P, full_name: 'Ana Torres', mrn: 'MRN-99120', age: 40, gender: 'female' },
    // RC-159: the T1 is the first image (selected when the study opens); the segmentation was drawn on the FLAIR
    INSTANCES: [{ id: 'i-t1', series_id: SE, gcs_object_name: file('t1.nii.gz'), original_filename: 'sub-01_T1w.nii.gz' },
                { id: 'i-flair', series_id: SE, gcs_object_name: file('flair.nii.gz'), original_filename: 'sub-01_FLAIR.nii.gz' }],
    BINARY, MAGNIMS,
    // the sidebar list fetched BEFORE the classification ...
    STALE: seg(BINARY, null),
    // ... and the server's record AFTER it (labels 1-4 stored with the classified mask)
    FRESH: seg(MAGNIMS, { classification: { method: 'geometric' } }),
    getSegmentation: { fn: null as unknown as (id: string) => Promise<unknown> },
  };
});

vi.mock('@niivue/niivue', async () => (await import('@/test/fakeNiivue')).niivueModule);
vi.mock('framer-motion', async () => {
  const React = await import('react');
  const cache = new Map<string, unknown>();
  const motion = new Proxy({}, {
    get: (_t, tag: string) => {
      if (!cache.has(tag)) {
        cache.set(tag, React.forwardRef((props: Record<string, unknown>, ref) => {
          const { initial: _i, animate: _a, exit: _e, transition: _t2, whileHover: _h, whileTap: _w, layout: _l, ...rest } = props;
          return React.createElement(tag, { ...rest, ref });
        }));
      }
      return cache.get(tag);
    },
  });
  return { motion, AnimatePresence: ({ children }: { children: unknown }) => children };
});
vi.mock('@/contexts/AuthContext', () => ({
  useAuth: () => ({ user: fx.USER, logout: vi.fn(), isAuthenticated: true, isLoading: false }),
}));
vi.mock('@/contexts/ThemeContext', () => ({
  useTheme: () => ({ theme: 'dark', toggleTheme: vi.fn(), setTheme: vi.fn() }),
}));
vi.mock('@/hooks/usePatients', () => ({ usePatient: () => ({ data: fx.PATIENT }) }));
vi.mock('@/api/study', () => ({
  studyAPI: {
    getById: vi.fn(async () => ({ id: fx.S, patient_id: fx.P, study_description: 'Brain MRI', modality: 'MR', study_date: '2026-01-01' })),
    listSeries: vi.fn(async () => [{ id: fx.SE, study_id: fx.S }]),
    listInstances: vi.fn(async () => fx.INSTANCES),
  },
}));
vi.mock('@/api/imaging', () => ({
  imagingAPI: fx.anyApi({
    processImage: vi.fn(async (fileId: string) => ({
      id: fileId, name: fileId, format: 'nifti', total_slices: 3,
      metadata: { rows: 218, columns: 182, slices: 3, pixel_spacing: [1, 1], anatomical_orientation: 'LAS' },
      slices: [0, 1, 2].map((i) => ({ slice_index: i, image_data: 'AAAA', format: 'nifti', width: 182, height: 218 })),
    })),
  }),
}));
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: fx.anyApi({
    listSegmentationsByFileIds: vi.fn(async () => [fx.STALE]),
    listSegmentations: vi.fn(async () => [fx.STALE]),
    getSegmentation: (id: string) => fx.getSegmentation.fn(id),
  }),
}));
vi.mock('./components/ControlPanel', () => ({ default: () => null }));
vi.mock('./components/ViewerControls', () => ({
  default: (p: { segmentationMode: boolean; setSegmentationMode: (v: boolean) => void; setRenderMode: (m: string) => void }) => (
    <div>
      <button onClick={() => p.setSegmentationMode(!p.segmentationMode)}>toggle segmentation mode</button>
      <button onClick={() => p.setRenderMode('niivue')}>render niivue</button>
      <button onClick={() => p.setRenderMode('matplotlib')}>render matplotlib</button>
      <button onClick={() => p.setRenderMode('standard')}>render standard</button>
    </div>
  ),
}));
vi.mock('./components/AIReportPanel', () => ({ AIReportPanel: () => null, default: () => null }));
vi.mock('./components/LesionDashboard', () => ({ LesionDashboard: () => null }));
vi.mock('./components/MAGNIMSZoneMapPanel', () => ({ MAGNIMSZoneMapPanel: () => null }));
vi.mock('./components/ReportViewerModal', () => ({ ReportViewerModal: () => null }));
vi.mock('./components/QuickScreenBadge', () => ({ QuickScreenBadge: () => null }));

import ViewerApp from './ViewerApp';
import { useViewerStore } from '@/store/useViewerStore';
import { useMultiViewerStore } from '@/store/useMultiViewerStore';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { fakeNiivue } from '@/test/fakeNiivue';

const saved: Record<string, PropertyDescriptor | undefined> = {};
beforeAll(() => {
  for (const [key, value] of [['clientWidth', 800], ['clientHeight', 600]] as const) {
    saved[key] = Object.getOwnPropertyDescriptor(HTMLElement.prototype, key);
    Object.defineProperty(HTMLElement.prototype, key, { configurable: true, get: () => value });
  }
  vi.stubGlobal('fetch', vi.fn(async () => ({
    ok: true, headers: { get: () => null }, arrayBuffer: async () => new ArrayBuffer(16), text: async () => '', json: async () => ({}),
  })));
  URL.createObjectURL = vi.fn(() => 'blob:release');
  URL.revokeObjectURL = vi.fn();
});
afterAll(() => {
  for (const key of ['clientWidth', 'clientHeight']) {
    if (saved[key]) Object.defineProperty(HTMLElement.prototype, key, saved[key]!);
  }
  vi.unstubAllGlobals();
});
beforeEach(() => {
  cleanup();
  fakeNiivue.instances.length = 0;
  useViewerStore.setState({ viewMode: '2d', currentSeries: null, render3DMode: 'volume' });
  useMultiViewerStore.getState().reset();
  useSegmentationStore.setState({ selectedLesion: null, currentSegmentation: null, activeSegmentation: null });
  fx.getSegmentation.fn = vi.fn(async () => JSON.parse(JSON.stringify(fx.FRESH)));
});

async function renderViewer() {
  const root = document.createElement('div');
  root.id = 'root';
  document.body.appendChild(root);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/app/viewer?studyId=${fx.S}`]}>
        <ViewerApp />
      </MemoryRouter>
    </QueryClientProvider>,
    { container: root },
  );
  await waitFor(() => expect(useViewerStore.getState().currentSeries).not.toBeNull(), { timeout: 5000 });
  return screen.findByText('Expert Rater', {}, { timeout: 5000 });
}

const flair = `patients/${fx.P}/studies/${fx.S}/series/${fx.SE}/flair.nii.gz`;
const t1 = `patients/${fx.P}/studies/${fx.S}/series/${fx.SE}/t1.nii.gz`;
const shownFile = () => (useViewerStore.getState().currentSeries as { file_id?: string } | null)?.file_id;

async function openSegmentation() {
  const row = await renderViewer();
  await waitFor(() => expect(shownFile()).toBe(t1));
  fireEvent.click(row);
  await waitFor(() => expect(useSegmentationStore.getState().currentSegmentation?.segmentation_id).toBe('seg-1'));
  return row;
}

function unsavedStrokes() {
  act(() => { useSegmentationStore.getState().setHasUnsavedMaskChanges(true); });
}

describe('RC-159: a saved segmentation opens on its own image', () => {
  it('rc159 opening a segmentation drawn on the FLAIR while the T1 is shown switches to the FLAIR', async () => {
    await openSegmentation();
    await waitFor(() => expect(shownFile()).toBe(flair));
  });
});

describe('RC-157: unsaved work is never dropped without asking', () => {
  it('rc157 another image with unsaved strokes: asked; Cancel keeps the image and the segmentation', async () => {
    await openSegmentation();
    await waitFor(() => expect(shownFile()).toBe(flair));
    unsavedStrokes();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    fireEvent.click(screen.getByTitle('sub-01_T1w.nii.gz'));
    expect(confirm).toHaveBeenCalledTimes(1);
    await new Promise((r) => setTimeout(r, 50));
    expect(shownFile()).toBe(flair);
    expect(useSegmentationStore.getState().currentSegmentation?.segmentation_id).toBe('seg-1');
    confirm.mockRestore();
  });

  it('rc157 another panel layout with unsaved strokes: asked; Cancel keeps one panel, OK changes it', async () => {
    await openSegmentation();
    unsavedStrokes();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    fireEvent.click(screen.getByLabelText(/1x2/));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(useMultiViewerStore.getState().layout).toBe('single');
    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByLabelText(/1x2/));
    await waitFor(() => expect(useMultiViewerStore.getState().layout).toBe('1x2'));
    confirm.mockRestore();
  });

  it('rc157 closing the open segmentation with unsaved strokes: asked; Cancel keeps it open', async () => {
    const row = await openSegmentation();
    unsavedStrokes();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    fireEvent.click(row);
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(useSegmentationStore.getState().currentSegmentation?.segmentation_id).toBe('seg-1');
    confirm.mockRestore();
  });

  it('rc157 with nothing unsaved nothing is asked', async () => {
    const row = await openSegmentation();
    act(() => { useSegmentationStore.getState().setHasUnsavedMaskChanges(false); useSegmentationStore.setState({ isDirty: false }); });
    const confirm = vi.spyOn(window, 'confirm');
    fireEvent.click(row);
    await waitFor(() => expect(useSegmentationStore.getState().currentSegmentation).toBeNull());
    expect(confirm).not.toHaveBeenCalled();
    confirm.mockRestore();
  });
});
