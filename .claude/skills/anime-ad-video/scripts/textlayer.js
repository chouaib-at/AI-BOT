// Render text layers (captions, end card) with Chromium: correct Arabic shaping, RTL, emoji.
//   node textlayer.js JOB.json
// JOB = {W, H, fonts: "/abs/fonts/dir", items: [{out, html, full}]}
//   full=false -> transparent PNG cropped to #c (a caption);  full=true -> W x H JPEG of the page.
const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  const css = `
    @font-face{font-family:Taj;src:url('file://${job.fonts}/Tajawal-Medium.ttf');font-weight:500}
    @font-face{font-family:Taj;src:url('file://${job.fonts}/Tajawal-Bold.ttf');font-weight:700}
    @font-face{font-family:Taj;src:url('file://${job.fonts}/Tajawal-ExtraBold.ttf');font-weight:800}
    html,body{margin:0;background:transparent}
    body{font-family:Taj,'Noto Color Emoji',sans-serif;width:${job.W}px;height:${job.H}px;position:relative;overflow:hidden}`;
  const b = await chromium.launch({ args: ['--allow-file-access-from-files'] });
  const p = await b.newPage({ viewport: { width: job.W, height: job.H } });
  for (const it of job.items) {
    // load from a file:// page so local fonts, logo and backgrounds are allowed
    const page = it.out.replace(/\.[a-z]+$/, '') + '.html';
    fs.writeFileSync(page, `<!doctype html><html><head><meta charset="utf-8"><style>${css}${it.css || ''}</style></head><body>${it.html}</body></html>`);
    await p.goto('file://' + page, { waitUntil: 'load' });
    await p.evaluate(() => document.fonts.ready);
    await p.evaluate(() => Promise.all([...document.images].map(i => i.complete ? 1 : new Promise(r => { i.onload = i.onerror = r; }))));
    if (it.full) {
      await p.screenshot({ path: it.out, type: 'jpeg', quality: 94 });
    } else {
      const el = await p.$('#c');
      await el.screenshot({ path: it.out, omitBackground: true });
    }
  }
  await b.close();
})();
