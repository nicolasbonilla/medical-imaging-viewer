/**
 * PRB-038 RC-167 (REQ-SAFE-086): the PACS import runs in the background on the server and can take minutes. The page
 * says so when an import starts and next to the running imports; a progress that cannot be read is said (it was
 * polled in silence, for ever, with an unhandled error every 2 s). The real page; the PACS API replaced.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

const toast = vi.hoisted(() => Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn(), info: vi.fn(), warning: vi.fn() }));
vi.mock('sonner', () => ({ toast }));
const api = vi.hoisted(() => ({
  listConnections: vi.fn(async () => [{ id: 'c1', name: 'Hospital PACS', base_url: 'https://pacs.example', is_active: true }]),
  searchStudies: vi.fn(async () => [{ study_instance_uid: '1.2.3', patient_name: 'TEST^ONE', patient_id: 'P1',
    study_date: '20260101', study_description: 'Brain', modalities_in_study: ['MR'], number_of_series: 1 }]),
  searchSeries: vi.fn(async () => [{ series_instance_uid: '1.2.3.4', modality: 'MR', series_description: 'FLAIR',
    number_of_instances: 10, series_number: 1 }]),
  startImport: vi.fn(async () => ({ job_id: 'job-1' })),
  getImportStatus: vi.fn(),
}));
vi.mock('@/api/dicomweb', () => ({ dicomwebAPI: new Proxy(api, { get: (t, k: string) => (k in t ? t[k as keyof typeof t] : vi.fn(async () => ({}))) }) }));
vi.mock('@/components/AppHeader', () => ({ default: () => null }));

import i18n from '@/i18n/config';
import PACSBrowserPage from './PACSBrowserPage';

beforeEach(async () => {
  await i18n.changeLanguage('en');
  toast.mockReset(); toast.error.mockReset(); toast.success.mockReset();
  api.getImportStatus.mockReset();
});
afterEach(() => { vi.useRealTimers(); });

async function startAnImport() {
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter initialEntries={['/app/pacs?patientId=pat-1']}><PACSBrowserPage /></MemoryRouter>
  </QueryClientProvider>);
  return screen;
}

describe('PACS import notice and tracking (RC-167)', () => {
  it('rc167 the background notice exists in the three languages', async () => {
    for (const lng of ['en', 'es', 'de']) {
      await i18n.changeLanguage(lng);
      expect(i18n.t('pacs.importInBackground')).toMatch(/background|segundo plano|Hintergrund/);
    }
  });

  it('rc167 an import says it runs in the background; a progress that cannot be read ends the tracking and says so', async () => {
    api.getImportStatus.mockRejectedValue(Object.assign(new Error('Request failed with status code 404'),
      { response: { status: 404, data: { detail: 'Import job not found' } } }));
    const prompt = vi.spyOn(window, 'prompt').mockReturnValue('pat-1');
    const page = await startAnImport();
    fireEvent.click(await page.findByText('Hospital PACS'));
    await act(async () => { fireEvent.click(page.getByRole('button', { name: /search pacs/i })); });
    await act(async () => { fireEvent.click(await page.findByText('TEST^ONE')); });
    const importButton = await page.findByRole('button', { name: /^import$/i });
    vi.useFakeTimers();
    await act(async () => { fireEvent.click(importButton); });
    expect(toast.success).toHaveBeenCalledWith('Import started', expect.objectContaining({
      description: expect.stringMatching(/background on the server and can take several minutes/) }));
    await act(async () => { await vi.advanceTimersByTimeAsync(2100); });
    await act(async () => { await vi.advanceTimersByTimeAsync(4100); });
    vi.useRealTimers();
    expect(api.getImportStatus).toHaveBeenCalledTimes(1);   // stopped after the first failure (was: every 2 s for ever)
    expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/could not be read \(Import job not found\)/));
    expect(screen.getByTestId('pacs-import-background-notice')).toHaveTextContent(/background/);
    expect(screen.getByText(/could not be read \(Import job not found\)/)).toBeInTheDocument();
    prompt.mockRestore();
  });
});
