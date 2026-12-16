// 登录态自愈模块：出图前自动检查/刷新/重登，避免"账号掉了就得手动重登"。
//
// 两个后端行为不同（2026-12 实测）：
//   - hellogen：登录态含长期 hg_refresh cookie，页面加载时前端会自动
//     POST /api/auth/refresh 换发新 access token。因此只要 refresh 未过期，
//     用无头浏览器打开一次页面即可静默续期，并把新登录态写回磁盘。
//   - zai（image.z.ai）：无可用自动刷新。掉线后先做"凭证存在性 + 页面"双重
//     判定，避免空壳态（仅 WAF 的 acw_tc / locale）被误判有效。
//
// 重登优先级（ensure）：
//   1) 静默续期（仅 hellogen）/ 有效性检查
//   2) 邮箱密码无头自动填表重登（凭证从环境变量读取，仅当已配置）
//   3) 本地弹窗人工登录（云端 HEADLESS_ONLY 下直接返回 false，走降级链）
//
// 邮箱密码自动登录所需环境变量（只存 GitHub Secret / 本机环境，绝不写进代码）：
//   hellogen: HELLOGEN_EMAIL / HELLOGEN_PASSWORD
//   zai:      ZAI_EMAIL      / ZAI_PASSWORD
// 说明：账号需先人工注册并激活；自动填表无法处理短信/图形验证码、陌生设备
//       二次验证与风控拦截。若站点触发上述拦截，自动登录会失败并打诊断日志，
//       上层降级到下一后端。
//
// 用法（由 gen 脚本调用，一般无需手动执行）：
//   const guard = require('./auth_guard');
//   const ok = await guard.ensure('hellogen', STATE_PATH);
//   const ok = await guard.ensure('zai', STATE_PATH);
// 手动检查：node scripts/auth_guard.js hellogen / node scripts/auth_guard.js zai
const { chromium } = require('playwright-core');
const path = require('path');
const fs = require('fs');

const CHROME = process.env.CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
// 云端/GitHub Actions 是无显示器的无头环境，无法弹窗登录。
// 命中时 interactiveLogin 直接返回 false，让降级链快速切到下一后端，
// 而不是傻等 6 分钟登录超时。本地默认仍可自动弹窗重登。
const HEADLESS_ONLY = (
  process.env.SHORTVIDEO_CLOUD === '1'
  || process.env.CI === 'true'
  || process.env.GITHUB_ACTIONS === 'true'
  || process.env.SHORTVIDEO_NO_LOGIN === '1'
);
const URLS = {
  hellogen: 'https://hellogen.ai/studio/?tab=premium',
  zai: 'https://image.z.ai/',
};

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

// 读取登录态文件（缺失/损坏时返回空壳结构）
function readState(statePath) {
  try { return JSON.parse(fs.readFileSync(statePath, 'utf8')); }
  catch (_) { return { cookies: [], origins: [] }; }
}

// 判断本地 state 文件里是否存在真正的会话凭证（而非 WAF/语言等临时 cookie）。
// 这是 z.ai 空壳态误判的前置防线：仅靠页面 DOM 不可靠。
function hasSessionCredential(statePath, backend) {
  const st = readState(statePath);
  const cookieNames = (st.cookies || []).map(c => c.name);
  const lsKeys = [];
  (st.origins || []).forEach(o => (o.localStorage || []).forEach(k => lsKeys.push(k.name)));
  if (backend === 'hellogen') {
    return cookieNames.includes('hg_refresh')
      || lsKeys.includes('hg_access')
      || lsKeys.includes('hg_uid');
  }
  // zai：剔除 WAF/语言/CSRF cookie 后，其余会话 cookie 或任意 localStorage 即视为有凭证
  const ignored = ['acw_tc', 'locale', 'csrf_token', '_csrf', 'csrftoken'];
  const sessionCookies = cookieNames.filter(n => !ignored.includes(n));
  return sessionCookies.length > 0 || lsKeys.length > 0;
}

// 判断当前页面是否已登录
async function isLoggedIn(page, backend) {
  const body = await page.locator('body').innerText().catch(() => '');
  if (backend === 'hellogen') {
    const wall = /Sign in with Google|Continue with Email|Welcome to HelloGen/i.test(body);
    const editors = await page.locator('textarea, [contenteditable="true"], [role="textbox"]').count().catch(() => 0);
    return !wall && editors > 0;
  }
  // z.ai：未登录时也有"开始生成"，必须看"登录"按钮是否消失 + 有输入框
  const loginBtn = await page.getByRole('button', { name: /^登录$|^Login$/ }).count().catch(() => 0);
  const editors = await page.locator('textarea, [contenteditable="true"], [role="textbox"]').count().catch(() => 0);
  return loginBtn === 0 && editors > 0;
}

