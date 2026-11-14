/**
 * Where "back" goes from a chat.
 *
 * The page takes `from` out of router state and hands it to navigate(). It is
 * meant to be set only by the app, but it is not checked, and a value such as
 * `//host` or `/\host` can be read as another host (React Router advisory
 * GHSA-wrjc-x8rr-h8h6). So a path is accepted only if it is plain and inside
 * this app. The rule is the whole check; the value is not parsed as a URL.
 */
export const DEFAULT_BACK = '/users';

/** Where "back" goes: `from` only if it is a path inside this app, else the default. */
export function safeBackTo(from) {
  if (typeof from !== 'string') return DEFAULT_BACK;
  if (!from.startsWith('/')) return DEFAULT_BACK;
  if (from[1] === '/' || from[1] === '\\') return DEFAULT_BACK;
  if (from.includes('\\')) return DEFAULT_BACK;
  // Control characters are the point of this test.
  // eslint-disable-next-line no-control-regex
  if (/[\u0000- \u007f]/.test(from)) return DEFAULT_BACK;
  return from;
}
