/**
 * The group page's member panel, in a real browser: who sees Remove and Add, that
 * Remove asks first, that each click sends exactly one request, and that a server
 * refusal is shown and changes nothing.
 *
 * As in chat-not-sent.test.mjs, every server call is stubbed in the browser and the
 * socket is answered by routeWebSocket. Vite runs once with one dev user id; who the
 * page thinks is signed in is whatever /api/auth/login returns, which varies per test.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const PORT = 5195;
const SERVER = 'http://stubbed.invalid';
const GROUP = 'cccccccccccccccccccccccc';
const id = (c) => c.repeat(24);

const person = (c, displayName, role) => ({ _id: id(c), displayName, email: `${displayName.split(' ')[0].toLowerCase()}@x.invalid`, role, photoURL: '' });
const mentor = person('a', 'Meera Iyer', 'mentor');          // creates the group
const member = person('b', 'Rohan Kapoor', 'student');       // in the group, my mentee
const mentee = person('c', 'Tara Menon', 'student');         // my active mentee, not in the group
const pending = person('d', 'Pending Pia', 'student');       // a request not yet accepted
const theirs = person('e', 'Other Olu', 'student');          // another mentor's mentee
const other = person('f', 'Kiran Rao', 'mentor');            // another mentor, in the group
const admin = person('9', 'Ada Admin', 'admin');
const everyone = [mentor, member, mentee, pending, theirs, other, admin];

const mentorships = [
  { _id: 'ms1', status: 'active', mentor: mentor, student: member },
  { _id: 'ms2', status: 'active', mentor: mentor, student: mentee },
  { _id: 'ms3', status: 'pending', mentor: mentor, student: pending },
  { _id: 'ms4', status: 'active', mentor: other, student: theirs }
];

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

/**
 * The group page as `me`, with the panel open. The group is created by `createdBy`
 * and has `members`. A POST adds, and a DELETE removes, as the server would, unless
 * `refuse` is set, in which case both answer 403 with it.
 */
async function open({ me, createdBy = mentor, members = [mentor, member, other], refuse = null, timeout = 30000 }) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  page.setDefaultTimeout(timeout);
  page.setDefaultNavigationTimeout(180000);
  const seen = { posts: [], deletes: [], pageErrors: [], groupFetches: 0 };
  page.on('pageerror', (e) => seen.pageErrors.push(e.message));

  let current = { _id: GROUP, name: 'Study group', members, createdBy };
  const cors = {
    'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*'
  };
  const json = (route, body, code = 200) =>
    route.fulfill({ status: code, contentType: 'application/json', headers: cors, body: JSON.stringify(body) });

  await page.route(`${SERVER}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const p = url.pathname;
    const method = request.method();
    if (method === 'OPTIONS') return route.fulfill({ status: 204, headers: cors });
    if (p.startsWith('/socket.io')) return route.abort();
    if (p === '/api/auth/login') return json(route, me);
    if (p === '/api/groups') { seen.groupFetches += 1; return json(route, [current]); }
    if (p === '/api/users') return json(route, everyone.filter((u) => u._id !== me._id));
    if (p === '/api/mentorships') return json(route, mentorships.filter((m) => m.status === url.searchParams.get('status')));
    if (p === '/api/assignments/counts') return json(route, {});
    if (p === `/api/groups/${GROUP}/members` && method === 'POST') {
      const { userId } = JSON.parse(request.postData() || '{}');
      seen.posts.push(userId);
      if (refuse) return json(route, { error: refuse }, 403);
      current = { ...current, members: [...current.members, everyone.find((u) => u._id === userId)] };
      return json(route, current);
    }
    if (p.startsWith(`/api/groups/${GROUP}/members/`) && method === 'DELETE') {
      const userId = p.split('/').pop();
      seen.deletes.push(userId);
      if (refuse) return json(route, { error: refuse }, 403);
      current = { ...current, members: current.members.filter((m) => m._id !== userId) };
      return json(route, current);
    }
    if (method !== 'GET') return json(route, { ok: true });
    return json(route, []);
  });

  // Every socket the page has connected; the page may open more than one (a dev
  // socket can be made twice), so an event goes to each.
  const sockets = [];
  let socketOpen;
  const socketReady = new Promise((r) => { socketOpen = r; });
  await page.routeWebSocket(/stubbed\.invalid\/socket\.io/, (ws) => {
    ws.send('0{"sid":"engine-1","upgrades":[],"pingInterval":25000,"pingTimeout":20000,"maxPayload":1000000}');
    ws.onMessage((raw) => {
      const text = String(raw);
      if (text.startsWith('40')) { ws.send('40{"sid":"socket-1"}'); sockets.push(ws); return socketOpen(); }
      if (text === '2') return ws.send('3');
      return undefined;
    });
  });

  await page.goto(`http://localhost:${PORT}/group/${GROUP}`);
  await page.getByRole('button', { name: 'Members', exact: true }).click();
  await page.getByRole('region', { name: 'Group members' }).waitFor();
  const panel = page.getByRole('region', { name: 'Group members' });
  return {
    page,
    seen,
    panel,
    removeButtons: panel.getByRole('button', { name: /^Remove / }),
    addButtons: panel.getByRole('button', { name: /^Add / }),
    names: async () => (await panel.locator('ul').first().locator('li').allTextContents()),
    /** Somebody else changes the members; the server then tells the room, by id. */
    changeElsewhere: async (nextMembers, groupId = GROUP) => {
      current = { ...current, members: nextMembers };
      await socketReady;
      for (const ws of sockets) {
        try { ws.send('42' + JSON.stringify(['group-members-changed', { groupId }])); } catch { /* closed */ }
      }
    },
    close: () => context.close()
  };
}

