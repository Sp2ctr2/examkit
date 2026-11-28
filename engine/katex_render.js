// line protocol: stdin {"tex":..., "display":bool} per line -> stdout JSON string (HTML) per line
const path = require('path');
const katex = require(path.join(__dirname, '..', 'vendor', 'katex', 'dist', 'katex.js'));
const rl = require('readline').createInterface({ input: process.stdin });
rl.on('line', (l) => {
  const q = JSON.parse(l); let h;
  try {
    h = katex.renderToString(q.tex, { output: 'html', throwOnError: true, displayMode: !!q.display, strict: 'ignore' });
  } catch (e) {
    h = '<span class="matherr" title="' + String(e.message).replace(/"/g, "'") + '">' + q.tex.replace(/</g, '&lt;') + '</span>';
  }
  process.stdout.write(JSON.stringify(h) + '\n');
});
