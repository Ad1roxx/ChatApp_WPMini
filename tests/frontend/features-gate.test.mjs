/**
 * Rubric coverage (S8) is shown only when the server says it is on, in a real browser
 * with every server route stubbed (the same way as coverage-report.test.mjs).
 *
 * OFF, and while /api/features fails: no coverage reports, no criteria panel, no rubric
 * badge or action, and not one request to any S8 route. ON: both sections, each marked
 * "Experimental".
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const PORT = 5197;
const SERVER = 'http://stubbed.invalid';
const ME = 'aaaaaaaaaaaaaaaaaaaaaaaa';
const OTHER = 'b'.repeat(24);
const MID = 'dddddddddddddddddddddddd';
const ASSIGNMENT = 'eeeeeeeeeeeeeeeeeeeeeee2';
const mentorUser = { _id: ME, displayName: 'Meera Iyer', email: 'm@x.invalid', role: 'mentor', photoURL: '' };
const student = { _id: OTHER, displayName: 'Sana Rao', email: 's@x.invalid', role: 'student', photoURL: '' };

// Every S8 route the UI can call.
const isS8 = (method, p) =>
  /\/coverage-reports(\/|$)/.test(p) ||
  /^\/api\/assignments\/[^/]+\/criteria(\/|$)/.test(p) ||
  /^\/api\/submissions\/[^/]+\/coverage$/.test(p) ||
  (method === 'PATCH' && /^\/api\/assignments\/[^/]+\/files\/[^/]+$/.test(p));

let vite;
let browser;

async function waitForVite() {
  for (let i = 0; i < 120; i++) {
    try {
      if ((await fetch(`http://localhost:${PORT}`)).ok) return;
    } catch {
      // not yet
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error('Vite did not start');
}

test.before(async () => {
  vite = spawn(process.execPath, [path.join(ROOT, 'node_modules/vite/bin/vite.js'), '--port', String(PORT), '--strictPort'], {
    cwd: ROOT,
    stdio: 'ignore',
    env: { ...process.env, VITE_DEV_USER_ID: ME, VITE_SERVER_URL: SERVER }
  });
  await waitForVite();
  browser = await chromium.launch();
});

test.after(async () => {
  await browser?.close();
  if (process.platform === 'win32') spawnSync('taskkill', ['/PID', String(vite.pid), '/T', '/F'], { stdio: 'ignore' });
  else vite?.kill();
});

/** `features`: 'on', 'off' or 'error' (a 500) is what /api/features answers. */
async function open({ features, startPath }) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
  const page = await context.newPage();
  page.setDefaultTimeout(30000);
  page.setDefaultNavigationTimeout(180000);
  const seen = { requests: [], pageErrors: [] };
  page.on('pageerror', (e) => seen.pageErrors.push(e.message));

  const cors = {
    'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*',
    'access-control-expose-headers': '*'
  };
  const json = (route, body, code = 200) =>
    route.fulfill({ status: code, contentType: 'application/json', headers: cors, body: JSON.stringify(body) });
  const mentorship = { _id: MID, status: 'active', topic: 'Backend', createdAt: new Date().toISOString(), student, mentor: mentorUser };
  const due = new Date(Date.now() + 864e5).toISOString();
  const files = [
    { fileId: 'fffffffffffffffffffffff1', name: 'marking-grid.pdf', size: 2048, rubric: { isRubric: true, shared: false } },
    { fileId: 'fffffffffffffffffffffff2', name: 'notes.pdf', size: 1024, rubric: { isRubric: false, shared: false } }
  ];

  await page.route(`${SERVER}/**`, async (route) => {
    const request = route.request();
    const p = new URL(request.url()).pathname;
    const method = request.method();
    if (method === 'OPTIONS') return route.fulfill({ status: 204, headers: cors });
    if (p.startsWith('/socket.io')) return route.abort();
    seen.requests.push({ method, path: p });

    if (p === '/api/auth/login') return json(route, mentorUser);
    if (p === '/api/features') {
      if (features === 'error') return json(route, { error: 'boom' }, 500);
      // 'slow': on, but only after a wait, so the page is seen while it does not yet know.
      if (features === 'slow') {
        seen.featuresAsked = true;
        await new Promise((resolve) => { seen.answerFeatures = resolve; });
      }
      return json(route, { rubricCoverage: features === 'on' || features === 'slow' });
    }
    if (isS8(method, p)) {
      if (features !== 'on' && features !== 'slow') return json(route, { error: 'Rubric coverage is turned off on this server' }, 404);
      if (/\/criteria$/.test(p)) return json(route, { sets: [] });
      return json(route, { reports: [] });
    }
    if (p === '/api/mentorships') return json(route, [mentorship]);
    if (p === `/api/mentorships/${MID}/assignments`) {
      return json(route, [{
        _id: 'eeeeeeeeeeeeeeeeeeeeeee1', status: 'submitted', student, text: 'Attached.', attachments: [], history: [],
        assignment: { _id: ASSIGNMENT, title: 'Design rate limiting', instructions: '', dueAt: due, mentor: mentorUser, attachments: files }
      }]);
    }
    if (p === '/api/assignments') {
      return json(route, {
        set: [{ _id: ASSIGNMENT, title: 'Design rate limiting', dueAt: due, summary: { total: 1, handedIn: 0, toReview: 0, overdue: 0, drafts: 0, accepted: 0 } }],
        mine: []
      });
    }
    if (p === `/api/assignments/${ASSIGNMENT}`) {
      return json(route, { _id: ASSIGNMENT, title: 'Design rate limiting', instructions: '', dueAt: due, attachments: files, submissions: [] });
    }
    if (p === `/api/assignments/${ASSIGNMENT}/files`) return json(route, { attachments: files });
    return json(route, []);
  });

  await page.goto(`http://localhost:${PORT}${startPath}`, { timeout: 180000 });
  return { page, seen, close: () => context.close() };
}

