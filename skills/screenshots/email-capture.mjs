// Screenshot rendered backend emails (see "Backend emails" in SKILL.md).
//
//   node ~/.agents/skills/screenshots/email-capture.mjs <html dir> <png dir> <before|after>
//
// Shoots every <name>.html in <html dir> to <png dir>/<name>-<suffix>.png. Playwright is
// loaded from the envoyai-web checkout by path, so nothing is copied into any repo.
import { mkdirSync, readdirSync } from 'node:fs';
import { homedir } from 'node:os';
import { join, resolve } from 'node:path';

const [, , src, dst, suffix] = process.argv;
if (!src || !dst || !suffix) {
  console.error('usage: email-capture.mjs <html dir> <png dir> <before|after>');
  process.exit(2);
}
const { chromium } = await import(join(homedir(), 'dev/envoyai-web/node_modules/playwright/index.mjs'));
mkdirSync(dst, { recursive: true });
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 680, height: 900 }, deviceScaleFactor: 2 });
for (const file of readdirSync(src).filter((f) => f.endsWith('.html')).sort()) {
  await page.goto(`file://${resolve(src, file)}`);
  await page.waitForLoadState('networkidle'); // the logo is a remote image
  // The notification email shell's grey backdrop holds the whole email; anything else is shot whole.
  const shell = page.locator('div[style*="background-color:#f4f5f7"]').first();
  const target = (await shell.count()) ? shell : page.locator('body');
  const out = join(dst, `${file.replace(/\.html$/, '')}-${suffix}.png`);
  await target.screenshot({ path: out });
  console.log(out);
}
await browser.close();
