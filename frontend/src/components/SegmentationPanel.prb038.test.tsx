/**
 * PRB-038 RC-167 (REQ-SAFE-086): the CALM-MS conformal second-reader panel was shown in every installation, while its
 * server routes answer 404 unless CALM_MS_RESEARCH_ENABLED is set (it is off): a clinician could open a feature that
 * could only fail. The panel is shown only when the installation turns it on (VITE_ENABLE_CALM_MS), and with it off
 * nothing is requested. The real segmentation panel; its data queries and sub-panels replaced.
 */
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const conformal = vi.hoisted(() => ({ runConformalSelect: vi.fn(), fetchConformalStatusMask: vi.fn() }));
vi.mock('@/services/conformalApi', () => conformal);
vi.mock('@niivue/niivue', async () => (await import('@/test/fakeNiivue')).niivueModule);
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    listSegmentationsByFileIds: vi.fn(async () => []),
    listSegmentations: vi.fn(async () => []),
    getSegmentation: vi.fn(),
    deleteSegmentation: vi.fn(),
  },
}));
vi.mock('./ClinicalToolsPanel', () => ({ ClinicalToolsPanel: () => null }));
vi.mock('./SegmentationList', () => ({ SegmentationList: () => null }));
vi.mock('@/hooks/usePatients', () => ({ usePatient: () => ({ data: null }), useMedicalHistory: () => ({ data: null }) }));
vi.mock('@/api/study', () => ({ studyAPI: new Proxy({}, { get: () => async () => [] }) }));
vi.mock('./LongitudinalCompare', () => ({ LongitudinalCompare: () => null }));
vi.mock('./SegmentationComparison', () => ({ SegmentationComparison: () => null }));

import i18n from '@/i18n/config';
import { SegmentationPanel } from './SegmentationPanel';
import { FEATURES } from '@/config/features';
import { useViewerStore } from '@/store/useViewerStore';

const defaultCalm = FEATURES.CALM_MS;
afterEach(() => { FEATURES.CALM_MS = defaultCalm; });

function openTools() {
  useViewerStore.setState({ currentSeries: { id: 's', file_id: 'f.nii.gz' }, allFileIds: ['f.nii.gz'] } as never);
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <SegmentationPanel />
  </QueryClientProvider>);
  fireEvent.click(screen.getByText(i18n.t('clinical.tools', 'Tools')));
}

describe('CALM-MS panel only where it is switched on (RC-167)', () => {
  it('rc167 off by default: the flag is off and the panel is not shown; nothing is requested', () => {
    expect(defaultCalm).toBe(false);
    openTools();
    expect(screen.queryByTestId('conformal-panel-section')).toBeNull();
    expect(screen.queryByText(/CALM-MS/)).toBeNull();
    expect(conformal.runConformalSelect).not.toHaveBeenCalled();
  });

  it('rc167 switched on, the panel is shown', () => {
    FEATURES.CALM_MS = true;
    openTools();
    expect(screen.getByTestId('conformal-panel-section')).toBeInTheDocument();
    expect(screen.getByText(/CALM-MS/)).toBeInTheDocument();
  });

  it('rc167 the production build does not switch it on', async () => {
    const { readFileSync } = await import('node:fs');
    const { join } = await import('node:path');
    const env = readFileSync(join(__dirname, '..', '..', '.env.production'), 'utf8');
    expect(env).not.toMatch(/^VITE_ENABLE_CALM_MS\s*=\s*(true|1)\s*$/m);
  });
});
