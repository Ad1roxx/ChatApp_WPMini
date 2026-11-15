/**
 * Rubric coverage (S8) is off unless the server turns it on (lib/features.js, BUILD_NOTES Entry 168).
 *
 * Off: every S8 route refuses with 404 before authentication, any read or the AI service, and
 * /api/features tells the page it is off. On: the routes answer as before (their own suites run
 * with it on) and /api/features says so.
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { USERS, start, stop, api } = require('./helpers/harness');
const { coverageEnabled } = require('../lib/features');

const ID = '6b0000000000000000000fff';
const OFF = 'Rubric coverage is turned off on this server';

// Every S8 route: the draft report, criteria, the check of one hand-in, and marking the rubric.
const S8_ROUTES = [
  ['POST', `/api/mentorships/${ID}/coverage-reports`],
  ['GET', `/api/mentorships/${ID}/coverage-reports`],
  ['GET', `/api/coverage-reports/${ID}`],
  ['PATCH', `/api/coverage-reports/${ID}`],
  ['POST', `/api/coverage-reports/${ID}/review`],
  ['POST', `/api/coverage-reports/${ID}/export`],
  ['POST', `/api/assignments/${ID}/criteria/extract`],
  ['GET', `/api/assignments/${ID}/criteria`],
  ['POST', `/api/assignments/${ID}/criteria/${ID}/confirm`],
  ['POST', `/api/submissions/${ID}/coverage`],
  ['PATCH', `/api/assignments/${ID}/files/${ID}`],
];

test('the setting is read as on only for 1, true, on or yes', () => {
  for (const v of ['1', 'true', 'TRUE', 'on', 'yes', ' 1 ']) assert.equal(coverageEnabled({ RUBRIC_COVERAGE_ENABLED: v }), true, v);
  for (const v of [undefined, '', '0', 'false', 'off', 'no', 'enabled', '2', '10', 'yesterday', 'not on', 'untrue']) {
    assert.equal(coverageEnabled({ RUBRIC_COVERAGE_ENABLED: v }), false, String(v));
  }
});

test('off by default: every S8 route refuses before anything else, and the page is told', async (t) => {
  let aiCalls = 0;
  const stub = http.createServer((req, res) => { aiCalls += 1; res.end('{}'); });
  await new Promise((r) => stub.listen(0, '127.0.0.1', r));
  // Unset is off; an empty value stands in for unset whatever the shell running the tests has.
  await start({ extraEnv: { RUBRIC_COVERAGE_ENABLED: '', AI_SERVICE_URL: `http://127.0.0.1:${stub.address().port}`, AI_SERVICE_SECRET: 'x'.repeat(32) } });
  t.after(async () => { await stop(); stub.closeAllConnections(); await new Promise((r) => stub.close(r)); });

  for (const [method, path] of S8_ROUTES) {
    for (const as of [USERS.mentor, USERS.student, null]) {
      const r = await api(path, { as, method, body: method === 'GET' ? undefined : { rubric: true } });
      assert.equal(r.status, 404, `${method} ${path} as ${as ? as.role : 'nobody'}`);
      assert.deepEqual(await r.json(), { error: OFF });
    }
  }
  assert.equal(aiCalls, 0, 'the AI service is never reached');

  const f = await api('/api/features', { as: USERS.mentor });
  assert.equal(f.status, 200);
  assert.deepEqual(await f.json(), { rubricCoverage: false });
  assert.equal((await api('/api/features')).status, 401, 'signed-in only');
  // Everything else still works.
  assert.equal((await api('/api/mentorships', { as: USERS.mentor })).status, 200);
});

test('on: the routes answer as before and the page is told', async (t) => {
  await start({ extraEnv: { RUBRIC_COVERAGE_ENABLED: '1' } });
  t.after(stop);
  assert.deepEqual(await (await api('/api/features', { as: USERS.mentor })).json(), { rubricCoverage: true });
  for (const [method, path] of S8_ROUTES) {
    const r = await api(path, { as: USERS.mentor, method, body: method === 'GET' ? undefined : { rubric: true } });
    const body = await r.json().catch(() => ({}));
    assert.notEqual(body.error, OFF, `${method} ${path} answers (${r.status})`);
  }
  assert.equal((await api(`/api/assignments/${ID}/criteria`)).status, 401, 'with it on, sign-in is still required');
});
