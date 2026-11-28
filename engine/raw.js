// raw render: exam.html#raw (letter/word spacing 0) -> r{i}.png + chars.json (glyph x positions per line)
const pages = require('./pages.js');
(async () => {
  const b = await pages.launch();
  try { await pages.raw(b, process.env.EXAM); } finally { await b.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