// 静默刷新 HelloGen 登录态：无头打开页面，等前端自动 refresh，写回 state
async function silentRefreshHellogen(statePath, timeoutMs = 45000) {
  const browser = await chromium.launch({
    executablePath: CHROME, headless: true, args: ['--no-sandbox'],
  });
  try {
    const context = await browser.newContext({
      ignoreHTTPSErrors: true, locale: 'zh-CN', viewport: { width: 1440, height: 900 },
      storageState: statePath,
    });
    const page = await context.newPage();
    let meOk = false;
    page.on('response', res => {
      if (res.url().includes('/api/auth/me') && res.status() === 200) meOk = true;
    });
    await page.goto(URLS.hellogen, { waitUntil: 'domcontentloaded', timeout: 60000 }).catch(() => {});
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline && !meOk) await sleep(1000);
    const ok = meOk || (await isLoggedIn(page, 'hellogen'));
    if (ok) {
      // 前端已用 refresh 换到新 access token，写回磁盘供后续复用
      await context.storageState({ path: statePath });
      console.error('[auth] HelloGen 登录态已静默续期并保存');
    }
    return ok;
  } finally {
    await browser.close().catch(() => {});
  }
}

// 检查登录态是否有效（先做凭证存在性前置，再看页面）
async function checkValid(statePath, backend, timeoutMs = 30000) {
  if (!hasSessionCredential(statePath, backend)) return false;
  const browser = await chromium.launch({
    executablePath: CHROME, headless: true, args: ['--no-sandbox'],
  });
  try {
    const context = await browser.newContext({
      ignoreHTTPSErrors: true, locale: 'zh-CN', viewport: { width: 1440, height: 900 },
      storageState: statePath,
    });
    const page = await context.newPage();
    await page.goto(URLS[backend], { waitUntil: 'domcontentloaded', timeout: 60000 }).catch(() => {});
    const deadline = Date.now() + timeoutMs;
    let ok = false;
    while (Date.now() < deadline) {
      ok = await isLoggedIn(page, backend);
      if (ok) break;
      await sleep(1000);
    }
    return ok;
  } finally {
    await browser.close().catch(() => {});
  }
}

