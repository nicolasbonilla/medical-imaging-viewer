/**
 * REQ-SAFE-065 / RC-139: the Research page names the study with its publication status as it is, links the public
 * protocol and code, says that the review label removes nothing and that automatic removal is not applied, and shows
 * no number from data whose licence does not permit the use in the product (PRB-033 a).
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import '@/i18n/config';

vi.mock('@/components/AppHeader', () => ({ default: () => null }));

import ResearchPage, { STUDY_REPOSITORY } from './ResearchPage';

describe('ResearchPage (RC-139)', () => {
  it('states the status as it is and links the public repository', () => {
    render(<MemoryRouter><ResearchPage /></MemoryRouter>);
    expect(screen.getByTestId('study-status').textContent).toMatch(/not yet peer reviewed/i);
    const link = screen.getByRole('link', { name: /public repository/i });
    expect(link.getAttribute('href')).toBe(STUDY_REPOSITORY);
  });

  it('says the label removes nothing and that automatic removal is not applied', () => {
    const { container } = render(<MemoryRouter><ResearchPage /></MemoryRouter>);
    const text = container.textContent ?? '';
    expect(text).toMatch(/nothing is removed, re-classified or recounted/i);
    expect(text).toMatch(/Not applied: automatic removal/i);
  });

  it('shows no number from the confirmation data whose licences do not permit commercial use', () => {
    const { container } = render(<MemoryRouter><ResearchPage /></MemoryRouter>);
    const text = container.textContent ?? '';
    expect(text).not.toMatch(/SibBMS|Ljubljana|14%\s*→\s*2%|84\.6/);
  });
});
