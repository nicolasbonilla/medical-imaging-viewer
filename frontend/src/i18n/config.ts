import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import LanguageDetector from 'i18next-browser-languagedetector';

import en from './locales/en.json';
import es from './locales/es.json';
import de from './locales/de.json';

/**
 * i18n Configuration
 *
 * Supports 3 languages:
 * - English (en) - Default
 * - Spanish (es)
 * - German (de)
 *
 * Features:
 * - Automatic language detection from browser
 * - localStorage persistence
 * - Fallback to English
 */

const resources = {
  en: { translation: en },
  es: { translation: es },
  de: { translation: de },
};

i18n
  // Detect user language
  .use(LanguageDetector)
  // Pass the i18n instance to react-i18next
  .use(initReactI18next)
  // Initialize i18next
  .init({
    resources,
    // RC-166 (REQ-SAFE-085, PRB-038): no fixed `lng`. A fixed 'en' made i18next skip the detector, so the language
    // the user chose (stored in localStorage) was replaced by English at every reload. The detector decides; English
    // is only the fallback for a language the app does not have.
    fallbackLng: 'en',
    supportedLngs: ['en', 'es', 'de'],
    debug: false,

    // Language detection options
    detection: {
      order: ['localStorage', 'navigator', 'htmlTag'],
      caches: ['localStorage'],
      lookupLocalStorage: 'i18nextLng',
      // 'es-ES' -> 'es': the app compares i18n.language with 'en' / 'es' / 'de' (selector, report language).
      convertDetectedLanguage: (lng: string) => lng.split('-')[0].toLowerCase(),
    },

    interpolation: {
      escapeValue: false, // React already escapes values
    },

    react: {
      useSuspense: false,
    },
  });

export default i18n;
