/**
 * PRB-044 RC-166 (REQ-SAFE-085 (b)): every text that the code names exists in English, Spanish and German.
 *
 * The three files had the same keys, and the test of RC-166 checked that. But 120 keys used by the code were in none of
 * them: the English text written next to the key was shown whatever the language of the screen, among them the notices of an
 * unidentified patient, of an unknown orientation and of an AI draft that nobody has reviewed.
 */
import { describe, expect, it } from 'vitest';
import en from './locales/en.json';
import es from './locales/es.json';
import de from './locales/de.json';

type Tree = { [k: string]: string | Tree };
const flat = (t: Tree, prefix = ''): Record<string, string> => Object.fromEntries(Object.entries(t).flatMap(([k, v]) =>
  typeof v === 'string' ? [[prefix + k, v]] : Object.entries(flat(v, `${prefix}${k}.`))));
const F = { en: flat(en as Tree), es: flat(es as Tree), de: flat(de as Tree) };

const sources = Object.entries(import.meta.glob(['../**/*.{ts,tsx}', '!../**/*.test.{ts,tsx}', '!../test/**'],
  { eager: true, query: '?raw', import: 'default' }) as Record<string, string>);
/** key -> the files that name it; only keys written out in the code (one built at run time cannot be read here). */
const used = new Map<string, string[]>();
for (const [file, raw] of sources) {
  for (const m of raw.matchAll(/\bt\(\s*(['"])(\w+(?:\.[\w-]+)+)\1/g)) used.set(m[2], [...(used.get(m[2]) ?? []), file]);
}

describe('the texts named by the code (RC-166)', () => {
  it('rc166 prb044 every key used in the code has its text in the three languages', () => {
    expect(used.size).toBeGreaterThan(900);      // the search itself works
    for (const [lng, texts] of Object.entries(F)) {
      const missing = [...used].filter(([k]) => !(k in texts) && !(`${k}_one` in texts) && !(`${k}_other` in texts))
        .map(([k, files]) => `${k} (${files[0]})`);
      expect(missing, `shown in English in the ${lng} interface`).toEqual([]);
    }
  });

  it('rc166 prb044 a translation keeps the values of the English text', () => {
    const values = (s: string) => [...new Set(s.match(/\{\{\w+\}\}/g) ?? [])].sort();
    for (const lng of ['es', 'de'] as const) {
      const other = Object.keys(F.en).filter((k) => JSON.stringify(values(F.en[k])) !== JSON.stringify(values(F[lng][k] ?? '')));
      expect(other, `texts with other values in ${lng}`).toEqual([]);
    }
  });

  it('rc166 prb044 the safety notices are translated, not copied', () => {
    const notices = [...used.keys()].filter((k) => /^(segmentation\.aiDraft|viewer\.(orientationUnknown|patientUnidentified|lateralityNotLabelled|orientationNonCanonical)|clinical\.browserFlames\.empty|lesions\.(decisionSupport|ditWaiver))/.test(k));
    expect(notices.length).toBeGreaterThan(15);
    for (const k of notices) {
      expect(F.es[k], k).not.toBe(F.en[k]);
      expect(F.de[k], k).not.toBe(F.en[k]);
    }
  });
});
