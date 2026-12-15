// 一次性登录：弹出 Chrome，用户手动登录 https://image.z.ai/，保存登录态供后续自动出图复用。
// 登录态含你的凭据，已加入 .gitignore，绝不入库。
// 同时打印页面按钮/输入框与网络接口，便于确认生成链路。
const { chromium } = require('playwright-core');
const path = require('path');

const STATE_PATH = path.join(__dirname, '.zai-state.json');
const CHROME = process.env.CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const HOME = 'https://image.z.ai/';

(async () => {
  console.log('LAUNCH: 正在启动 Chrome（若无反应请检查任务栏，窗口可能被其他窗口挡住）...');
  const browser = await chromium.launch({
    executablePath: CHROME,
    headless: false,
    args: ['--no-sandbox', '--disable-blink-features=AutomationControlled', '--new-window'],
  });
  const context = await browser.newContext({ ignoreHTTPSErrors: true, locale: 'zh-CN', viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();

  const apiCalls = [];
  let capturedReq = null;
  let capturedRes = null;
  page.on('request', req => {
    const u = req.url();
    if (/\/api\/|api\./.test(u)) {
      let bd = '';
      try { bd = (req.postData() || '').slice(0, 2000); } catch (_) {}
      apiCalls.push(`${req.method()} ${u}${bd ? ' | body: ' + bd : ''}`);
      if (u.includes('/api/proxy/images/generate') && req.method() === 'POST') {
        capturedReq = { url: u, body: bd, headers: req.headers() };
      }
    }
  });
  page.on('response', async res => {
    if (res.url().includes('/api/proxy/images/generate')) {
      try { capturedRes = { status: res.status(), body: (await res.text()).slice(0, 4000) }; } catch (_) {}
    }
  });

  await page.goto(HOME, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.bringToFront().catch(() => {});
  console.log('LOGIN_WAIT: 请在弹出的 Chrome 窗口手动登录 image.z.ai（Google/邮箱/手机），登录后脚本自动继续...');

  let loggedIn = false;
  for (let i = 0; i < 180; i++) { // 最多等待 6 分钟
    await page.waitForTimeout(2000);
    let body = '';
    try { body = await page.locator('body').innerText(); } catch (_) {}
    // 注意：未登录时也能看到「开始生成」，所以必须用「登录」按钮是否消失来判断。
    const loginBtn = await page.getByRole('button', { name: /^登录$|^Login$/ }).count().catch(() => 0);
    const editorCount = await page.locator('textarea, [contenteditable="true"], [role="textbox"]').count().catch(() => 0);
    if (loginBtn === 0 && editorCount > 0) { loggedIn = true; break; }
  }

  if (!loggedIn) {
    console.log('LOGIN_TIMEOUT: 未检测到生成界面。请重试或检查是否登录成功。');
    await browser.close();
    process.exit(2);
  }

  await page.waitForTimeout(2500);
  await context.storageState({ path: STATE_PATH });
  console.log('LOGIN_OK: 登录态已保存 ->', STATE_PATH);

  // 抓一次真实生成请求，确认接口参数（只生成 1 张测试图，消耗你账号的免费额度）
  console.log('CAPTURE_WAIT: 请在当前 Chrome 窗口输入一句提示词并点一次「开始生成」，脚本会抓取生成接口；最多等 180 秒...');
  const capDeadline = Date.now() + 180000;
  while (Date.now() < capDeadline && !capturedReq) await page.waitForTimeout(2000);
  if (capturedReq) {
    await page.waitForTimeout(3000);
    console.log('=== GENERATE REQUEST ===');
    console.log(JSON.stringify(capturedReq, null, 2));
    console.log('=== GENERATE RESPONSE ===');
    console.log(JSON.stringify(capturedRes, null, 2));
  } else {
    console.log('CAPTURE_SKIPPED: 未捕获生成请求（不影响登录态，网页自动化脚本仍可用）');
  }

  console.log('=== URL ===');
  console.log(page.url());
  console.log('=== BODY (first 2500) ===');
  console.log((await page.locator('body').innerText()).slice(0, 2500));
  console.log('=== BUTTONS ===');
  for (const b of (await page.locator('button').all()).slice(0, 60)) {
    const t = (await b.innerText()).trim().slice(0, 60);
    console.log('-', JSON.stringify(t), '| aria:', await b.getAttribute('aria-label'));
  }
  console.log('=== EDITABLES ===');
  for (const sel of ['textarea', '[contenteditable="true"]', '[role="textbox"]', 'input']) {
    for (const el of (await page.locator(sel).all()).slice(0, 12)) {
      console.log(sel, '| ph:', await el.getAttribute('placeholder'), '| type:', await el.getAttribute('type'), '| name:', await el.getAttribute('name'));
    }
  }
  console.log('=== API CALLS (unique) ===');
  console.log([...new Set(apiCalls)].slice(0, 100).join('\n') || '(none)');

  await browser.close();
})().catch(e => { console.error('ERROR:', e.message); process.exit(1); });
