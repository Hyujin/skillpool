import { chromium, request as playwrightRequest } from 'playwright';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { mkdir, writeFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { apiOrigin, isLiveRead, localFrontend, sanitizeLive } from './safety.mjs';
import * as fixtures from './fixtures.mjs';

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const base = localFrontend(process.env.SCREENSHOT_BASE_URL ?? 'http://127.0.0.1:5173');
const fixtureOnly = process.argv.includes('--fixtures-only');
const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? 'chrome';
if (!['chrome', 'msedge', 'chromium'].includes(channel)) throw new Error('Use chrome, msedge, or chromium.');
const viewports = [{ name: 'desktop', width: 1440, height: 1000 }, { name: 'compact-desktop', width: 1024, height: 900 },
  { name: 'tablet', width: 768, height: 1024 }, { name: 'mobile', width: 390, height: 844 }];
const runName = `run-${new Date().toISOString().replaceAll(/[:.]/g, '-')}`;
const output = resolve(frontend, 'screenshots', runName);
await mkdir(output, { recursive: true });
const results = [];
const blocked = [];
const live = new Map();
let token;
let liveAvailable = false;

const heading = (page, name) => page.getByRole('heading', { name, exact: true });
const click = (page, name) => page.getByRole('button', { name, exact: true }).click();
const tab = (page, name) => page.getByRole('tab', { name, exact: true }).click();
async function openProject(page) {
  await page.getByRole('button', { name: 'Open workspace', exact: true }).first().click();
  await page.getByRole('region', { name: 'Project workspace', exact: true }).waitFor();
}
async function generate(page) {
  await click(page, 'Find Suitable Employees');
  await heading(page, 'Eligible candidates').waitFor();
}

// The only live POST is password verification; it returns a token without writing records.
// The helper's stdout is consumed privately and is never logged or written to a file.
if (!fixtureOnly) {
  const python = process.env.SCREENSHOT_PYTHON ?? resolve(frontend, '../backend/.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  try {
    const { stdout } = await promisify(execFile)(python, ['-B', resolve(frontend, 'scripts/screenshots/demo-login.py')], { maxBuffer: 65536, windowsHide: true });
    const credentials = JSON.parse(stdout);
    token = credentials.token;
    const api = await playwrightRequest.newContext({ baseURL: apiOrigin, extraHTTPHeaders: { Authorization: `Bearer ${token}` }, timeout: 20000 });
    try {
      for (const path of ['/auth/me', '/manager/projects', '/skills', '/skills/me', '/certifications/me', '/projects/me']) {
        if (!isLiveRead('GET', apiOrigin + path)) throw new Error('Unsafe live request');
        const response = await api.get(path, { maxRedirects: 0 });
        if (!response.ok()) throw new Error('Live read failed');
        live.set(path, sanitizeLive(path, await response.json(), credentials.employee_id));
      }
      if (!live.get('/manager/projects').some(p => p.staffing.length)) throw new Error('No accessible demo planning project');
      liveAvailable = true;
      console.log('Authorized demo login and six allowlisted read-only API snapshots verified; identities pseudonymized.');
    } finally { await api.dispose(); }
  } catch {
    // Do not print raw errors: subprocess output and HTTP headers may contain secrets.
    results.push({ group: 'Live verification', state: 'live-preflight', source: 'live', status: 'unavailable', reason: 'Demo authentication or allowlisted reads failed. Check backend and secure credential configuration.' });
    console.log('Live preflight unavailable; continuing with explicitly labeled fictional fixtures.');
    token = undefined;
  }
}

const scenarios = [];
const add = (group, state, options = {}) => scenarios.push({ group, state, source: 'fixture', route: '/manager', ...options });
for (const [state, section] of [['project-list', null], ['project-overview', 'Overview'], ['project-requirements', 'Requirements'], ['project-staffing', 'Staffing']]) {
  add('Manager live snapshot', state, { source: 'live', section, ready: page => section ? heading(page, section === 'Overview' ? 'Project summary' : section === 'Requirements' ? 'Saved requirements' : 'Suitable employees') : heading(page, 'My projects') });
}
add('Employee live snapshot', 'employee-dashboard', { source: 'live', route: '/dashboard', ready: page => heading(page, 'My Profile') });
add('Authentication', 'login', { route: '/login', ready: page => heading(page, 'SkillPool') });
for (const state of ['empty', 'loading', 'error']) add('Manager list states', `manager-${state}`, { mode: state, ready: page => state === 'empty' ? heading(page, 'Plan your first project') : state === 'error' ? page.getByRole('alert') : page.getByRole('status') });
add('Project editor', 'project-create', { action: page => click(page, '+ Create project'), ready: page => heading(page, 'Create project') });
add('Project editor', 'project-edit', { section: 'Requirements', action: page => click(page, 'View & edit'), ready: page => heading(page, 'Edit project') });
add('Staffing', 'staffing-criteria', { section: 'Staffing', ready: page => page.getByLabel('Required allocation (%)') });
for (const variant of ['populated', 'near-only', 'empty', 'missing']) add('Candidate comparison', `recommendations-${variant}`, { section: 'Staffing', variant, action: generate, ready: page => heading(page, 'Eligible candidates') });
add('Candidate comparison', 'recommendations-expanded-evidence', { section: 'Staffing', action: async page => {
  await generate(page);
  for (const summary of await page.locator('.candidate-evidence summary').all()) await summary.click();
}, ready: page => heading(page, 'Score breakdown').first() });
add('Staffing', 'staffing-collapsed', { section: 'Staffing', action: async page => { await generate(page); await click(page, 'Collapse staffing'); }, ready: page => page.getByRole('button', { name: 'Expand staffing' }) });
for (const mode of ['loading', 'error', 'stale']) add('Staffing request states', `staffing-${mode}`, { section: 'Staffing', recommendationMode: mode,
  action: page => click(page, 'Find Suitable Employees'), ready: page => mode === 'loading' ? page.getByText(/Checking skills/) : page.getByRole('alert') });
for (const mode of ['ready', 'loading', 'available', 'unavailable']) add('AI Analyst', `analyst-${mode}`, { section: 'Staffing', analysisMode: mode, action: async page => {
  await generate(page);
  if (mode !== 'ready') { await click(page, 'Who is the closest match?'); await click(page, 'Send'); }
  if (mode === 'available') {
    const timeline = page.getByRole('log', { name: 'Staffing conversation' });
    for (let turn = 2; turn <= 4; turn++) {
      await timeline.getByRole('article', { name: 'Gemma response' }).nth(turn - 2).waitFor();
      await page.getByLabel('Ask about staffing').fill(`Explain staffing requirement ${turn}`);
      await click(page, 'Send');
    }
    await timeline.getByRole('article', { name: 'Gemma response' }).nth(3).waitFor();
    const layout = await timeline.evaluate(element => ({
      scrollable: element.scrollHeight > element.clientHeight && getComputedStyle(element).overflowY === 'auto',
      nested: [...element.querySelectorAll('*')].some(child =>
        /^(auto|scroll)$/.test(getComputedStyle(child).overflowY)),
      composerOutside: !element.querySelector('textarea'),
      fits: element.getBoundingClientRect().right <= window.innerWidth,
    }));
    if (!layout.scrollable || layout.nested || !layout.composerOutside || !layout.fits) {
      throw new Error('Staffing conversation failed the timeline layout check.');
    }
  }
}, ready: page => mode === 'ready' ? page.getByLabel('Ask about staffing')
  : mode === 'loading' ? page.getByText('Gemma is reviewing staffing evidence…')
  : page.getByRole('log', { name: 'Staffing conversation' }) });
for (const mode of ['populated', 'empty', 'loading', 'error']) add('Employee states', `employee-${mode}`, { route: '/dashboard', employeeMode: mode,
  ready: page => mode === 'loading' ? page.getByText('Loading your skills...', { exact: true }) : mode === 'empty' ? page.getByText('No skills registered yet.', { exact: true }) : mode === 'error' ? page.getByRole('alert').first() : heading(page, 'My Skills') });
add('Employee states', 'employee-role-dashboard', { route: '/manager', employeeRole: 'employee', ready: page => heading(page, 'My Profile') });
for (const [state, panel, button] of [
  ['employee-add-skill', 'My Skills', '+ Add Skill'], ['employee-edit-skill', 'My Skills', 'Edit'],
  ['employee-add-certification', 'Certifications', '+ Add Certification'], ['employee-edit-certification', 'Certifications', 'Edit'],
  ['employee-add-experience', 'Project Experience', '+ Add Project'], ['employee-edit-experience', 'Project Experience', 'Edit'],
]) add('Employee dialogs', state, { route: '/dashboard', action: async page => {
  const article = page.locator('article').filter({ has: heading(page, panel) });
  await article.getByRole('button', { name: button, exact: true }).first().click();
}, ready: page => page.getByRole('dialog') });
add('Employee states', 'employee-skills-expanded', { route: '/dashboard', action: page => page.locator('article').filter({ has: heading(page, 'My Skills') }).getByRole('button', { name: 'Load More', exact: true }).click(), ready: page => page.getByRole('button', { name: 'Collapse', exact: true }) });

const browser = await chromium.launch({ ...(channel === 'chromium' ? {} : { channel }), headless: true, args: ['--no-proxy-server'] });
try {
  for (const viewport of viewports) {
    for (const scenario of scenarios) {
      if (scenario.source === 'live' && !liveAvailable) {
        results.push({ group: scenario.group, state: scenario.state, source: 'live', viewport: viewport.name, width: viewport.width, status: 'skipped', reason: fixtureOnly ? 'Fixtures-only run requested.' : 'Live preflight unavailable.' });
        continue;
      }
      const context = await browser.newContext({ viewport: { width: viewport.width, height: viewport.height }, deviceScaleFactor: 1,
        locale: 'en-US', timezoneId: 'UTC', reducedMotion: 'reduce', colorScheme: 'light', serviceWorkers: 'block' });
      context.setDefaultTimeout(10000);
      const page = await context.newPage();
      await page.clock.setFixedTime(new Date('2026-11-17T12:00:00Z'));
      const gates = [];
      const errors = [];
      page.on('pageerror', () => errors.push('Application runtime error'));
      const json = (route, data, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(data) });
      await context.addInitScript(({ sessionToken, signedIn }) => {
        if (signedIn) sessionStorage.setItem('skillpool_access_token', sessionToken);
      }, { sessionToken: scenario.source === 'live' ? token : 'fictional-screenshot-session', signedIn: scenario.route !== '/login' });
      await context.route('**/*', async route => {
        const req = route.request();
        const url = new URL(req.url());
        if (url.origin === base && req.method() === 'GET') return route.continue();
        if (url.origin !== apiOrigin) { blocked.push('External request blocked'); return route.abort(); }
        const path = url.pathname;
        if (path === '/employees/me/files' && req.method() === 'GET') return json(route, []); // Never fetch avatar images.
        if (scenario.source === 'live') {
          if (!isLiveRead(req.method(), req.url()) || !live.has(path)) { blocked.push('Live request outside allowlist'); return route.abort(); }
          return json(route, live.get(path)); // Preflight snapshot contains only sanitized GET responses.
        }
        if (path === '/auth/me' && req.method() === 'GET') return json(route, { ...fixtures.employee, role: scenario.employeeRole ?? 'manager' });
        if (path === '/skills' && req.method() === 'GET') return json(route, fixtures.catalog);
        if (path === '/manager/projects' && req.method() === 'GET') {
          if (scenario.mode === 'loading') await new Promise(resolveGate => gates.push(resolveGate));
          return scenario.mode === 'error' ? json(route, { detail: 'Demo service unavailable. Try again later.' }, 503) : json(route, scenario.mode === 'empty' ? [] : [fixtures.project, { ...fixtures.project, id: 8, name: 'Fictional Service Reliability', status: 'Active' }]);
        }
        if (['/skills/me', '/certifications/me', '/projects/me'].includes(path) && req.method() === 'GET') {
          if (scenario.employeeMode === 'loading') await new Promise(resolveGate => gates.push(resolveGate));
          const value = path === '/skills/me' ? fixtures.skills : path === '/certifications/me' ? fixtures.certifications : fixtures.experience;
          return scenario.employeeMode === 'error' ? json(route, { detail: 'Fictional service failure' }, 503) : json(route, scenario.employeeMode === 'empty' ? [] : value);
        }
        if (path === '/manager/projects/7/recommendations' && req.method() === 'POST') {
          if (scenario.recommendationMode === 'loading') await new Promise(resolveGate => gates.push(resolveGate));
          if (scenario.recommendationMode === 'error') return json(route, { detail: 'Demo matching service unavailable.' }, 503);
          if (scenario.recommendationMode === 'stale') return json(route, { detail: 'Project version changed.' }, 409);
          return json(route, fixtures.recommendations(scenario.variant));
        }
        if (path === '/manager/projects/7/analyst/turns' && req.method() === 'POST') {
          const body = req.postDataJSON();
          if (scenario.analysisMode === 'loading' && !body.automatic) await new Promise(resolveGate => gates.push(resolveGate));
          return json(route, { project_id: 7, project_version: body.expected_version,
            workforce_fingerprint: body.workforce_fingerprint, criteria_fingerprint: body.criteria_fingerprint,
            client_turn_id: body.client_turn_id, conversation_id: 'fixture-conversation', message_id: body.client_turn_id,
            status: scenario.analysisMode === 'unavailable' ? 'unavailable' : 'answered',
            summary: scenario.analysisMode === 'unavailable' ? 'Gemma is unavailable right now.' : 'Fictional evidence favors the highest-ranked eligible candidate.',
            details: ['The candidate meets the recorded role skills and has sufficient minimum capacity.'],
            suggested_next_steps: ['What skills are missing?'], scenario_allocation: null });
        }
        // Every create/edit/delete/upload is blocked, including accidental form submissions.
        blocked.push('Mutation or unrecognized API request blocked');
        return json(route, { detail: 'Screenshot safety policy blocked this request.' }, 403);
      });
      const filename = `${scenario.source}-${scenario.state}-${viewport.name}-${viewport.width}.png`;
      try {
        await page.goto(base + scenario.route, { waitUntil: 'domcontentloaded' });
        if (scenario.route !== '/login' && scenario.mode !== 'loading' && scenario.employeeMode !== 'loading') {
          // These stable markers mean the protected route has completed session restoration.
          await page.locator('main.manager-page, main.dashboard-page').waitFor();
        }
        if (scenario.section) { await openProject(page); await tab(page, scenario.section); }
        if (scenario.action) await scenario.action(page);
        await scenario.ready(page).waitFor({ state: 'visible' });
        if ((scenario.route === '/dashboard' || scenario.employeeRole) && scenario.employeeMode !== 'loading') {
          await page.getByText('Loading your skills...', { exact: true }).waitFor({ state: 'hidden' });
          await page.getByText('Loading certifications...', { exact: true }).waitFor({ state: 'hidden' });
          await page.getByText('Loading project experience...', { exact: true }).waitFor({ state: 'hidden' });
        }
        await page.evaluate(async () => {
          await document.fonts.ready;
          await Promise.all([...document.images].map(image => image.complete ? Promise.resolve() : new Promise(resolveImage => { image.onload = image.onerror = resolveImage; })));
          await new Promise(resolveFrame => requestAnimationFrame(() => requestAnimationFrame(resolveFrame)));
        });
        // Freeze displayed time without blocking React's asynchronous effects/timers.
        // Login fields are empty; password inputs are masked as an additional safeguard.
        await page.addStyleTag({ content: '*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}' });
        if (errors.length) throw new Error('Application runtime error');
        const documentWidth = await page.evaluate(() => document.documentElement.scrollWidth);
        const png = await page.screenshot({ path: resolve(output, filename), fullPage: true, animations: 'disabled', caret: 'hide', mask: [page.locator('input[type="password"]')] });
        const imageWidth = png.readUInt32BE(16);
        const imageHeight = png.readUInt32BE(20);
        results.push({ group: scenario.group, state: scenario.state, route: scenario.route, source: scenario.source, viewport: viewport.name, width: viewport.width,
          imageWidth, imageHeight, horizontalOverflow: Math.max(0, documentWidth - viewport.width, imageWidth - viewport.width), status: 'captured', filename });
        console.log(`Captured ${scenario.source}/${scenario.state} ${viewport.width}px`);
      } catch {
        results.push({ group: scenario.group, state: scenario.state, route: scenario.route, source: scenario.source, viewport: viewport.name, width: viewport.width, status: 'failed', reason: 'Expected UI did not stabilize or a browser/application error occurred. No raw error or response was saved.' });
        console.log(`Unavailable ${scenario.source}/${scenario.state} ${viewport.width}px`);
      } finally {
        gates.forEach(release => release());
        await context.close();
      }
    }
  }
} finally { token = undefined; await browser.close(); }

