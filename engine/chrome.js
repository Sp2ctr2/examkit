// Locate a Chromium-family browser for rendering (Playwright drives it).
// Order: $CHROME, Playwright's own browsers (container / ~/.cache/ms-playwright / %LOCALAPPDATA%),
// then installed Chrome / Chromium / Edge on Linux, macOS and Windows.
const fs = require('fs'), path = require('path'), os = require('os');
const exists = (p) => { try { return p && fs.statSync(p).isFile(); } catch (e) { return false; } };

function playwrightBrowsers() {
  const roots = [process.env.PLAYWRIGHT_BROWSERS_PATH, '/opt/pw-browsers',
    path.join(os.homedir(), '.cache', 'ms-playwright'),
    path.join(os.homedir(), 'Library', 'Caches', 'ms-playwright'),
    process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, 'ms-playwright')].filter(Boolean);
  const subs = ['chrome-linux64/chrome', 'chrome-linux/chrome', 'chrome-mac/Chromium.app/Contents/MacOS/Chromium',
    'chrome-mac-arm64/Chromium.app/Contents/MacOS/Chromium', 'chrome-mac/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing',
    'chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing',
    'chrome-win/chrome.exe', 'chrome-win64/chrome.exe'];
  const out = [];
  for (const r of roots) {
    let ds = [];
    try { ds = fs.readdirSync(r).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse(); } catch (e) { continue; }
    for (const d of ds) for (const s of subs) out.push(path.join(r, d, s));
  }
  return out;
}

const pf = process.env['PROGRAMFILES'] || 'C:\\Program Files', pf86 = process.env['PROGRAMFILES(X86)'] || 'C:\\Program Files (x86)';
const system = [
  '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/chromium', '/usr/bin/chromium-browser', '/snap/bin/chromium',
  '/usr/bin/microsoft-edge', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Chromium.app/Contents/MacOS/Chromium', '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
  path.join(pf, 'Google', 'Chrome', 'Application', 'chrome.exe'), path.join(pf86, 'Google', 'Chrome', 'Application', 'chrome.exe'),
  path.join(pf86, 'Microsoft', 'Edge', 'Application', 'msedge.exe'), path.join(pf, 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
  process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, 'Google', 'Chrome', 'Application', 'chrome.exe'),
];
module.exports = [process.env.CHROME, ...playwrightBrowsers(), ...system].find(exists) || undefined;
