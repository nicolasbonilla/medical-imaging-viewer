/**
 * PRB-038 RC-166 (REQ-SAFE-085): the language the user chose is the language of the app after a reload. With
 * `lng: 'en'` in the configuration, i18next skipped its detector and every start was English.
 * The real configuration module, loaded fresh after the stored choice is set.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

async function freshI18n() {
  vi.resetModules();
  return (await import('./config')).default;
}

afterEach(() => { localStorage.clear(); });

describe('i18n start-up language (RC-166)', () => {
  it('rc166 a stored choice of Spanish starts the app in Spanish', async () => {
    localStorage.setItem('i18nextLng', 'es');
    const i18n = await freshI18n();
    expect(i18n.language).toBe('es');
    expect(i18n.t('clinical.unavailable')).toBe('No activado en esta instalación');
  });

  it('rc166 a stored choice of German starts the app in German', async () => {
    localStorage.setItem('i18nextLng', 'de');
    const i18n = await freshI18n();
    expect(i18n.language).toBe('de');
  });

  it('rc166 a regional code is reduced to the app language (es-CO -> es)', async () => {
    localStorage.setItem('i18nextLng', 'es-CO');
    const i18n = await freshI18n();
    expect(i18n.language).toBe('es');
  });

  it('rc166 a language the app does not have falls back to English', async () => {
    localStorage.setItem('i18nextLng', 'fr');
    const i18n = await freshI18n();
    expect(i18n.t('clinical.unavailable')).toMatch(/not enabled on this installation/i);
  });
});
