/**
 * PRB-038 RC-168 (REQ-SAFE-078): every in-app way out of the page header — logo, research, breadcrumbs, and the user
 * menu's profile and sign-out — asks `confirmLeave` first when the page gives one; false keeps the user where they are.
 * Without `confirmLeave` (every other page) nothing is asked.
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';

const logout = vi.fn();
vi.mock('@/contexts/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'u1', username: 'dr', email: 'dr@example.org', full_name: 'Dr Test', role: 'radiologist' }, logout }),
}));
vi.mock('@/contexts/ThemeContext', () => ({
  useTheme: () => ({ theme: 'dark', toggleTheme: vi.fn(), setTheme: vi.fn() }),
}));
vi.mock('framer-motion', async () => {
  const React = await import('react');
  const motion = new Proxy({}, {
    get: (_t, tag: string) => React.forwardRef((props: Record<string, unknown>, ref) => {
      const { initial: _i, animate: _a, exit: _e, transition: _t2, whileHover: _h, whileTap: _w, layout: _l, ...rest } = props;
      return React.createElement(tag, { ...rest, ref });
    }),
  });
  return { motion, AnimatePresence: ({ children }: { children: unknown }) => children };
});

import '@/i18n/config';
import AppHeader from './AppHeader';

function Where() {
  return <output data-testid="where">{useLocation().pathname}</output>;
}

function renderHeader(confirmLeave?: () => boolean) {
  render(
    <MemoryRouter initialEntries={['/app/viewer']}>
      <AppHeader breadcrumbs={[{ label: 'Home', path: '/app' }, { label: 'Patients', path: '/app/patients' }, { label: 'Viewer' }]}
        confirmLeave={confirmLeave} />
      <Where />
    </MemoryRouter>,
  );
}
const where = () => screen.getByTestId('where').textContent;

describe('AppHeader leave question (RC-168)', () => {
  it('rc168 a breadcrumb, the logo and the research link stay when confirmLeave says no', async () => {
    const confirmLeave = vi.fn(() => false);
    renderHeader(confirmLeave);
    fireEvent.click(screen.getByRole('link', { name: 'Patients' }));
    fireEvent.click(screen.getByLabelText('MSTool-AI Home'));
    fireEvent.click(screen.getByTestId('nav-research'));
    expect(confirmLeave).toHaveBeenCalledTimes(3);
    await new Promise((r) => setTimeout(r, 20));
    expect(where()).toBe('/app/viewer');
  });

  it('rc168 a breadcrumb leaves when confirmLeave says yes', async () => {
    renderHeader(() => true);
    fireEvent.click(screen.getByRole('link', { name: 'Patients' }));
    await waitFor(() => expect(where()).toBe('/app/patients'));
  });

  it('rc168 the user menu: profile and sign out stay when confirmLeave says no', async () => {
    logout.mockClear();
    const confirmLeave = vi.fn(() => false);
    renderHeader(confirmLeave);
    fireEvent.click(screen.getByText('DT'));
    fireEvent.click(screen.getByText(/profile/i));
    fireEvent.click(screen.getByText(/log ?out|sign ?out/i));
    expect(confirmLeave).toHaveBeenCalledTimes(2);
    expect(logout).not.toHaveBeenCalled();
    await new Promise((r) => setTimeout(r, 20));
    expect(where()).toBe('/app/viewer');
  });

  it('rc168 without confirmLeave nothing is asked (other pages)', async () => {
    const confirm = vi.spyOn(window, 'confirm');
    renderHeader(undefined);
    fireEvent.click(screen.getByRole('link', { name: 'Patients' }));
    await waitFor(() => expect(where()).toBe('/app/patients'));
    expect(confirm).not.toHaveBeenCalled();
    confirm.mockRestore();
  });
});
