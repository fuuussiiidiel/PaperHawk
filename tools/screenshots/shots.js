const { chromium } = require('playwright'); const B='http://127.0.0.1:8090'; const out=process.argv[2];
async function session(browser, user, opts={}) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, locale: 'de-DE', colorScheme: opts.dark ? 'dark' : 'light' });
  if (opts.dark) await ctx.addInitScript(() => { try { localStorage.setItem('theme', 'dark') } catch {} });
  const p = await ctx.newPage(); p.errors = []; p.on('pageerror', e => p.errors.push(e.message));
  await p.goto(B + '/login'); await p.fill('#username', user); await p.fill('#password', 'vorfuehrung-2026');
  await p.click('button[type=submit]'); await p.waitForURL(B + '/'); await p.waitForTimeout(1200); return p;
}
const shot = async (p, name, full=false) => { await p.waitForTimeout(700); await p.screenshot({ path: `${out}/${name}.png`, fullPage: full }); console.log(name) };
(async () => {
  const browser = await chromium.launch();
  // Anmeldung
  { const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, locale: 'de-DE' });
    const p = await ctx.newPage(); await p.goto(B + '/login'); await p.waitForTimeout(800); await shot(p, '00-anmeldung'); }
  const a = await session(browser, 'sebastian');
  await shot(a, '01-dashboard');
  await a.click('text=Alle Kunden >> nth=0'); await a.waitForTimeout(400); await shot(a, '02-kundenwahl'); await a.keyboard.press('Escape');
  const id = await a.evaluate(async () => (await (await fetch('/api/printers')).json()).find(x => x.host === '192.0.2.11').id);
  await a.goto(`${B}/drucker/${id}`); await a.waitForTimeout(1500);
  await a.setViewportSize({ width: 1440, height: 1700 }); await shot(a, '03-drucker-detail'); await a.setViewportSize({ width: 1440, height: 900 });
  await a.goto(B + '/drucker'); await shot(a, '04-druckerliste');
  await a.goto(B + '/verbrauchsmaterial'); await shot(a, '05-verbrauchsmaterial');
  await a.goto(B + '/berichte'); await a.waitForTimeout(800);
  await a.locator('button[role=combobox]').last().click(); await a.click('[role=option]:has-text("Kunde")'); await a.waitForTimeout(800);
  await a.setViewportSize({ width: 1440, height: 1300 }); await shot(a, '06-berichte'); await a.setViewportSize({ width: 1440, height: 900 });
  await a.goto(B + '/sicherheit'); await a.waitForTimeout(800);
  await a.setViewportSize({ width: 1440, height: 1250 }); await shot(a, '07-sicherheit'); await a.setViewportSize({ width: 1440, height: 900 });
  await a.goto(B + '/admin/firmware'); await shot(a, '08-firmware');
  await a.goto(B + '/admin/kunden'); await shot(a, '09-kunden');
  await a.goto(B + '/admin/benutzer'); await shot(a, '10-benutzer');
  await a.goto(B + '/admin/sicherheitsrichtlinien'); await shot(a, '11-sicherheitsrichtlinien');
  await a.goto(B + '/admin/zugangsdaten'); await shot(a, '12-zugangsdaten');
  await a.goto(B + '/admin/netzsuche'); await shot(a, '16-netzsuche');
  await a.goto(B + '/admin/zertifikate'); await a.waitForTimeout(800); await shot(a, '17-zertifikate');
  // Kunden-Admin
  const s = await session(browser, 'schule.musterstadt'); await shot(s, '13-kundenadmin-dashboard');
  // dunkel
  const d = await session(browser, 'sebastian', { dark: true }); await shot(d, '14-dashboard-dunkel');
  // Handy
  { const ctx = await browser.newContext({ ...require('playwright').devices['iPhone 13'], locale: 'de-DE', storageState: await a.context().storageState() });
    const m = await ctx.newPage(); await m.goto(B + '/'); await m.waitForTimeout(1500); await m.screenshot({ path: `${out}/15-handy.png` }); console.log('15-handy'); }
  console.log('Fehler:', [...a.errors, ...s.errors, ...d.errors]);
  await browser.close();
})().catch(e => { console.error(e.message.split('\n')[0]); process.exit(1) });
