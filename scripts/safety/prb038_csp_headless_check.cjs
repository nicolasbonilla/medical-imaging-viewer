// PRB-038 / RC-164: load the built app's sign-in page in headless Edge with the hosting headers of firebase.json and
// the CSP ENFORCED, and record every CSP violation, console error and the result of capability probes.
// The production API host is mapped to an unreachable address in the browser, so nothing reaches the real server
// (the sign-in page asks the server whether self-registration is open). Run `npx vite build` in frontend/ first.
// Usage: node scripts/safety/prb038_csp_headless_check.cjs <repo root> <out.json>
const http = require('http'), fs = require('fs'), path = require('path'), { spawn } = require('child_process');
const root = process.argv[2], out = process.argv[3];
const WS = require(path.join(root, 'frontend', 'node_modules', 'ws'));
const fb = JSON.parse(fs.readFileSync(path.join(root, 'firebase.json'), 'utf8')).hosting;
const dist = path.join(root, 'frontend', 'dist');
const WORKER_FILE = fs.readdirSync(path.join(dist, 'assets')).find((n) => /^flamesInBrowser\.worker-.*\.js$/.test(n));
const WASM_FILE = fs.readdirSync(path.join(dist, 'assets')).find((n) => /^ort-wasm-simd-threaded\.asyncify-.*\.wasm$/.test(n));
const glob = (g, p) => g === '**' || p === g;
function headersFor(p) {
  const h = {};
  for (const r of fb.headers) {
    const m = r.regex ? new RegExp(r.regex).test(p) : glob(r.source, p);
    if (m) for (const kv of r.headers) h[kv.key] = kv.value;
  }
  const ro = h['Content-Security-Policy-Report-Only'];
  if (ro) { delete h['Content-Security-Policy-Report-Only']; h['Content-Security-Policy'] = ro; }  // enforce for the test
  return h;
}
const types = { '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.html': 'text/html',
  '.wasm': 'application/wasm', '.svg': 'image/svg+xml', '.json': 'application/json', '.mp4': 'video/mp4', '.onnx': 'application/octet-stream' };
