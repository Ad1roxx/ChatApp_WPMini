/**
 * What this server has switched on (GET /api/features).
 *
 * Distinct from src/lib/features.js, which is a hand-edited list of UI-only
 * switches. This is the server's answer, fetched once per page load.
 *
 * Fail closed: until the answer arrives, and on any error, any status other
 * than 200, or anything but an exact `true`, rubric coverage (S8) is OFF.
 */

export const OFF = Object.freeze({ rubricCoverage: false });

/** True only for a body that says `rubricCoverage: true`. */
export function rubricCoverageOn(body) {
  return Boolean(body) && body.rubricCoverage === true;
}

/** Ask the server. `fetcher(path)` is the app's authFetch. Never throws. */
export async function readFeatures(fetcher) {
  try {
    const res = await fetcher('/api/features');
    if (!res || res.status !== 200) return OFF;
    const body = await res.json();
    return { rubricCoverage: rubricCoverageOn(body) };
  } catch {
    return OFF;
  }
}

let cached = null;

/** One request per page load: every caller shares the same promise. */
export function loadFeatures(fetcher) {
  if (!cached) cached = readFeatures(fetcher);
  return cached;
}
