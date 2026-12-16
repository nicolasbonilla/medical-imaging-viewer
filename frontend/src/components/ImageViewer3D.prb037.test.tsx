/**
 * PRB-037 RC-162 (REQ-SAFE-082; item 10) — the 3D view releases every niivue instance it created: on a new load (other
 * image, other mode) and when it is unmounted, also when the load was still running. They were never released (one
 * WebGL context more per load until the browser drops the oldest — a blank or stale volume), and a load that finished
 * after a newer one could still write to the shared reference.
 * niivue replaced by the recording stand-in (jsdom has no WebGL).
 */
import { describe, it, expect, vi, beforeAll, afterAll } from 'vitest';
import { render, waitFor, act } from '@testing-library/react';

vi.mock('@niivue/niivue', async () => (await import('@/test/fakeNiivue')).niivueModule);

import ImageViewer3D from './ImageViewer3D';
import { useViewerStore } from '@/store/useViewerStore';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { fakeNiivue, FakeNiivue } from '@/test/fakeNiivue';

const saved: Record<string, PropertyDescriptor | undefined> = {};
beforeAll(() => {
  for (const [key, value] of [['clientWidth', 800], ['clientHeight', 600]] as const) {
    saved[key] = Object.getOwnPropertyDescriptor(HTMLElement.prototype, key);
    Object.defineProperty(HTMLElement.prototype, key, { configurable: true, get: () => value });
  }
  vi.stubGlobal('fetch', vi.fn(async () => ({
    ok: true, headers: { get: () => null }, arrayBuffer: async () => new ArrayBuffer(16), text: async () => '',
  })));
  URL.createObjectURL = vi.fn(() => 'blob:prb037');
  URL.revokeObjectURL = vi.fn();
});
afterAll(() => {
  for (const key of ['clientWidth', 'clientHeight']) {
    if (saved[key]) Object.defineProperty(HTMLElement.prototype, key, saved[key]!);
  }
  vi.unstubAllGlobals();
});

function series(fileId: string) {
  return {
    id: fileId, name: 'FLAIR', format: 'nifti', total_slices: 60, file_id: fileId,
    metadata: { rows: 182, columns: 218, slices: 60, anatomical_orientation: 'LAS' },
  };
}

function setScene(mode: 'volume' | 'multiplanar', fileId = 'f1') {
  fakeNiivue.instances.length = 0;
  useViewerStore.setState({ currentSeries: series(fileId) as never, render3DMode: mode });
  useSegmentationStore.setState({ selectedLesion: null, currentSegmentation: null });
}

describe('RC-162: the 3D view releases its niivue instances', () => {
  for (const mode of ['volume', 'multiplanar'] as const) {
    const each = mode === 'volume' ? 1 : 4;

    it(`rc162 ${mode}: a new image releases the instances of the previous one`, async () => {
      setScene(mode);
      render(<ImageViewer3D patientName="Ana Torres" />);
      await waitFor(() => expect(fakeNiivue.instances.length).toBe(each));
      const first = [...fakeNiivue.instances];
      act(() => { useViewerStore.setState({ currentSeries: series('f2') as never }); });
      await waitFor(() => expect(fakeNiivue.instances.length).toBe(2 * each));
      for (const inst of first) expect(inst.cleanups).toBeGreaterThanOrEqual(1);
    });

    it(`rc162 ${mode}: unmounting releases every instance it created`, async () => {
      setScene(mode);
      const view = render(<ImageViewer3D patientName="Ana Torres" />);
      await waitFor(() => expect(fakeNiivue.instances.length).toBe(each));
      view.unmount();
      for (const inst of fakeNiivue.instances) expect(inst.cleanups).toBeGreaterThanOrEqual(1);
    });
  }

  it('rc162 an instance created by a load that is still running when the view is unmounted is released', async () => {
    setScene('volume');
    let release!: () => void;
    const gate = new Promise<void>((r) => { release = r; });
    const proto = FakeNiivue.prototype as unknown as { loadVolumes: () => Promise<void> };
    const load = proto.loadVolumes;
    proto.loadVolumes = async function (this: unknown) { await gate; return load.call(this); };
    try {
      const view = render(<ImageViewer3D patientName="Ana Torres" />);
      await waitFor(() => expect(fakeNiivue.instances.length).toBe(1));
      view.unmount();
      await act(async () => { release(); await new Promise((r) => setTimeout(r, 20)); });
      for (const inst of fakeNiivue.instances) expect(inst.cleanups).toBeGreaterThanOrEqual(1);
    } finally {
      proto.loadVolumes = load;
    }
  });
});
