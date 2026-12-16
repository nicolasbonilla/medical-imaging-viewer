/**
 * PRB-038, the real clinical tools panel with its API replaced:
 *  RC-166 (REQ-SAFE-085): the regulatory status in full; no "Recommended" label, no performance figure or comparison.
 *  RC-167 (REQ-SAFE-086): a tool the server does not offer reads "Not enabled on this installation"; a refused run shows
 *         the server's reason, not "Request failed with status code 503"; a task whose progress cannot be read ends
 *         as failed with that reason, never "running" for ever.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const api = vi.hoisted(() => ({
  listTools: vi.fn(),
  runFLAMeS: vi.fn(),
  runLSTAI: vi.fn(),
  runSynthSeg: vi.fn(),
  getTaskStatus: vi.fn(),
  getTaskResult: vi.fn(),
}));
vi.mock('@/api/clinicalTools', () => ({ clinicalToolsAPI: api }));

import i18n from '@/i18n/config';
import { ClinicalToolsPanel } from './ClinicalToolsPanel';
import { useViewerStore } from '@/store/useViewerStore';

const FLAIR = 'patients/p/studies/s/series/x/sub-01_FLAIR.nii.gz';
const tool = (id: string, available: boolean) => ({
  id, name: id, version: '1', available, description: '', citation: `${id} citation`, license: '', fda_status: 'research_only',
  required_inputs: [],
});
const serverError = (status: number, detail: string) =>
  Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data: { detail } } });

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><ClinicalToolsPanel fileId={FLAIR} /></QueryClientProvider>);
}

beforeEach(async () => {
  await i18n.changeLanguage('en');
  useViewerStore.setState({ allFileIds: [FLAIR], fileNames: { [FLAIR]: 'sub-01_FLAIR.nii.gz' } } as never);
  Object.values(api).forEach((f) => f.mockReset());
});
afterEach(() => { vi.useRealTimers(); });

describe('ClinicalToolsPanel texts (RC-166)', () => {
  it('rc166 states the regulatory status in full; no Recommended label, no figure, no comparison', async () => {
    api.listTools.mockResolvedValue([tool('flames', true), tool('lst-ai', true), tool('synthseg', true)]);
    renderPanel();
    expect(await screen.findByText(/not a CE-marked medical device and not FDA-cleared/i)).toBeInTheDocument();
    const text = document.body.textContent ?? '';
    expect(text).not.toMatch(/Recommended/i);
    expect(text).not.toMatch(/Dice\s*0\.\d|outperform|state-of-the-art/i);
  });

  it('rc166 in Spanish the statement is the full one', async () => {
    await i18n.changeLanguage('es');
    api.listTools.mockResolvedValue([tool('flames', true)]);
    renderPanel();
    expect(await screen.findByText('Solo investigación: no es un producto sanitario con marcado CE ni autorizado por la FDA'))
      .toBeInTheDocument();
  });
});

describe('ClinicalToolsPanel failures (RC-167)', () => {
  it('rc166 tools the server does not offer read "Not enabled on this installation"', async () => {
    api.listTools.mockResolvedValue([tool('flames', false), tool('lst-ai', false), tool('synthseg', false)]);
    renderPanel();
    expect(await screen.findAllByText('Not enabled on this installation')).toHaveLength(3);
    expect(screen.queryByText('Unavailable')).toBeNull();
  });

  it('rc167 a refused run shows the server\'s reason, not the HTTP status line', async () => {
    api.listTools.mockResolvedValue([tool('flames', true)]);
    api.runFLAMeS.mockRejectedValue(serverError(503, 'FLAMeS worker is not configured on this installation'));
    renderPanel();
    fireEvent.click(await screen.findByRole('button', { name: /auto-segment ms lesions/i }));
    expect(await screen.findByText('FLAMeS worker is not configured on this installation')).toBeInTheDocument();
    expect(screen.queryByText(/status code 503/)).toBeNull();
  });

  it('rc167 a task whose progress cannot be read ends as failed with the reason', async () => {
    api.listTools.mockResolvedValue([tool('flames', true)]);
    api.runFLAMeS.mockResolvedValue({ task_id: 't1', tool: 'flames', status: 'processing', progress: 10,
      validation_source: 'flames-v1.0', created_at: 'T0' });
    api.getTaskStatus.mockRejectedValue(serverError(404, 'Task not found'));
    renderPanel();
    const run = await screen.findByRole('button', { name: /auto-segment ms lesions/i });
    vi.useFakeTimers();
    await act(async () => { fireEvent.click(run); });
    await act(async () => { await vi.advanceTimersByTimeAsync(3100); });
    vi.useRealTimers();
    expect(screen.getByText(/The progress could not be read \(Task not found\)/)).toBeInTheDocument();
    expect(screen.getByText('Failed')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /running/i })).toBeNull();
  });
});