test.before(async () => {
  vite = spawn(process.execPath, [path.join(ROOT, 'node_modules/vite/bin/vite.js'), '--port', String(PORT), '--strictPort'], {
    cwd: ROOT,
    stdio: 'ignore',
    env: { ...process.env, VITE_DEV_USER_ID: mentor._id, VITE_SERVER_URL: SERVER }
  });
  await waitForVite();
  browser = await chromium.launch();
  await (await open({ me: mentor, timeout: 180000 })).close(); // Vite's first load, paid for here
});

test.after(async () => {
  await browser?.close();
  if (process.platform === 'win32') spawnSync('taskkill', ['/PID', String(vite.pid), '/T', '/F'], { stdio: 'ignore' });
  else vite?.kill();
});

const hasName = (texts, name) => texts.some((t) => t.includes(name));

test('the creator, a mentor still in the group, can remove others but not themselves, and add only their active mentees not already in it', async () => {
  const { panel, removeButtons, addButtons, names, seen, close } = await open({ me: mentor });
  const listed = await names();
  assert.equal(listed.length, 3);
  assert.ok(listed.find((t) => t.includes('Meera Iyer'))?.includes('(created the group)'));
  assert.equal(await removeButtons.count(), 2);
  assert.equal(await panel.getByRole('button', { name: 'Remove Meera Iyer' }).count(), 0, 'no Remove on yourself');
  await addButtons.first().waitFor();
  assert.equal(await addButtons.count(), 1);
  assert.equal(await panel.getByRole('button', { name: 'Add Tara Menon' }).count(), 1);
  for (const n of ['Pending Pia', 'Other Olu', 'Rohan Kapoor']) {
    assert.equal(await panel.getByRole('button', { name: `Add ${n}` }).count(), 0, `${n} is not offered`);
  }
  assert.deepEqual([seen.posts, seen.deletes, seen.pageErrors], [[], [], []]);
  await close();
});

