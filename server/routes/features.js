/**
 * What this server has turned on, for the page to decide what to show. Signed-in only.
 * The page hiding S8 is for the user's sake; the S8 routes refuse on their own (lib/features.js).
 */

const { requireAuth } = require('../middleware/auth');
const { app } = require('../app');
const { coverageEnabled } = require('../lib/features');

app.get('/api/features', requireAuth, (req, res) => {
  res.json({ rubricCoverage: coverageEnabled() });
});
