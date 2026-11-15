/**
 * Rubric coverage (S8) is experimental and off unless the server turns it on:
 * RUBRIC_COVERAGE_ENABLED=1 (or true, on, yes). It did not meet its own bar
 * (BUILD_NOTES Entry 141), so it ships behind this setting (Entry 168).
 *
 * Read on every request, so a test, or a restart with the setting changed, takes
 * effect without a rebuild. Off means every S8 route refuses before it does any work.
 */

const ON = /^(1|true|on|yes)$/i;

function coverageEnabled(env = process.env) {
  return ON.test(String(env.RUBRIC_COVERAGE_ENABLED || '').trim());
}

/** First in each S8 route's chain: refuses before authentication, reads or the AI service. */
function requireCoverage(req, res, next) {
  if (!coverageEnabled()) {
    return res.status(404).json({ error: 'Rubric coverage is turned off on this server' });
  }
  next();
}

module.exports = { coverageEnabled, requireCoverage };
