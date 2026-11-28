// render exam.html -> m{n}.png (+ boxes.json, line geometry).  usage: node render.js [page numbers "1,2,.."] [out.pdf]
const pages = require('./pages.js');
(async () => {
  const b = await pages.launch();
  try { await pages.render(b, process.env.EXAM, process.argv[2], process.argv[3]); } finally { await b.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
