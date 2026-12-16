/**
 * PRB-038 RC-166 (REQ-SAFE-085): the texts of the app.
 *  - every key exists in English, Spanish and German (a missing key showed the raw key or English to a Spanish or
 *    German user: viewer.originalImages, segmentation.tools.*, comparison.*, viewer.wl*);
 *  - the clinical tool texts are written with their accents and umlauts;
 *  - no performance figure, no comparison with other tools and no "Recommended" label for a research tool;
 *  - the regulatory status is stated in full: research use only, not CE-marked, not FDA-cleared.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

type Tree = { [k: string]: string | Tree };
const LANGS = ['en', 'es', 'de'] as const;
const load = (lng: string): Tree => JSON.parse(readFileSync(join(__dirname, 'locales', `${lng}.json`), 'utf8'));
const L = Object.fromEntries(LANGS.map((l) => [l, load(l)])) as Record<(typeof LANGS)[number], Tree>;

function flat(t: Tree, prefix = ''): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(t)) {
    if (typeof v === 'string') out[prefix + k] = v;
    else Object.assign(out, flat(v, `${prefix}${k}.`));
  }
  return out;
}
const F = Object.fromEntries(LANGS.map((l) => [l, flat(L[l])])) as Record<(typeof LANGS)[number], Record<string, string>>;

describe('locales (RC-166)', () => {
  it('rc166 the three languages have exactly the same keys', () => {
    for (const a of LANGS) {
      for (const b of LANGS) {
        if (a === b) continue;
        const missing = Object.keys(F[a]).filter((k) => !(k in F[b]));
        expect(missing, `keys in ${a} missing from ${b}`).toEqual([]);
      }
    }
  });

  it('rc166 the keys named in the review exist in every language', () => {
    const named = ['viewer.originalImages', 'viewer.preprocessedImages', 'segmentation.tools.brush',
      'segmentation.tools.eraser', 'segmentation.tools.fill', 'comparison.ndscTip', 'comparison.lfprTip',
      'comparison.bySize', 'comparison.detected', 'comparison.caveat', 'viewer.wlAuto', 'viewer.wlCenter',
      'viewer.wlWidth', 'viewer.wlOptimal', 'viewer.wlOptimalHint', 'viewer.wlReset', 'viewer.wlResetHint'];
    for (const l of LANGS) for (const k of named) expect(F[l][k], `${l} ${k}`).toBeTruthy();
  });

  it('rc166 the Spanish and German clinical texts carry their accents and umlauts', () => {
    const es = Object.values(L.es.clinical as Tree).join(' | ');
    const de = Object.values(L.de.clinical as Tree).join(' | ');
    // whole words written without their accent ("segmentaciones" is correct Spanish, "segmentacion" is not)
    for (const plain of ['investigacion', 'segmentacion', 'parcelacion', 'automaticamente', 'clasificacion']) {
      expect(es, plain).not.toMatch(new RegExp(`\\b${plain}\\b`, 'i'));
    }
    for (const plain of ['fuer', 'verfuegbar', 'laesion\\w*', 'auswaehlen', 'ausfuehren', 'laeuft']) {
      expect(de, plain).not.toMatch(new RegExp(`\\b${plain}\\b`, 'i'));
    }
    expect(es).toContain('investigación');
    expect(de).toContain('Läsion');
  });

  it('rc166 no performance figure, comparison or "Recommended" label for a research tool', () => {
    for (const l of LANGS) {
      const clinical = L[l].clinical as Tree;
      expect(clinical.recommended, l).toBeUndefined();
      const text = Object.values(clinical).join(' | ');
      expect(text, l).not.toMatch(/Dice\s*0\.\d|F1\s*0\.\d|outperform|supera|übertrifft|uebertrifft|state-of-the-art|última generación|ultima generacion|Modernstes/i);
      expect(text, l).not.toMatch(/LST-AI\s*\/\s*SAMSEG/);
    }
  });

  it('rc166 the regulatory status is stated in full in every language', () => {
    for (const l of LANGS) {
      const s = (L[l].clinical as Tree).researchOnly as string;
      expect(s, l).toMatch(/CE/);
      expect(s, l).toMatch(/FDA/);
    }
    expect((L.en.clinical as Tree).researchOnly).toMatch(/research use only/i);
    expect((L.es.clinical as Tree).researchOnly).toMatch(/^Solo investigación: no es un producto sanitario con marcado CE ni autorizado por la FDA/);
    expect((L.de.clinical as Tree).researchOnly).toMatch(/Forschung/);
  });

  it('rc166 a tool the installation does not offer reads "not enabled on this installation"', () => {
    expect((L.en.clinical as Tree).unavailable).toMatch(/not enabled on this installation/i);
    expect((L.es.clinical as Tree).unavailable).toBe('No activado en esta instalación');
    expect((L.de.clinical as Tree).unavailable).toMatch(/nicht aktiviert/);
  });

  it('rc166 the language configuration fixes no language (the user\'s choice is kept)', () => {
    const src = readFileSync(join(__dirname, 'config.ts'), 'utf8');
    expect(src).not.toMatch(/^\s*lng\s*:/m);
    expect(src).toMatch(/fallbackLng:\s*'en'/);
  });
});
