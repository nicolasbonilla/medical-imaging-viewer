/**
 * RC-164 (REQ-SAFE-083, PRB-038 §1 items 1-2): the hosting headers of firebase.json.
 *
 * After a release the old HTML asks for JS files that no longer exist (blank page) or runs the old client: every
 * response that is not a fingerprinted build file must be revalidated (`no-cache`), and only the fingerprinted files
 * of /assets/ may be cached for a year. Firebase Hosting matches header rules on the REQUEST path, before rewrites
 * (so /login, /app/... never matched the old "/index.html" rule and got the default max-age=3600). The two
 * Cache-Control rules here must not overlap, so the result does not depend on the order Hosting applies them in.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

interface Rule { source?: string; regex?: string; headers: { key: string; value: string }[] }
const hosting = JSON.parse(readFileSync(join(__dirname, '..', '..', '..', 'firebase.json'), 'utf8')).hosting as {
  headers: Rule[];
};

/** Firebase glob subset used here: "**" matches every path; anything else must be matched literally. */
function matches(rule: Rule, path: string): boolean {
  if (rule.regex) return new RegExp(rule.regex).test(path);
  if (rule.source === '**') return true;
  return rule.source === path;
}

function values(path: string, key: string): string[] {
  return hosting.headers.filter((r) => matches(r, path))
    .flatMap((r) => r.headers.filter((h) => h.key.toLowerCase() === key.toLowerCase()).map((h) => h.value));
}

const APP_PATHS = ['/', '/login', '/app', '/app/patients', '/app/patients/abc/viewer', '/index.html', '/app/research',
  '/vite.svg', '/intro.mp4', '/licenses/THIRD_PARTY.txt', '/models/flames/flames-fold0-2a10bb9d.onnx', '/a', '/as',
  '/asset', '/assets', '/assetsx/y.js', '/asse/t.js', '/b/assets/x.js'];
const FINGERPRINTED = ['/assets/index-BZs2EZWe.js', '/assets/index-CA8d2fJM.css',
  '/assets/ort-wasm-simd-threaded.asyncify-DGj6wBfM.wasm', '/assets/flamesInBrowser.worker-ieB5xWB3.js'];

describe('firebase.json hosting headers (RC-164)', () => {
  it('rc164 every page and every file that is not a fingerprinted build file is revalidated (no-cache)', () => {
    for (const p of APP_PATHS) {
      expect(values(p, 'Cache-Control'), p).toEqual(['no-cache']);
    }
  });

  it('rc164 only the fingerprinted /assets/ files are cached for a year, immutable', () => {
    for (const p of FINGERPRINTED) {
      expect(values(p, 'Cache-Control'), p).toEqual(['public, max-age=31536000, immutable']);
    }
  });

  it('rc164 no path gets two Cache-Control values (the result never depends on rule order)', () => {
    for (const p of [...APP_PATHS, ...FINGERPRINTED]) {
      expect(values(p, 'Cache-Control').length, p).toBe(1);
    }
  });

  it('rc164 security headers on every response: referrer, permissions, frame, type sniffing, isolation', () => {
    for (const p of ['/', '/login', ...FINGERPRINTED]) {
      expect(values(p, 'Referrer-Policy'), p).toEqual(['strict-origin-when-cross-origin']);
      const perms = values(p, 'Permissions-Policy');
      expect(perms.length, p).toBe(1);
      for (const feature of ['camera', 'microphone', 'geolocation', 'payment']) {
        expect(perms[0], `${p} ${feature}`).toContain(`${feature}=()`);
      }
      expect(values(p, 'X-Frame-Options'), p).toEqual(['DENY']);
      expect(values(p, 'X-Content-Type-Options'), p).toEqual(['nosniff']);
      expect(values(p, 'Cross-Origin-Opener-Policy'), p).toEqual(['same-origin']);
      expect(values(p, 'Cross-Origin-Embedder-Policy'), p).toEqual(['credentialless']);
    }
  });

  it('rc164 content security policy on every response, with the sources the app needs and nothing wider', () => {
    for (const p of ['/', '/login', ...FINGERPRINTED]) {
      // Report-Only until the viewer and the in-browser AI are checked in a browser (PRB-038 D2, owner decision).
      const csp = [...values(p, 'Content-Security-Policy'), ...values(p, 'Content-Security-Policy-Report-Only')];
      expect(csp.length, p).toBe(1);
      const dir = Object.fromEntries(csp[0].split(';').map((d) => d.trim()).filter(Boolean)
        .map((d) => { const [name, ...src] = d.split(/\s+/); return [name, src]; }));
      expect(dir['default-src']).toEqual(["'self'"]);
      expect(dir['script-src']).toEqual(["'self'", "'wasm-unsafe-eval'"]);   // onnxruntime-web; no 'unsafe-eval'
      expect(dir['object-src']).toEqual(["'none'"]);
      expect(dir['frame-ancestors']).toEqual(["'none'"]);
      expect(dir['base-uri']).toEqual(["'self'"]);
      expect(dir['worker-src']).toEqual(expect.arrayContaining(["'self'", 'blob:']));
      expect(dir['connect-src']).toEqual(expect.arrayContaining(["'self'", 'blob:', 'data:',
        'https://brain-mri-7bp6oqdu7a-uc.a.run.app', 'https://storage.googleapis.com']));
      for (const [name, sources] of Object.entries(dir)) {
        expect(sources, name).not.toContain('*');
        expect(sources, name).not.toContain('https:');
        if (name !== 'style-src') expect(sources, name).not.toContain("'unsafe-inline'");
      }
    }
  });

  it('rc164 the API origin of the CSP is the one the production build calls', () => {
    const env = readFileSync(join(__dirname, '..', '..', '.env.production'), 'utf8');
    const api = /^VITE_API_BASE_URL=(\S+)$/m.exec(env)?.[1];
    expect(api).toBeTruthy();
    const csp = [...values('/login', 'Content-Security-Policy'), ...values('/login', 'Content-Security-Policy-Report-Only')][0];
    expect(csp).toContain(new URL(api as string).origin);
  });
});