test('Remove asks first: Cancel sends nothing, Confirm sends one DELETE and the member goes', async () => {
  const { page, panel, names, seen, close } = await open({ me: mentor });
  await panel.getByRole('button', { name: 'Remove Rohan Kapoor' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.waitFor();
  assert.match(await dialog.textContent(), /Remove Rohan Kapoor from Study group\?/);
  assert.match(await dialog.textContent(), /stop seeing this group and its messages at once/);
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await page.waitForTimeout(400);
  assert.deepEqual(seen.deletes, [], 'Cancel sent nothing');
  assert.ok(hasName(await names(), 'Rohan Kapoor'));

  await panel.getByRole('button', { name: 'Remove Rohan Kapoor' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Remove', exact: true }).click();
  await panel.getByRole('button', { name: 'Remove Rohan Kapoor' }).waitFor({ state: 'detached' });
  assert.deepEqual(seen.deletes, [member._id]);
  assert.equal(seen.posts.length, 0);
  assert.equal(hasName(await names(), 'Rohan Kapoor'), false);
  await close();
});

test('Add sends one POST with that userId and the person appears in the list', async () => {
  const { panel, names, seen, close } = await open({ me: mentor });
  await panel.getByRole('button', { name: 'Add Tara Menon' }).click();
  await panel.getByRole('button', { name: 'Remove Tara Menon' }).waitFor();
  assert.deepEqual(seen.posts, [mentee._id]);
  assert.equal(seen.deletes.length, 0);
  assert.ok(hasName(await names(), 'Tara Menon'));
  assert.equal(await panel.getByRole('button', { name: 'Add Tara Menon' }).count(), 0, 'no longer offered');
  await close();
});

test('a member who did not create the group sees the list and no Remove or Add at all', async () => {
  const { page, panel, removeButtons, addButtons, names, seen, close } = await open({ me: member });
  assert.equal((await names()).length, 3);
  await page.waitForTimeout(500);
  assert.equal(await removeButtons.count(), 0);
  assert.equal(await addButtons.count(), 0);
  assert.equal(await panel.getByText('Add people').count(), 0);
  assert.deepEqual([seen.posts, seen.deletes, seen.pageErrors], [[], [], []]);
  await close();
});

test('a mentor who is a member but not the creator sees no controls either', async () => {
  const { page, removeButtons, addButtons, names, seen, close } = await open({ me: other });
  assert.equal((await names()).length, 3);
  await page.waitForTimeout(500);
  assert.equal(await removeButtons.count(), 0);
  assert.equal(await addButtons.count(), 0);
  assert.deepEqual([seen.posts, seen.deletes], [[], []]);
  await close();
});

test('an admin who is not a member sees Remove on every member and Add for everyone not in the group', async () => {
  const { panel, removeButtons, addButtons, seen, close } = await open({ me: admin });
  await addButtons.first().waitFor();
  assert.equal(await removeButtons.count(), 3);
  assert.equal(await addButtons.count(), 3);
  for (const n of ['Tara Menon', 'Pending Pia', 'Other Olu']) {
    assert.equal(await panel.getByRole('button', { name: `Add ${n}` }).count(), 1);
  }
  for (const n of ['Rohan Kapoor', 'Meera Iyer', 'Kiran Rao']) {
    assert.equal(await panel.getByRole('button', { name: `Add ${n}` }).count(), 0, `${n} is already in`);
  }
  assert.deepEqual([seen.posts, seen.deletes], [[], []]);
  await close();
});

test('a server refusal is shown in the server\'s words and the list is unchanged', async () => {
  const refusal = 'You can only add your own mentees to a group';
  const { page, panel, names, seen, close } = await open({ me: mentor, refuse: refusal });
  const before = await names();
  await panel.getByRole('button', { name: 'Add Tara Menon' }).click();
  await page.getByText(refusal).waitFor();
  assert.deepEqual(seen.posts, [mentee._id]);
  assert.deepEqual(await names(), before);
  assert.equal(await panel.getByRole('button', { name: 'Add Tara Menon' }).count(), 1, 'still offered');
  await close();
});

// Membership changed by someone else: the server tells the group's room only the
// group id (server/routes/groups.js, membersChanged), and the page asks again.
// The member list is the panel's first list; the Add list may name the same people.
const panelHas = (name) =>
  `document.querySelector('[aria-label="Group members"] ul')?.textContent.includes(${JSON.stringify(name)})`;

for (const [who, me] of [['the creator', mentor], ['an admin', admin], ['another member', member]]) {
  test(`${who}: an open page takes a change made elsewhere from the server, without a reload`, async () => {
    const { page, names, seen, changeElsewhere, close } = await open({ me });
    assert.equal((await names()).length, 3);
    await page.waitForTimeout(300);
    const fetchesBefore = seen.groupFetches;

    await changeElsewhere([mentor, member, other, mentee]); // somebody added Tara
    await page.waitForFunction(panelHas('Tara Menon'));
    assert.equal((await names()).length, 4);

    await changeElsewhere([mentor, other, mentee]); // somebody removed Rohan
    await page.waitForFunction(`!(${panelHas('Rohan Kapoor')})`);
    assert.equal((await names()).length, 3);
    assert.ok(seen.groupFetches > fetchesBefore, 'the members came from the server');
    assert.deepEqual([seen.posts, seen.deletes, seen.pageErrors], [[], [], []]);
    await close();
  });
}

test('a change to another group leaves this page alone', async () => {
  const { page, names, seen, changeElsewhere, close } = await open({ me: mentor });
  await page.waitForTimeout(300);
  const fetchesBefore = seen.groupFetches;
  await changeElsewhere([mentor], 'dddddddddddddddddddddddd');
  await page.waitForTimeout(800);
  assert.equal(seen.groupFetches, fetchesBefore, "no refetch for somebody else's group");
  assert.equal((await names()).length, 3);
  await close();
});
