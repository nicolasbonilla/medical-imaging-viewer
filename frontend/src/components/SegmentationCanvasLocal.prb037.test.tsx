/**
 * PRB-037 — the 2D segmentation canvas (SegmentationCanvasLocal):
 *  RC-159 (REQ-SAFE-079; items 3, 11): a mask or a zone map is drawn and painted only on the image's own grid (columns,
 *         rows, slices); on another grid nothing is drawn, the brush is off and the view says why.
 *  RC-161 (REQ-SAFE-079; item 9): the visit overlay is built from the two stored masks, not co-registered — said so.
 *  RC-162 (REQ-SAFE-082; items 13, 14): the brush paints the shape the cursor shows; a slice change during a stroke
 *         takes that slice's undo snapshot before painting on it.
 * Checked on what reaches the canvas (a recording 2D context; jsdom has none) and on the mask calls.
 */
import { describe, it, expect, beforeAll, afterAll, beforeEach, vi } from 'vitest';
import { render, fireEvent, screen, waitFor, act } from '@testing-library/react';
import { createRef } from 'react';

import '@/i18n/config';
import { SegmentationCanvasLocal } from './SegmentationCanvasLocal';
import { useSegmentationStore } from '@/store/useSegmentationStore';

let written: Uint8ClampedArray[] = [];
let strokes: Array<{ op: string; args: unknown[] }> = [];
const savedGetContext = HTMLCanvasElement.prototype.getContext;
beforeAll(() => {
  const ctx = new Proxy({} as Record<string, unknown>, {
    get(target, prop) {
      if (prop === 'createImageData') return (w: number, h: number) => ({ width: w, height: h, data: new Uint8ClampedArray(w * h * 4) });
      if (prop === 'putImageData') return (img: { data: Uint8ClampedArray }) => { written.push(img.data.slice()); };
      if (prop === 'measureText') return () => ({ width: 0 });
      if (prop === 'strokeRect' || prop === 'arc') return (...args: unknown[]) => { strokes.push({ op: prop, args }); };
      if (prop in target) return target[prop as string];
      return () => undefined;
    },
    set(target, prop, value) { target[prop as string] = value; return true; },
  });
  HTMLCanvasElement.prototype.getContext = (() => ctx) as unknown as typeof HTMLCanvasElement.prototype.getContext;
});
afterAll(() => { HTMLCanvasElement.prototype.getContext = savedGetContext; });

function mask(dims: { depth: number; height: number; width: number }) {
  const n = dims.height * dims.width;
  return {
    isLoaded: true,
    getSliceMask: () => new Uint8Array(n).fill(1),
    state: { dimensions: dims, isDirty: false, isLoading: false, conflict: null },
    paintStroke: vi.fn(), beginStroke: vi.fn(), endStroke: vi.fn(),
  };
}

function view(m: ReturnType<typeof mask>, props: Partial<{ imageWidth: number; imageHeight: number; imageDepth: number;
  sliceIndex: number; showOverlay: boolean; brushSize: number }> = {}) {
  const container = document.createElement('div');
  document.body.appendChild(container);
  const el = (p: typeof props) => (
    <SegmentationCanvasLocal
      ref={createRef()}
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      segmentationMask={m as any}
      sliceIndex={p.sliceIndex ?? 0} imageWidth={p.imageWidth ?? 4} imageHeight={p.imageHeight ?? 4}
      imageDepth={p.imageDepth}
      containerRef={{ current: container }} onPaintStroke={() => {}}
      selectedLabelId={1} brushSize={p.brushSize ?? 3} eraseMode={false} showOverlay={p.showOverlay ?? true} enabled
      baseImageData="" zoomLevel={1} panOffset={{ x: 0, y: 0 }} showBaseImage={false}
      renderedImageSize={{ width: 200, height: 200 }}
    />
  );
  const r = render(el(props));
  return { ...r, update: (p: typeof props) => r.rerender(el({ ...props, ...p })) };
}

const surface = (c: HTMLElement) => c.querySelector('div.relative') as HTMLElement;

beforeEach(() => {
  written = [];
  strokes = [];
  useSegmentationStore.setState({
    zoneMapVisible: false, zoneMapMask: null, zoneMapDims: null, conformalVisible: false,
    longitudinalSubtractionVisible: false, longitudinalVisible: false, longitudinalTp1Mask: null,
    longitudinalTp2Mask: null, longitudinalOverlayRegistered: false, selectedLesion: null, isPaintMode: true,
  } as never);
  useSegmentationStore.setState((s) => ({ paintTool: { ...s.paintTool, brushShape: 'square' } }));
});

