// 登录态自愈模块：出图前自动检查/刷新/重登，避免"账号掉了就得手动重登"。
//
// 两个后端行为不同（2026-12 实测）：
//   - hellogen：登录态含长期 hg_refresh cookie，页面加载时前端会自动
//     POST /api/auth/refresh 换发新 access token。因此只要 refresh 未过期，
//     用无头浏览器打开一次页面即可静默续期，并把新登录态写回磁盘。
//   - zai（image.z.ai / Google 账号）：无可用自动刷新，掉线后跳邮箱+密码+
//     验证码页。无法无人值守登录，只能自动弹 Chrome 请用户登录一次，
//     检测到登录后保存新登录态，供后续出图复用。
//
// 用法（由 gen 脚本调用，一般无需手动执行）：
//   const guard = require('./auth_guard');
//   const ok = await guard.ensure('hellogen', STATE_PATH);
//   const ok = await guard.ensure('zai', STATE_PATH);
// 手动检查：node scripts/auth_guard.js hellogen / node scripts/auth_guard.js zai
const { chromium } = require('playwright-core');
const path = require('path');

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

// 检查登录态是否有效（z.ai 无刷新能力，只看是否有效）
async function checkValid(statePath, backend, timeoutMs = 30000) {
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
 * - hellogen：先尝试静默刷新（用 refresh token），失败才弹窗登录
 * - zai：先检查，失效则弹窗登录（Google 登录无法自动化）
 */
async function ensure(backend, statePath, options = {}) {
  const fs = require('fs');
  const waitSec = options.waitSec || 360;
  if (!fs.existsSync(statePath)) {
    console.error('[auth] 未找到登录态文件，需要首次登录');
    return await interactiveLogin(statePath, backend, waitSec);
  }
  if (backend === 'hellogen') {
    const ok = await silentRefreshHellogen(statePath);
    if (ok) return true;
    console.error('[auth] HelloGen 静默续期失败（refresh token 也可能已过期）');
    return await interactiveLogin(statePath, backend, waitSec);
  }
  if (backend === 'zai') {
    const ok = await checkValid(statePath, 'zai');
    if (ok) {
      console.error('[auth] image.z.ai 登录态有效');
      return true;
    }
    return await interactiveLogin(statePath, 'zai', waitSec);
  }
  throw new Error('未知后端：' + backend);
}

module.exports = { ensure, isLoggedIn, silentRefreshHellogen, checkValid, interactiveLogin };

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