// 邮箱密码无头自动登录：从环境变量读凭证，填表提交，成功后导出新 state。
// 凭证缺失时直接返回 false；不打印邮箱/密码值。
async function autoLoginPassword(statePath, backend, timeoutMs = 60000) {
  const credMap = {
    hellogen: { email: process.env.HELLOGEN_EMAIL, password: process.env.HELLOGEN_PASSWORD },
    zai: { email: process.env.ZAI_EMAIL, password: process.env.ZAI_PASSWORD },
  };
  const cred = credMap[backend];
  if (!cred || !cred.email || !cred.password) {
    console.error('[auth] 未配置邮箱/密码环境变量，跳过自动密码登录 (' + backend + ')');
    return false;
  }

  const browser = await chromium.launch({
    executablePath: CHROME, headless: true, args: ['--no-sandbox'],
  });
  try {
    // 用全新 context，不加载旧 state，避免失效 cookie 干扰表单提交
    const context = await browser.newContext({
      ignoreHTTPSErrors: true, locale: 'zh-CN', viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();
    await page.goto(URLS[backend], { waitUntil: 'domcontentloaded', timeout: 60000 }).catch(() => {});
    await page.waitForTimeout(2500);

    if (backend === 'hellogen') {
      const emailBtn = page.getByRole('button', { name: /Continue with Email/i }).first();
      if (await emailBtn.count()) {
        await emailBtn.click().catch(() => {});
        await page.waitForTimeout(1500);
      }
      await page.fill('input[type=email]', cred.email).catch(() => {});
      await page.fill('input[type=password]', cred.password).catch(() => {});
      const submit = page.getByRole('button', { name: /Sign in/i }).first();
      if (await submit.count()) await submit.click().catch(() => {});
    } else {
      const loginBtn = page.getByRole('button', { name: /^登录$|^Login$/ }).first();
      if (await loginBtn.count()) await loginBtn.click().catch(() => {});
      // z.ai 跳转到 chat.z.ai/auth 的 OAuth 授权页
      await page.waitForURL(/auth/, { timeout: 20000 }).catch(() => {});
      await page.fill('input[name=email]', cred.email).catch(() => {});
      await page.fill('input[name=current-password]', cred.password).catch(() => {});
      const submit = page.getByRole('button', { name: /^登录$|^Login$/ }).first();
      if (await submit.count()) await submit.click().catch(() => {});
    }

    const deadline = Date.now() + timeoutMs;
    let ok = false;
    let failText = '';
    while (Date.now() < deadline) {
      await page.waitForTimeout(1500);
      const body = await page.locator('body').innerText().catch(() => '');
      if (/invalid|incorrect|wrong password|账号不存在|密码错误|验证码|captcha|verification code|too many|异常|locked|已锁定/i.test(body)) {
        failText = body.replace(/\s+/g, ' ').slice(0, 200);
      }
      if (await isLoggedIn(page, backend)) { ok = true; break; }
    }

    if (ok) {
      await page.waitForTimeout(2000);
      await context.storageState({ path: statePath });
      console.error('[auth] 邮箱密码自动登录成功，登录态已保存 (' + backend + ')');
      return true;
    }
    console.error('[auth] 自动密码登录未成功' + (failText ? '；页面提示: ' + failText : '') + '（可能触发验证码/设备验证/风控，或账号密码有误）');
    return false;
  } catch (e) {
    console.error('[auth] 自动密码登录异常: ' + e.message);
    return false;
  } finally {
    await browser.close().catch(() => {});
  }
}

// 弹窗让用户登录，登录后保存登录态
async function interactiveLogin(statePath, backend, waitSec = 360) {
  // 云端无显示器：不弹窗、不等待，直接失败让上层降级到下一后端。
  if (HEADLESS_ONLY) {
    console.error('[auth] 云端无交互环境，' +
      (backend === 'hellogen' ? 'HelloGen' : 'image.z.ai') +
      ' 登录态失效，跳过弹窗登录（改用降级链后续后端）');
    return false;
  }
  console.error('[auth] 登录态已失效，自动打开 Chrome，请手动登录 ' +
    (backend === 'hellogen' ? 'HelloGen' : 'image.z.ai') +
    '（最多 ' + Math.round(waitSec / 60) + ' 分钟）...');
  const browser = await chromium.launch({
    executablePath: CHROME, headless: false,
    args: ['--no-sandbox', '--disable-blink-features=AutomationControlled', '--new-window'],
  });
  try {
    const context = await browser.newContext({
      ignoreHTTPSErrors: true, locale: 'zh-CN', viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();
    await page.goto(URLS[backend], { waitUntil: 'domcontentloaded', timeout: 60000 }).catch(() => {});
    await page.bringToFront().catch(() => {});
    const deadline = Date.now() + waitSec * 1000;
    let ok = false;
    while (Date.now() < deadline) {
      await sleep(2000);
      ok = await isLoggedIn(page, backend);
      if (ok) break;
    }
    if (!ok) {
      console.error('[auth] 等待登录超时，未检测到登录成功');
      return false;
    }
    await sleep(2000);
    await context.storageState({ path: statePath });
    console.error('[auth] 登录成功，登录态已保存 ->', statePath);
    return true;
  } finally {
    await browser.close().catch(() => {});
  }
}

/**
 * 确保登录态可用。返回 true/false。
 * - hellogen：先静默刷新（refresh token），失败再邮箱密码自动登录，最后弹窗人工登录
 * - zai：先凭证+页面双重校验，失效再邮箱密码自动登录，最后弹窗人工登录
 */
async function ensure(backend, statePath, options = {}) {
  const waitSec = options.waitSec || 360;
  if (!fs.existsSync(statePath)) {
    console.error('[auth] 未找到登录态文件，先尝试邮箱密码自动登录');
    if (await autoLoginPassword(statePath, backend)) return true;
    return await interactiveLogin(statePath, backend, waitSec);
  }
  if (backend === 'hellogen') {
    const ok = await silentRefreshHellogen(statePath);
    if (ok) return true;
    console.error('[auth] HelloGen 静默续期失败（refresh token 也可能已过期），尝试邮箱密码自动登录');
    if (await autoLoginPassword(statePath, backend)) return true;
    return await interactiveLogin(statePath, backend, waitSec);
  }
  if (backend === 'zai') {
    if (!hasSessionCredential(statePath, 'zai')) {
      console.error('[auth] zai 本地态无有效会话凭证，尝试邮箱密码自动登录');
    } else {
      const ok = await checkValid(statePath, 'zai');
      if (ok) {
        console.error('[auth] image.z.ai 登录态有效');
        return true;
      }
      console.error('[auth] image.z.ai 登录态已失效，尝试邮箱密码自动登录');
    }
    if (await autoLoginPassword(statePath, 'zai')) return true;
    return await interactiveLogin(statePath, 'zai', waitSec);
  }
  throw new Error('未知后端：' + backend);
}

module.exports = {
  ensure, isLoggedIn, silentRefreshHellogen, checkValid,
  interactiveLogin, autoLoginPassword, hasSessionCredential, readState,
};

// 直接运行时做一次检查
if (require.main === module) {
  const backend = process.argv[2];
  const map = {
    hellogen: path.join(__dirname, '.hellogen-state.json'),
    zai: path.join(__dirname, '.zai-state.json'),
  };
  if (!backend || !map[backend]) {
    console.error('用法: node scripts/auth_guard.js hellogen|zai');
    process.exit(2);
  }
  ensure(backend, map[backend]).then(ok => {
    console.log(ok ? 'AUTH_OK' : 'AUTH_FAIL');
    process.exit(ok ? 0 : 1);
  }).catch(e => { console.error('ERROR:', e.message); process.exit(1); });
}