const escape = value => String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const captured = results.filter(r => r.status === 'captured');
const failures = results.filter(r => !['captured', 'skipped'].includes(r.status));
const layoutWarnings = captured.filter(r => r.horizontalOverflow > 0);
const manifest = { run: runName, frontend: base, viewports, screenshots: captured.length, liveAvailable, blockedRequests: blocked.length, layoutWarnings: layoutWarnings.length, results };
await writeFile(resolve(output, 'manifest.json'), JSON.stringify(manifest, null, 2));
function gallery(prefix = '') {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SkillPool UI screenshots</title><style>
body{font:14px system-ui;background:#f3f6fa;color:#172c43;margin:0;padding:24px;line-height:1.5}header{max-width:1440px;margin:0 auto 24px}h1{font-size:26px}label{display:inline-flex;gap:8px;margin:8px 16px 8px 0}select{padding:8px;border:1px solid #cbd5e1;border-radius:6px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:20px;max-width:1440px;margin:auto}article{background:white;border:1px solid #dce4ed;border-radius:10px;padding:16px;min-width:0}img{display:block;width:100%;height:260px;object-fit:contain;object-position:top;background:#f8fafc}h2{font-size:16px;overflow-wrap:anywhere}small{color:#52687d}a{color:#176b64}[hidden]{display:none!important}.notice{background:#fff7e8;padding:12px;border-radius:8px}a:focus-visible,select:focus-visible{outline:3px solid #3d9eaf;outline-offset:3px}</style></head><body><header><h1>SkillPool UI screenshots</h1><p>${captured.length} screenshots · ${escape(runName)}. Live snapshots are read-only and pseudonymized; fixture states are fictional. No live saves or AI inference were performed.</p><label>Page / area<select id="group"><option value="">All pages</option>${[...new Set(results.map(r => r.group))].map(g => `<option>${escape(g)}</option>`).join('')}</select></label><label>Viewport<select id="viewport"><option value="">All widths</option>${viewports.map(v => `<option value="${v.name}">${v.name} (${v.width}px)</option>`).join('')}</select></label><label>Source<select id="source"><option value="">All sources</option><option value="live">Live snapshot</option><option value="fixture">Fictional fixture</option></select></label>${layoutWarnings.length ? `<p class="notice">${layoutWarnings.length} screenshots reveal horizontal overflow in the existing UI. Full-page images preserve it; the application was not modified.</p>` : ''}${failures.length ? `<p class="notice">${failures.length} unavailable captures. See entries below and manifest.json.</p>` : ''}<p><a href="${prefix}manifest.json">Capture manifest</a></p></header><main>${results.map(r => `<article data-group="${escape(r.group)}" data-viewport="${escape(r.viewport)}" data-source="${escape(r.source)}"><small>${escape(r.group)} · ${escape(r.source)} · ${escape(r.viewport)}</small><h2>${escape(r.state)}</h2>${r.filename ? `<a href="${prefix}${r.filename}"><img loading="lazy" src="${prefix}${r.filename}" alt="${escape(r.state)} at ${r.width}px"></a><p>${r.width}px viewport · ${r.imageWidth}x${r.imageHeight} full page · ${escape(r.route)}</p>${r.horizontalOverflow ? `<p class="notice">Horizontal overflow: ${r.horizontalOverflow}px</p>` : ''}` : `<p>${escape(r.status)}: ${escape(r.reason)}</p>`}</article>`).join('')}</main><script>const controls=['group','viewport','source'];function filter(){for(const card of document.querySelectorAll('article'))card.hidden=controls.some(key=>document.getElementById(key).value&&card.dataset[key]!==document.getElementById(key).value)}for(const key of controls)document.getElementById(key).addEventListener('change',filter)</script></body></html>`;
}
await writeFile(resolve(output, 'index.html'), gallery());
await writeFile(resolve(frontend, 'screenshots/index.html'), gallery(`${runName}/`));
console.log(`Finished: ${captured.length} screenshots, ${failures.length} failures, ${results.filter(r => r.status === 'skipped').length} skipped. Index: frontend/screenshots/index.html`);
if (failures.length || blocked.length) process.exitCode = 1;
