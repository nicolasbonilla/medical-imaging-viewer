/**
 * REQ-SAFE-065 / RC-139: the Research page names the study with its publication status as it is, links the public
 * protocol and code, says that the review label removes nothing and that automatic removal is not applied, and shows
 * no number from data whose licence does not permit the use in the product (PRB-033 a).
 * PRB-039: the page says no more than the current manuscript - it names no cause for the difference between the sites,
 * and it gives the independent test with the criteria it did not meet and with its cost in people with MS.
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import '@/i18n/config';

vi.mock('@/components/AppHeader', () => ({ default: () => null }));

import ResearchPage, { STUDY_REPOSITORY } from './ResearchPage';

describe('ResearchPage (RC-139)', () => {
  it('rc139 states the status as it is and links the public repository', () => {
    render(<MemoryRouter><ResearchPage /></MemoryRouter>);
    expect(screen.getByTestId('study-status').textContent).toMatch(/not yet peer reviewed/i);
    const link = screen.getByRole('link', { name: /public repository/i });
    expect(link.getAttribute('href')).toBe(STUDY_REPOSITORY);
  });

  it('rc139 says the label removes nothing and that automatic removal is not applied', () => {
    const { container } = render(<MemoryRouter><ResearchPage /></MemoryRouter>);
    const text = container.textContent ?? '';
    expect(text).toMatch(/nothing is removed, re-classified or recounted/i);
    expect(text).toMatch(/Not applied: automatic removal/i);
  });

  it('rc139 shows no number from the confirmation data whose licences do not permit commercial use', () => {
    // The data-set names themselves are kept out of every application file by the PRB-033 guard
    // (backend/tests/unit/test_prb033_statements_rest_on_checked_sources.py); here: their confirmation figures.
    const { container } = render(<MemoryRouter><ResearchPage /></MemoryRouter>);
    const text = container.textContent ?? '';
    expect(text).not.toMatch(/14%\s*→\s*2%|84\.6|Ljubljana/);
  });

  const page = () => render(<MemoryRouter><ResearchPage /></MemoryRouter>).container.textContent ?? '';

  it('rc139 prb039 names no cause for the difference between the two sites and says that age counts', () => {
    const text = page();
    expect(text).toMatch(/cannot tell which of them made the difference/i);
    expect(text).toMatch(/all 28 adults aged 55 to 75 met the pattern/i);
    expect(text).not.toMatch(/not age|followed the site|(because|due to|caused by)[^.]{0,20}scanner/i);
  });

  it('rc139 prb039 gives the independent test with the criteria it did not meet', () => {
    const text = page();
    expect(text).toMatch(/main criterion of that plan was met; its two secondary criteria were not/i);
    expect(text).not.toMatch(/confirmed on independent data/i);
  });

  it('rc139 prb039 states the cost in people with MS wherever it states the gain in healthy adults', () => {
    const text = page();
    expect(text).toMatch(/of the 53 MSLesSeg people with MS, 42 still met it, down from 49/i);
    expect(text).toMatch(/16 of 20 people with MS still met the pattern, down from 20/i);
  });

  it('rc139 prb039 dates the plans as they were: timestamped before the images, not published before them', () => {
    const text = page();
    expect(text).toMatch(/under a plan timestamped before those images were downloaded/i);
    expect(text).toMatch(/before any image of the people analyzed was downloaded/i);
    expect(text).not.toMatch(/plan published before those images|before any cohort image/i);
  });

  it('rc139 prb039 compares the application with the study on the cases of the current manuscript', () => {
    const text = screen.queryByTestId('equivalence')?.textContent ?? page();
    expect(text).toMatch(/4,790 automatic marks and expert-marked lesions from 339 scans/i);
    expect(text).not.toMatch(/9,203|352 scans/);
  });
});
