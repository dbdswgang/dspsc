// 一次性登录：弹出 Chrome，用户手动登录 HelloGen，脚本保存登录态供后续自动出图复用。
// 登录态含你的凭据，已加入 .gitignore，绝不入库。
const { chromium } = require('playwright-core');

const STATE_PATH = 'scripts/.hellogen-state.json';

(async () => {
  const browser = await chromium.launch({
    executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless: false,
    args: ['--no-sandbox', '--disable-blink-features=AutomationControlled'],
  });
  const context = await browser.newContext({ ignoreHTTPSErrors: true, locale: 'zh-CN' });
  const page = await context.newPage();

  const apiCalls = [];
  page.on('request', req => {
    const u = req.url();
    if (/api\.hellogen\.ai/.test(u)) apiCalls.push(`${req.method()} ${u}`);
  });

  await page.goto('https://hellogen.ai/studio/?tab=premium&model=z-image-turbo', {
    waitUntil: 'domcontentloaded', timeout: 60000,
  });

  console.log('LOGIN_WAIT: 请在弹出的 Chrome 窗口手动登录 HelloGen（Google 或邮箱），登录后脚本自动继续...');

  let loggedIn = false;
  for (let i = 0; i < 180; i++) { // 最多等待 6 分钟
    await page.waitForTimeout(2000);
    let body = '';
    try { body = await page.locator('body').innerText(); } catch (_) {}
    const hasLoginWall = body.includes('Welcome to HelloGen') || body.includes('Sign in with Google') || body.includes('Continue with Email');
    const editorCount = await page.locator('textarea, [contenteditable="true"], [role="textbox"]').count().catch(() => 0);
    const hasGenerate = body.includes('Generate') || body.includes('生成') || body.includes('Describe');
    if (!hasLoginWall && (editorCount > 0 || hasGenerate)) { loggedIn = true; break; }
  }

  if (!loggedIn) {
    console.log('LOGIN_TIMEOUT: 未检测到登录成功。请重试。');
    await browser.close();
    process.exit(2);
  }

  await page.waitForTimeout(3000);
  await context.storageState({ path: STATE_PATH });
  console.log('LOGIN_OK: 登录态已保存 ->', STATE_PATH);

  console.log('=== URL ===');
  console.log(page.url());
  console.log('=== BODY (first 3000) ===');
  console.log((await page.locator('body').innerText()).slice(0, 3000));
  console.log('=== BUTTONS ===');
  for (const b of (await page.locator('button').all()).slice(0, 40)) {
    const t = (await b.innerText()).trim().slice(0, 50);
    console.log('-', t, '| aria:', await b.getAttribute('aria-label'));
  }
  console.log('=== EDITABLES ===');
  for (const sel of ['textarea', '[contenteditable="true"]', '[role="textbox"]', 'input']) {
    for (const el of (await page.locator(sel).all()).slice(0, 10)) {
      console.log(sel, '| ph:', await el.getAttribute('placeholder'), '| type:', await el.getAttribute('type'));
    }
  }
  console.log('=== API CALLS (unique) ===');
  console.log([...new Set(apiCalls)].slice(0, 80).join('\n') || '(none)');

  await browser.close();
})().catch(e => { console.error('ERROR:', e.message); process.exit(1); });
