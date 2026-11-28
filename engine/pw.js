// Load Playwright wherever it is: $PW, the kit's own node_modules (ek setup), a global install,
// or the container's preinstalled copy.
const path = require('path');
const tries = [process.env.PW, path.join(__dirname, '..', 'node_modules', 'playwright'), 'playwright',
  '/opt/node22/lib/node_modules/playwright'].filter(Boolean);
let pw = null, err = null;
for (const t of tries) { try { pw = require(t); break; } catch (e) { err = e; } }
if (!pw) {
  try { pw = require(path.join(require('child_process').execSync('npm root -g').toString().trim(), 'playwright')); } catch (e) { err = e; }
}
if (!pw) throw new Error('playwright not found — run `examkit/ek setup` (' + err + ')');
module.exports = pw;