describe('RC-159: a mask is drawn and painted only on its own image grid', () => {
  it('rc159 a mask of another depth is not drawn, cannot be painted and the view says why', async () => {
    const m = mask({ depth: 3, height: 4, width: 4 });
    const { container } = view(m, { imageDepth: 5 });
    expect(await screen.findByTestId('mask-grid-mismatch')).toHaveTextContent('4×4×3');
    expect(written.some((d) => d.some((v, i) => i % 4 === 3 && v > 0))).toBe(false);      // nothing drawn
    fireEvent.mouseDown(surface(container), { clientX: 1, clientY: 1 });
    expect(m.beginStroke).not.toHaveBeenCalled();
    expect(m.paintStroke).not.toHaveBeenCalled();
    expect(surface(container).style.pointerEvents).toBe('none');
  });

  it('rc159 a mask of another matrix is not drawn over the image', async () => {
    const m = mask({ depth: 1, height: 6, width: 5 });
    view(m, { imageDepth: 1 });
    expect(await screen.findByTestId('mask-grid-mismatch')).toBeInTheDocument();
    expect(m.paintStroke).not.toHaveBeenCalled();
  });

  it('rc159 on its own grid the mask is drawn and painted, with no notice', async () => {
    const m = mask({ depth: 2, height: 4, width: 4 });
    const { container } = view(m, { imageDepth: 2 });
    await waitFor(() => expect(written.some((d) => d.some((v, i) => i % 4 === 3 && v > 0))).toBe(true));
    expect(screen.queryByTestId('mask-grid-mismatch')).toBeNull();
    fireEvent.mouseDown(surface(container), { clientX: 1, clientY: 1 });
    expect(m.paintStroke).toHaveBeenCalledTimes(1);
  });

  it('rc159 a zone map of another depth is not drawn as the background', async () => {
    const m = mask({ depth: 2, height: 4, width: 4 });
    useSegmentationStore.setState({ zoneMapVisible: true, zoneMapMask: new Uint8Array(4 * 4 * 3).fill(1),
      zoneMapDims: { depth: 3, height: 4, width: 4 } } as never);
    view(m, { imageDepth: 2, showOverlay: false });
    await new Promise((r) => setTimeout(r, 50));
    expect(written.some((d) => d.some((v, i) => i % 4 === 3 && v > 0))).toBe(false);
  });

  it('rc159 a zone map on the image grid is drawn', async () => {
    const m = mask({ depth: 2, height: 4, width: 4 });
    useSegmentationStore.setState({ zoneMapVisible: true, zoneMapMask: new Uint8Array(4 * 4 * 2).fill(1),
      zoneMapDims: { depth: 2, height: 4, width: 4 } } as never);
    view(m, { imageDepth: 2, showOverlay: false });
    await waitFor(() => expect(written.some((d) => d.some((v, i) => i % 4 === 3 && v > 0))).toBe(true));
  });
});

describe('RC-161: the visit overlay says it is not co-registered', () => {
  it('rc161 the overlay of the stored masks carries the not-co-registered notice', async () => {
    const dims = { depth: 1, height: 4, width: 4 };
    useSegmentationStore.setState({ longitudinalVisible: true, longitudinalTp1Mask: new Uint8Array(16),
      longitudinalTp1Dims: dims, longitudinalTp2Mask: new Uint8Array(16), longitudinalTp2Dims: dims,
      longitudinalOverlayRegistered: false } as never);
    view(mask(dims), { imageDepth: 1 });
    expect(await screen.findByTestId('longitudinal-overlay-unregistered')).toHaveTextContent(/NOT co-registered/);
  });
});

describe('RC-162: the brush paints what the cursor shows; a slice change mid-stroke stays undoable', () => {
  it('rc162 the paint call carries the brush shape the cursor is drawn with', async () => {
    const m = mask({ depth: 1, height: 4, width: 4 });
    const { container } = view(m, { imageDepth: 1 });
    fireEvent.mouseDown(surface(container), { clientX: 1, clientY: 1 });
    expect(m.paintStroke.mock.calls[0][0]).toMatchObject({ brushShape: 'square' });
    act(() => { useSegmentationStore.setState((s) => ({ paintTool: { ...s.paintTool, brushShape: 'circle' } })); });
    fireEvent.mouseMove(surface(container), { clientX: 1, clientY: 1 });
    expect(m.paintStroke.mock.calls[m.paintStroke.mock.calls.length - 1]?.[0]).toMatchObject({ brushShape: 'circle' });
  });

  it('rc162 a slice change during a stroke takes the new slice\'s undo snapshot before painting it', () => {
    const m = mask({ depth: 3, height: 4, width: 4 });
    const { container, update } = view(m, { imageDepth: 3, sliceIndex: 0 });
    fireEvent.mouseDown(surface(container), { clientX: 1, clientY: 1 });
    expect(m.beginStroke.mock.calls.map((c) => c[0])).toEqual([0]);
    update({ imageDepth: 3, sliceIndex: 1 });                               // the wheel moved the slice
    fireEvent.mouseMove(surface(container), { clientX: 2, clientY: 2 });
    expect(m.beginStroke.mock.calls.map((c) => c[0])).toEqual([0, 1]);
    const painted = m.paintStroke.mock.calls[m.paintStroke.mock.calls.length - 1][0] as { sliceIndex: number };
    expect(painted.sliceIndex).toBe(1);
    // the snapshot of slice 1 was taken before the first paint on it
    const begin1 = m.beginStroke.mock.invocationCallOrder[1];
    const paint1 = m.paintStroke.mock.invocationCallOrder[m.paintStroke.mock.calls.length - 1];
    expect(begin1).toBeLessThan(paint1);
  });
});
