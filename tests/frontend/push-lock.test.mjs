/**
 * The lock held while the pre-push hook runs, and what it makes Claude Code and git refuse.
 * PUSH_LOCK_FILE points every call at a temp file, so the real lock is never touched.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { claudeDecision, liveLock, lockPath, releaseLock, takeLock } from '../../scripts/push-lock.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const SCRIPT = path.join(ROOT, 'scripts', 'push-lock.mjs');
const PRE_PUSH = path.join(ROOT, 'scripts', 'pre-push.mjs');
const FILE = path.join(mkdtempSync(path.join(os.tmpdir(), 'push-lock-')), 'lock.json');
process.env.PUSH_LOCK_FILE = FILE;

const LOCK = { pid: 4242, started: Date.now() };
const bash = (command) => ({ tool_name: 'Bash', tool_input: { command } });
const denied = (input) => assert.match(claudeDecision(input, LOCK), /pre-push hook \(pid 4242\)/);
const allowed = (input) => assert.equal(claudeDecision(input, LOCK), null);
const clear = () => releaseLock();

test('lockPath reads the environment when called', () => {
  assert.equal(lockPath(), FILE);
});

test('a lock held by this process is live', () => {
  takeLock();
  assert.equal(liveLock().pid, process.pid);
  clear();
  assert.equal(liveLock(), null);
});

test('the lock is claimed exclusively: a second claim fails and leaves the first', () => {
  assert.equal(takeLock(), true);
  assert.equal(takeLock(process.pid + 1), false);
  assert.equal(JSON.parse(readFileSync(FILE, 'utf8')).pid, process.pid);
  clear();
});

test('a lock whose process has exited is stale and removed', async () => {
  const child = spawn(process.execPath, ['-e', '']);
  await new Promise((resolve) => child.on('exit', resolve));
  takeLock(child.pid);
  assert.equal(liveLock(), null);
  assert.equal(existsSync(FILE), false);
});

test('a lock older than 90 minutes is stale', () => {
  takeLock();
  assert.equal(liveLock(Date.now() + 91 * 60 * 1000), null);
  assert.equal(existsSync(FILE), false);
});

test('a corrupt lock file is removed', () => {
  writeFileSync(FILE, 'not json');
  assert.equal(liveLock(), null);
  assert.equal(existsSync(FILE), false);
});

test('releaseLock leaves a lock held by another pid', () => {
  takeLock(process.pid + 1);
  releaseLock();
  assert.equal(existsSync(FILE), true);
  assert.equal(JSON.parse(readFileSync(FILE, 'utf8')).pid, process.pid + 1);
  releaseLock(process.pid + 1);
  assert.equal(existsSync(FILE), false);
});

test('with no lock everything is allowed', () => {
  for (const input of [
    { tool_name: 'Edit', tool_input: { file_path: path.join(ROOT, 'a.txt') } },
    bash('git commit -m x'),
    { tool_name: 'PowerShell', tool_input: { command: 'Set-Content x y' } },
  ]) assert.equal(claudeDecision(input, null), null);
});

test('edits inside the repo are denied, outside allowed', () => {
  for (const tool of ['Edit', 'Write', 'MultiEdit']) {
    denied({ tool_name: tool, tool_input: { file_path: path.join(ROOT, 'docs', 'x.md') } });
  }
  denied({ tool_name: 'NotebookEdit', tool_input: { notebook_path: path.join(ROOT, 'n.ipynb') } });
  allowed({ tool_name: 'Write', tool_input: { file_path: path.join(os.tmpdir(), 'x.txt') } });
});

test('on Windows a path in another case with forward slashes is still inside the repo', { skip: process.platform !== 'win32' }, () => {
  const odd = path.join(ROOT, 'docs', 'x.md').replace(/\\/g, '/').toUpperCase();
  denied({ tool_name: 'Edit', tool_input: { file_path: odd } });
});

test('read-only shell commands are allowed', () => {
  allowed(bash('git status'));
  allowed(bash('git log --oneline -3 && git diff --stat'));
  allowed(bash(`cd "${ROOT}" && cat x | grep y 2>/dev/null`));
  allowed(bash('git branch --show-current'));
  allowed({ tool_name: 'PowerShell', tool_input: { command: 'Get-Content x' } });
  allowed({ tool_name: 'Read', tool_input: { file_path: path.join(ROOT, 'a.txt') } });
});

test('anything else in the shell is denied', () => {
  for (const command of [
    'git commit -m x', 'git add .', 'python x.py', 'node a.mjs', 'cat a > b', 'sed -i s/a/b/ f',
    'git status; rm -rf x', 'find . -delete', 'git branch newname', 'echo $(rm x)',
  ]) denied(bash(command));
  denied({ tool_name: 'PowerShell', tool_input: { command: 'Set-Content x y' } });
});

const run = (args, input = '') => spawnSync(process.execPath, [SCRIPT, ...args], {
  input, encoding: 'utf8', env: { ...process.env, PUSH_LOCK_FILE: FILE },
});
const editPayload = JSON.stringify({ tool_name: 'Edit', tool_input: { file_path: path.join(ROOT, 'a.txt') } });

test('--claude-hook exits 2 with the reason while locked, 0 otherwise', () => {
  takeLock();
  const blocked = run(['--claude-hook'], editPayload);
  assert.equal(blocked.status, 2);
  assert.match(blocked.stderr, /pre-push hook/);
  assert.equal(run(['--claude-hook'], 'not json').status, 0);
  clear();
  assert.equal(run(['--claude-hook'], editPayload).status, 0);
});

test('--refuse-commit exits 1 while locked, 0 otherwise', () => {
  takeLock();
  const blocked = run(['--refuse-commit']);
  assert.equal(blocked.status, 1);
  assert.match(blocked.stderr, /pre-push hook/);
  clear();
  assert.equal(run(['--refuse-commit']).status, 0);
});

test('pre-push refuses a second hook before running any suite', () => {
  takeLock();
  const refs = `refs/heads/main ${'a'.repeat(40)} refs/heads/main ${'b'.repeat(40)}\n`;
  const result = spawnSync(process.execPath, [PRE_PUSH], {
    input: refs, encoding: 'utf8', env: { ...process.env, PUSH_LOCK_FILE: FILE },
  });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /already running/);
  assert.doesNotMatch(result.stdout, /pre-push: /);
  assert.equal(existsSync(FILE), true);
  clear();
});
