// Where "back" goes from a chat (src/lib/backTo.js): only a plain path inside
// the app is followed; anything that could be read as another host is not.
import test from 'node:test';
import assert from 'node:assert/strict';
import { DEFAULT_BACK, safeBackTo } from '../../src/lib/backTo.js';

test('the default is the Messages list', () => {
  assert.equal(DEFAULT_BACK, '/users');
});

test('a path inside the app is returned unchanged', () => {
  for (const p of [
    '/users',
    '/mentorships',
    '/mentorships/0123456789abcdef01234567',
    '/users/0123456789abcdef01234567',
    '/groups?x=1#y',
  ]) {
    assert.equal(safeBackTo(p), p);
  }
});

test('anything that could leave the app falls back to the default', () => {
  const refused = [
    '//evil.example',
    '//evil.example/users',
    '/\\evil.example',
    '\\\\evil.example',
    '/users\\..\\..',
    'https://evil.example',
    'javascript:alert(1)',
    'users',
    '',
    ' /users',
    '/users\n',
    '/\t/evil.example',
  ];
  for (const p of refused) {
    assert.equal(safeBackTo(p), '/users', JSON.stringify(p));
  }
});

test('a value that is not a string falls back to the default', () => {
  for (const v of [undefined, null, 42, {}, ['/users']]) {
    assert.equal(safeBackTo(v), '/users');
  }
});
