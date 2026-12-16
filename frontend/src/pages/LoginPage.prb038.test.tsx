/**
 * PRB-038 RC-166 (REQ-SAFE-085), the real sign-in page:
 *  - no Google / Apple / GitHub buttons (they did nothing but say "coming soon");
 *  - the passkey messages are in the user's language (they were fixed English strings).
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), info: vi.fn(), warning: vi.fn() }));
vi.mock('sonner', () => ({ toast }));
const loginWithPasskey = vi.hoisted(() => vi.fn());
vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ login: vi.fn(), loginWithPasskey, register: vi.fn(), isAuthenticated: false }),
}));
vi.mock('../services/registrationPolicy', () => ({ useSelfRegistrationEnabled: () => false }));
vi.mock('../contexts/ThemeContext', () => ({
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

import i18n from '@/i18n/config';
import LoginPage from './LoginPage';

function renderLogin() {
  return render(<MemoryRouter initialEntries={['/login']}><LoginPage /></MemoryRouter>);
}

beforeEach(async () => {
  Object.values(toast).forEach((f) => f.mockReset());
  loginWithPasskey.mockReset();
  localStorage.removeItem('last_username');
  (window as unknown as { PublicKeyCredential?: unknown }).PublicKeyCredential = function PublicKeyCredential() {};
  await i18n.changeLanguage('en');
});

describe('LoginPage (RC-166)', () => {
  it('rc166 no third-party sign-in buttons that do nothing', () => {
    renderLogin();
    for (const name of ['Google', 'Apple', 'GitHub']) {
      expect(screen.queryByTitle(name)).toBeNull();
      expect(screen.queryByRole('button', { name })).toBeNull();
    }
    expect(document.body.textContent).not.toMatch(/coming soon|continue with/i);
    expect(screen.getByTestId('passkey-button')).toBeInTheDocument();
  });

  it('rc166 the passkey messages follow the language (Spanish)', async () => {
    await i18n.changeLanguage('es');
    renderLogin();
    expect(screen.getByText('o inicie sesión con una llave de acceso')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('passkey-button'));
    expect(toast.error).toHaveBeenCalledWith('Escriba primero su nombre de usuario');
  });

  it('rc166 a failed passkey sign-in is said in the user\'s language (German), not as a raw error', async () => {
    await i18n.changeLanguage('de');
    localStorage.setItem('last_username', 'dr');
    loginWithPasskey.mockRejectedValue(new Error('NotAllowedError: The operation either timed out or was not allowed'));
    renderLogin();
    fireEvent.click(screen.getByTestId('passkey-button'));
    await vi.waitFor(() => expect(toast.error).toHaveBeenCalledWith('Die Anmeldung mit dem Passkey ist fehlgeschlagen'));
  });
});