const s8Requests = (seen) => seen.requests.filter((r) => isS8(r.method, r.path));

async function openAssignment(page) {
  await page.getByRole('button', { name: 'See each student' }).click();
  await page.getByRole('button', { name: 'notes.pdf', exact: true }).waitFor();
}

for (const features of ['off', 'error']) {
  test(`features ${features}: the mentorship page has no coverage reports and calls no S8 route`, async () => {
    const t = await open({ features, startPath: `/mentorships/${MID}` });
    const { page, seen } = t;
    await page.getByRole('heading', { name: 'Assignments' }).waitFor();
    await page.waitForTimeout(500);
    assert.ok(seen.requests.some((r) => r.path === '/api/features'), 'the page asked the server');
    assert.equal(await page.getByRole('heading', { name: 'Coverage reports' }).count(), 0);
    assert.equal(await page.getByRole('button', { name: 'Draft a report' }).count(), 0);
    assert.equal(await page.getByLabel('Experimental feature').count(), 0);
    assert.deepEqual(s8Requests(seen), []);
    await t.close();
  });

  test(`features ${features}: the assignments page has no criteria panel, rubric badge or rubric action, and the other file features stay`, async () => {
    const t = await open({ features, startPath: '/assignments' });
    const { page, seen } = t;
    await openAssignment(page);
    await page.waitForTimeout(500);

    assert.equal(await page.getByRole('region', { name: 'Rubric criteria' }).count(), 0);
    assert.equal(await page.getByText('Read criteria from the rubric').count(), 0);
    assert.equal(await page.getByText(/^Rubric ·/).count(), 0);
    for (const name of ['Mark as rubric', 'Unmark rubric', 'Share with students', 'Stop sharing']) {
      assert.equal(await page.getByRole('button', { name }).count(), 0, `${name} was offered`);
    }
    // The ordinary file features are still there.
    await page.getByRole('button', { name: 'marking-grid.pdf', exact: true }).waitFor();
    await page.getByRole('button', { name: 'Attach files' }).waitFor();
    await page.getByText('Scanned pages, images and screenshots are read automatically; handwriting is not.').waitFor();
    assert.deepEqual(s8Requests(seen), []);
    await t.close();
  });
}

test('until the server answers, S8 is hidden and nothing calls it; then it shows', async () => {
  const t = await open({ features: 'slow', startPath: `/mentorships/${MID}` });
  const { page, seen } = t;
  await page.getByRole('heading', { name: 'Assignments' }).waitFor();
  await page.waitForTimeout(1000);
  assert.ok(seen.featuresAsked && seen.answerFeatures, 'the answer is still held back');
  assert.equal(await page.getByRole('heading', { name: 'Coverage reports' }).count(), 0, 'hidden while not known');
  assert.deepEqual(s8Requests(seen), [], 'no S8 call while not known');
  seen.answerFeatures();
  await page.getByRole('heading', { name: 'Coverage reports' }).waitFor();
  await t.close();
});

test('features on: both sections render, each marked Experimental', async () => {
  const t = await open({ features: 'on', startPath: `/mentorships/${MID}` });
  const { page, seen } = t;
  await page.getByRole('heading', { name: 'Coverage reports' }).waitFor();
  const badge = page.getByLabel('Experimental feature');
  assert.equal(await badge.count(), 1);
  assert.equal((await badge.innerText()).trim(), 'Experimental');
  assert.match(await badge.getAttribute('title'), /experimental/i);
  assert.ok(s8Requests(seen).length > 0, 'the section loaded its reports');
  await t.close();

  const u = await open({ features: 'on', startPath: '/assignments' });
  await openAssignment(u.page);
  const panel = u.page.getByRole('region', { name: 'Rubric criteria' });
  await panel.waitFor();
  const panelBadge = panel.getByLabel('Experimental feature');
  assert.equal(await panelBadge.count(), 1);
  assert.equal((await panelBadge.innerText()).trim(), 'Experimental');
  await u.page.getByText('Rubric · mentor only').waitFor();
  await u.page.getByRole('button', { name: 'Mark as rubric' }).waitFor();
  await u.close();
});
