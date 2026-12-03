/**
 * What you add to a mentorship page shows once (src/lib/addOnce.js, BUILD_NOTES
 * Entry 184), in a real browser.
 *
 * Adding a link, a session or a goal tells your own page twice: the reply to your
 * request, and the live update sent to both people. Either can come first. Every
 * server is stubbed, the socket included, so the test chooses the order.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { addOnce } from '../../src/lib/addOnce.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const PORT = 5194;
const SERVER = 'http://stubbed.invalid';
const ME = 'aaaaaaaaaaaaaaaaaaaaaaaa';
const PEER = 'bbbbbbbbbbbbbbbbbbbbbbbb';
const MID = 'cccccccccccccccccccccccc';

const me = { _id: ME, displayName: 'Meera Iyer', email: 'm@x.invalid', role: 'mentor', photoURL: '' };
const peer = { _id: PEER, displayName: 'Rohan Kapoor', role: 'student', photoURL: '' };
const mentorship = { _id: MID, status: 'active', topic: 'Backend', mentor: me, student: peer };
const soon = new Date(Date.now() + 7 * 86400000).toISOString();

const KINDS = {
  link: {
    post: `/api/mentorships/${MID}/resources`,
    event: 'resource-added',
    record: { _id: 'r1', mentorship: MID, title: 'A new link', url: 'https://example.com/', note: '', addedBy: me },
    fill: async (page) => {
      await page.getByRole('button', { name: 'Share a link' }).first().click();
      await page.getByLabel('What is it?').fill('A new link');
      await page.getByLabel(/^Link/).fill('https://example.com/');
      await page.getByRole('button', { name: 'Share', exact: true }).click();
    },
    shown: (page) => page.getByRole('link', { name: 'A new link' }),
    done: 'Link shared'
  },
  session: {
    post: `/api/mentorships/${MID}/sessions`,
    event: 'session-updated',
    record: {
      _id: 's1', mentorship: MID, title: 'A new session', status: 'proposed', scheduledFor: soon, durationMinutes: 30, proposedBy: me
    },
    fill: async (page) => {
      await page.getByRole('button', { name: 'Propose a time' }).first().click();
      await page.getByLabel('What is this session for?').fill('A new session');
      await page.getByRole('button', { name: 'Propose', exact: true }).click();
    },
    shown: (page) => page.locator('li', { hasText: 'A new session' })
  },
  goal: {
    post: `/api/mentorships/${MID}/goals`,
    event: 'goal-updated',
    record: { _id: 'g1', mentorship: MID, title: 'A new goal', description: '', status: 'active', milestones: [] },
    fill: async (page) => {
      await page.getByRole('button', { name: 'New goal' }).click();
      await page.getByLabel('What are they working towards?').fill('A new goal');
      await page.getByRole('button', { name: 'Set goal' }).click();
    },
    shown: (page) => page.getByRole('heading', { name: 'A new goal' })
  }
};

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

/** The mentorship page. POSTs are held, so the test can answer them when it chooses. */
async function open(timeout = 30000) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  page.setDefaultTimeout(timeout);
  page.setDefaultNavigationTimeout(180000);
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  const cors = {
    'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*'
  };
  const json = (route, body, code = 200) =>
    route.fulfill({ status: code, contentType: 'application/json', headers: cors, body: JSON.stringify(body) });

  let gotPost;
  const post = new Promise((resolve) => { gotPost = resolve; });
  await page.route(`${SERVER}/**`, async (route) => {
    const request = route.request();
    const p = new URL(request.url()).pathname;
    if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors });
    if (p.startsWith('/socket.io')) return route.abort(); // the polling fallback; the WebSocket is answered below
    if (p === '/api/auth/login') return json(route, me);
    if (p === '/api/mentorships') return json(route, [mentorship]);
    if (p === '/api/assignments/counts') return json(route, {});
    if (request.method() === 'POST' && Object.values(KINDS).some((k) => k.post === p)) {
      return gotPost({ path: p, reply: (body) => json(route, body, 201) });
    }
    if (request.method() !== 'GET') return json(route, { ok: true });
    return json(route, []);
  });

  let live;
  let connect;
  const connected = new Promise((resolve) => { connect = resolve; });
  await page.routeWebSocket(/stubbed\.invalid\/socket\.io/, (ws) => {
    ws.send('0{"sid":"engine-1","upgrades":[],"pingInterval":25000,"pingTimeout":20000,"maxPayload":1000000}');
    ws.onMessage((raw) => {
      const text = String(raw);
      if (text.startsWith('40')) {
        ws.send('40{"sid":"socket-1"}');
        live = (name, payload) => ws.send(`42${JSON.stringify([name, payload])}`);
        connect();
      } else if (text === '2') ws.send('3');
    });
  });

  await page.goto(`http://localhost:${PORT}/mentorships/${MID}`);
  await page.getByRole('button', { name: 'Share a link' }).first().waitFor();
  await connected;
  return { page, post, pageErrors, live: (name, payload) => live(name, payload), close: () => context.close() };
}

test.before(async () => {
  vite = spawn(process.execPath, [path.join(ROOT, 'node_modules/vite/bin/vite.js'), '--port', String(PORT), '--strictPort'], {
    cwd: ROOT,
    stdio: 'ignore',
    env: { ...process.env, VITE_DEV_USER_ID: ME, VITE_SERVER_URL: SERVER }
  });
  await waitForVite();
  browser = await chromium.launch();
  await (await open(180000)).close(); // Vite's first load, paid for here
});

test.after(async () => {
  await browser?.close();
  if (process.platform === 'win32') spawnSync('taskkill', ['/PID', String(vite.pid), '/T', '/F'], { stdio: 'ignore' });
  else vite?.kill();
});

for (const [name, kind] of Object.entries(KINDS)) {
  for (const order of ['live update first', 'reply first']) {
    test(`a new ${name} shows once, ${order}`, async () => {
      const { page, post, pageErrors, live, close } = await open();
      await kind.fill(page);
      const held = await post;
      assert.equal(held.path, kind.post);
      const shown = kind.shown(page);

      if (order === 'live update first') {
        live(kind.event, kind.record);
        await shown.first().waitFor(); // on screen before the reply exists
        await held.reply(kind.record);
      } else {
        await held.reply(kind.record);
        await shown.first().waitFor();
        live(kind.event, kind.record);
      }
      await page.waitForTimeout(700); // room for the second one to be added
      assert.equal(await shown.count(), 1);
      assert.deepEqual(pageErrors, []);
      await close();
    });
  }
}

test('a reply does not undo a newer live update', async () => {
  const { page, post, live, close } = await open();
  const { record, event, fill, shown } = KINDS.session;
  await fill(page);
  const held = await post;
  live(event, record);
  live(event, { ...record, status: 'confirmed' }); // the other person was quick
  await shown(page).getByText('Confirmed', { exact: true }).waitFor();
  await held.reply(record);
  await page.waitForTimeout(700);
  assert.equal(await shown(page).getByText('Confirmed', { exact: true }).count(), 1);
  await close();
});

test('addOnce: new items go first, and one already there is left as it is', () => {
  const list = [{ _id: 'a', v: 2 }, { _id: 'b' }];
  assert.deepEqual(addOnce(list, { _id: 'c' }).map((x) => x._id), ['c', 'a', 'b']);
  assert.equal(addOnce(list, { _id: 'a', v: 1 }), list);
});