const server = http.createServer((req, res) => {
  const p = decodeURIComponent(req.url.split('?')[0]);
  let f = path.join(dist, p);
  if (!f.startsWith(dist) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(dist, 'index.html');
  res.writeHead(200, { 'Content-Type': types[path.extname(f)] || 'application/octet-stream', ...headersFor(p) });
  fs.createReadStream(f).pipe(res);
});
const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const prof = fs.mkdtempSync(path.join(require('os').tmpdir(), 'prb038-edge-'));
server.listen(4199, '127.0.0.1', () => {
  const edge = spawn(EDGE, ['--headless=new', '--remote-debugging-port=9339', `--user-data-dir=${prof}`, '--no-first-run',
    '--disable-extensions', '--enable-unsafe-swiftshader',
    '--host-resolver-rules=MAP brain-mri-7bp6oqdu7a-uc.a.run.app 127.0.0.1:9', 'about:blank'], { stdio: 'ignore' });
  const finish = (result) => {
    fs.writeFileSync(out, JSON.stringify(result, null, 2));
    try { process.kill(edge.pid); } catch (e) {}
    server.close();
    setTimeout(() => { try { fs.rmSync(prof, { recursive: true, force: true }); } catch (e) {} process.exit(0); }, 1500);
  };
  const tryConnect = (n) => http.get('http://127.0.0.1:9339/json/list', (r) => {
    let b = ''; r.on('data', (c) => b += c); r.on('end', () => {
      const page = JSON.parse(b).find((t) => t.type === 'page');
      const ws = new WS(page.webSocketDebuggerUrl);
      let id = 0; const pending = {}; const events = { violations: [], console: [], exceptions: [], log: [] };
      const send = (method, params = {}) => new Promise((ok) => { const i = ++id; pending[i] = ok; ws.send(JSON.stringify({ id: i, method, params })); });
      ws.on('message', (m) => {
        const d = JSON.parse(m);
        if (d.id && pending[d.id]) { pending[d.id](d.result || d); delete pending[d.id]; return; }
        if (d.method === 'Runtime.consoleAPICalled') events.console.push({ type: d.params.type, text: d.params.args.map((a) => a.value ?? a.description).join(' ') });
        if (d.method === 'Runtime.exceptionThrown') events.exceptions.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
        if (d.method === 'Log.entryAdded') events.log.push({ level: d.params.entry.level, source: d.params.entry.source, text: d.params.entry.text, url: d.params.entry.url });
      });
      ws.on('open', async () => {
        await send('Runtime.enable'); await send('Log.enable'); await send('Page.enable');
        await send('Page.addScriptToEvaluateOnNewDocument', { source:
          "window.__csp=[];document.addEventListener('securitypolicyviolation',e=>window.__csp.push({directive:e.violatedDirective,blocked:e.blockedURI,source:e.sourceFile}));" });
        await send('Page.navigate', { url: 'http://localhost:4199/login' });
        await new Promise((ok) => setTimeout(ok, 9000));   // the app prefetches the viewer chunks when idle (about 4 s)
        const probe = await send('Runtime.evaluate', { awaitPromise: true, returnByValue: true, expression: `const WORKER_FILE = ${JSON.stringify(WORKER_FILE)}; const WASM_FILE = ${JSON.stringify(WASM_FILE)}; (async () => {
          const r = {};
          r.title = document.title; r.loginForm = !!document.querySelector('input[type=password]');
          r.headersReadable = performance.getEntriesByType('resource').length;
          try { const c = document.createElement('canvas'); r.webgl2 = !!c.getContext('webgl2'); } catch (e) { r.webgl2 = 'error ' + e.message; }
          try { const w = new Worker(URL.createObjectURL(new Blob(['postMessage(7)'], { type: 'text/javascript' })));
                r.blobWorker = await new Promise((ok) => { w.onmessage = (e) => ok(e.data === 7); w.onerror = () => ok(false); setTimeout(() => ok('timeout'), 3000); }); } catch (e) { r.blobWorker = 'error ' + e.message; }
          try { const bytes = new Uint8Array([0,97,115,109,1,0,0,0]); await WebAssembly.instantiate(bytes); r.wasmInstantiate = true; } catch (e) { r.wasmInstantiate = 'error ' + e.message; }
          try { const m = await WebAssembly.compileStreaming(fetch('/assets/' + WASM_FILE)); r.ortWasmCompile = m instanceof WebAssembly.Module; } catch (e) { r.ortWasmCompile = 'error ' + e.message; }

          try { const f = await fetch('data:application/octet-stream;base64,AAEC'); r.fetchData = (await f.arrayBuffer()).byteLength === 3; } catch (e) { r.fetchData = 'error ' + e.message; }
          try { const u = URL.createObjectURL(new Blob([new Uint8Array([1,2])])); const f = await fetch(u); r.fetchBlob = (await f.arrayBuffer()).byteLength === 2; } catch (e) { r.fetchBlob = 'error ' + e.message; }
          try { r.newFunction = new Function('return 1')() === 1; } catch (e) { r.newFunction = 'blocked: ' + e.name; }
          try { const mw = new Worker('/assets/' + WORKER_FILE, { type: 'module' }); r.moduleWorker = await new Promise((ok) => { mw.onerror = (e) => ok('error ' + (e.message || 'load failed')); setTimeout(() => ok('started, no error in 3 s'), 3000); }); mw.terminate(); } catch (e) { r.moduleWorker = 'error ' + e.message; }
          r.resources = performance.getEntriesByType('resource').map((x) => x.name.replace(location.origin, '')).filter((n) => /assets|fonts/.test(n)).length;
          r.violations = window.__csp;
          return r; })()` });
        finish({ executed: new Date().toISOString(), url: 'http://localhost:4199/login', csp_enforced_for_test: headersFor('/login')['Content-Security-Policy'],
          probe: probe.result && probe.result.value, events });
      });
    });
  }).on('error', () => n > 0 ? setTimeout(() => tryConnect(n - 1), 500) : finish({ error: 'Edge did not start' }));
  setTimeout(() => tryConnect(30), 1500);
});
