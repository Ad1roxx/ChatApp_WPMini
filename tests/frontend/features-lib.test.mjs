/** The server-features helpers (src/lib/serverFeatures.js), without a browser. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { loadFeatures, readFeatures, rubricCoverageOn } from '../../src/lib/serverFeatures.js';

const reply = (status, body) => async () => ({ status, ok: status >= 200 && status < 300, json: async () => body });

test('rubricCoverageOn is true only for an exact true', () => {
  assert.equal(rubricCoverageOn({ rubricCoverage: true }), true);
  for (const body of [{ rubricCoverage: false }, {}, null, undefined, { rubricCoverage: 'true' }, { rubricCoverage: 1 }]) {
    assert.equal(rubricCoverageOn(body), false, JSON.stringify(body));
  }
});

test('readFeatures: on only for a 200 that says true', async () => {
  assert.deepEqual(await readFeatures(reply(200, { rubricCoverage: true })), { rubricCoverage: true });
  assert.deepEqual(await readFeatures(reply(200, { rubricCoverage: false })), { rubricCoverage: false });
  assert.deepEqual(await readFeatures(reply(200, {})), { rubricCoverage: false });
});

test('readFeatures: off for a non-200, even one that says true, and for a thrown fetch or bad JSON', async () => {
  assert.deepEqual(await readFeatures(reply(500, { rubricCoverage: true })), { rubricCoverage: false });
  assert.deepEqual(await readFeatures(reply(404, { rubricCoverage: true })), { rubricCoverage: false });
  assert.deepEqual(await readFeatures(async () => { throw new Error('offline'); }), { rubricCoverage: false });
  assert.deepEqual(
    await readFeatures(async () => ({ status: 200, json: async () => { throw new Error('bad'); } })),
    { rubricCoverage: false }
  );
});

test('loadFeatures asks once and shares the answer', async () => {
  let calls = 0;
  const fetcher = async () => { calls += 1; return { status: 200, json: async () => ({ rubricCoverage: true }) }; };
  const [a, b] = await Promise.all([loadFeatures(fetcher), loadFeatures(fetcher)]);
  await loadFeatures(fetcher);
  assert.equal(calls, 1);
  assert.deepEqual(a, { rubricCoverage: true });
  assert.equal(a, b);
});
