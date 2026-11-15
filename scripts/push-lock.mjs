/**
 * A lock held while the pre-push hook runs its suites. While it is live, `.githooks/pre-commit`
 * refuses commits and the Claude Code hook (`.claude/settings.json`) refuses file edits and any
 * shell command that is not read-only, so nothing changes the working tree under the suites.
 *
 * The file lives inside .git, so git never sees it. A lock whose process is gone, or that is
 * older than 90 minutes, is stale and is removed when looked at.
 */
import { existsSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const MAX_AGE_MS = 90 * 60 * 1000;

const EDIT_TOOLS = new Set(['Edit', 'Write', 'MultiEdit', 'NotebookEdit']);
const SHELL_TOOLS = new Set(['Bash', 'PowerShell']);
const READ_ONLY = [
  'git status', 'git log', 'git diff', 'git show', 'git rev-parse', 'git branch', 'cat', 'ls', 'head', 'tail',
  'grep', 'rg', 'wc', 'pwd', 'echo', 'sed -n', 'Get-Content', 'Get-ChildItem', 'Select-String', 'Test-Path',
];

export function lockPath() {
  return process.env.PUSH_LOCK_FILE || path.join(ROOT, '.git', 'pre-push.running');
}

/** Claims the lock exclusively: false when a file is already there (two hooks starting at once). */
export function takeLock(pid = process.pid) {
  try {
    writeFileSync(lockPath(), JSON.stringify({ pid, started: Date.now() }), { flag: 'wx' });
    return true;
  } catch (err) {
    if (err.code === 'EEXIST') return false;
    throw err;
  }
}

export function releaseLock(pid = process.pid) {
  try {
    if (JSON.parse(readFileSync(lockPath(), 'utf8')).pid === pid) rmSync(lockPath(), { force: true });
  } catch { /* no lock, or not ours to remove */ }
}

function alive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return err.code === 'EPERM';
  }
}

/** The {pid, started} of a running hook, or null. A stale or corrupt file is removed. */
export function liveLock(now = Date.now()) {
  const file = lockPath();
  if (!existsSync(file)) return null;
  let lock = null;
  try {
    const parsed = JSON.parse(readFileSync(file, 'utf8'));
    if (Number.isInteger(parsed.pid) && Number.isFinite(parsed.started)
        && alive(parsed.pid) && now - parsed.started < MAX_AGE_MS) lock = parsed;
  } catch { /* corrupt */ }
  if (!lock) rmSync(file, { force: true });
  return lock;
}

const norm = (p) => {
  const n = path.resolve(p).replace(/\\/g, '/');
  return process.platform === 'win32' ? n.toLowerCase() : n;
};

function insideRepo(file) {
  const root = norm(ROOT);
  const target = norm(file);
  return target === root || target.startsWith(`${root}/`);
}

function readOnlyCommand(command) {
  const bare = command.replace(/2>\/dev\/null|>\/dev\/null|2>&1|2>\$null|>\$null/g, '');
  if (bare.includes('>') || bare.includes('`') || bare.includes('$(')) return false;
  return bare.split(/&&|\|\||;|\||\r?\n/).map((s) => s.trim()).filter(Boolean).every((segment) => {
    if (/^cd\s+/.test(segment)) return true;
    const hit = READ_ONLY.find((p) => segment === p || /\s/.test(segment[p.length] ?? '') && segment.startsWith(p));
    return Boolean(hit);
  }) && branchOk(bare);
}

// `git branch` is allowed only with flags such as --show-current.
function branchOk(bare) {
  return bare.split(/&&|\|\||;|\||\r?\n/).map((s) => s.trim())
    .filter((s) => /^git branch(\s|$)/.test(s))
    .every((s) => s.split(/\s+/).slice(2).every((a) => a.startsWith('-')));
}

/** Why a Claude Code tool call must wait, or null. `input` is a PreToolUse payload. */
export function claudeDecision(input, lock) {
  if (!lock) return null;
  const reason = `The pre-push hook (pid ${lock.pid}) is running its suites; edits and commits wait until it finishes. Read-only commands are allowed. If no push is running, remove ${lockPath()}.`;
  const tool = input?.tool_name;
  const args = input?.tool_input || {};
  if (EDIT_TOOLS.has(tool)) {
    const file = args.file_path || args.notebook_path;
    return file && insideRepo(file) ? reason : null;
  }
  if (SHELL_TOOLS.has(tool)) {
    return readOnlyCommand(String(args.command ?? '')) ? null : reason;
  }
  return null;
}

function cli(mode) {
  if (mode === '--refuse-commit') {
    const lock = liveLock();
    if (!lock) return 0;
    console.error(`The pre-push hook (pid ${lock.pid}) is running its suites; commits wait until it finishes. If no push is running, remove ${lockPath()}.`);
    return 1;
  }
  if (mode === '--claude-hook') {
    let input;
    try { input = JSON.parse(readFileSync(0, 'utf8')); } catch { return 0; }
    const reason = claudeDecision(input, liveLock());
    if (!reason) return 0;
    console.error(reason);
    return 2;
  }
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exit(cli(process.argv[2]));
}
