// HelloGen 免费文生图（Z-Image Turbo，网页自动化，复用登录态）
//
// 抓包还原的内部链路（2026-12 核实）：
//   1) POST https://api.hellogen.ai/api/generate
//      body = {"prompt":"...","aspectRatio":"16:9","surface":"image"}  -> 202 {taskId}
//   2) GET  https://api.hellogen.ai/api/tasks/<taskId>/events   (SSE 流)
//      data 行含 status: queued|done 与 resultUrl: "/results/<taskId>.jpg"
//   3) GET  https://api.hellogen.ai/results/<taskId>.jpg  -> JPEG（无需登录态）
//
// 本脚本用 Playwright 复用 scripts/.hellogen-state.json 登录态触发提交并下载。
// 登录态由 hellogen_login.js 生成，已 gitignore。
//
// 用法：
//   node scripts/hellogen_gen.js "水墨画，金色莲花，右侧留白，无文字" --out data/素材/背景/x.jpg
//   node scripts/hellogen_gen.js "..." --out x.jpg --aspect 16:9 --timeout 90
//
// 注意：这是模拟真人操作网页的灰色方案，依赖 HelloGen 前端结构，改版可能失效；
//       免费账号每天有限额、有排队，批量调用有被限流/封号风险。请自行评估。
const { chromium } = require('playwright-core');
const fs = require('fs');
const path = require('path');
const authGuard = require('./auth_guard');

const BASE = path.resolve(__dirname, '..');
const STATE_PATH = path.join(__dirname, '.hellogen-state.json');
// 云端(CI)由 workflow 注入 CHROME=/usr/bin/google-chrome；本地回退 Windows 默认路径。
const CHROME = process.env.CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const API = 'https://api.hellogen.ai';

function sleepMs(ms) { return new Promise(r => setTimeout(r, ms)); }

function parseArgs(argv) {
  const a = { prompt: '', out: '', aspect: '16:9', timeout: 120, headless: true };
  const pos = [];
  for (let i = 0; i < argv.length; i++) {
    const s = argv[i];
    if (s === '--out') a.out = argv[++i];
    else if (s === '--aspect') a.aspect = argv[++i];
    else if (s === '--timeout') a.timeout = parseInt(argv[++i], 10) || 120;
    else if (s === '--headed') a.headless = false;
    else if (s.startsWith('--')) { /* ignore */ }
    else pos.push(s);
  }
  a.prompt = pos.join(' ');
  return a;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (!args.prompt) { console.error('用法: node scripts/hellogen_gen.js "画面描述" --out <路径>'); process.exit(2); }
  if (!args.out) { console.error('请用 --out 指定输出路径'); process.exit(2); }
  // 登录态自愈：先静默续期（refresh token），失败再邮箱密码自动登录，最后弹窗重登。
  // 这样即使 access token 掉了也不用手动跑 hellogen_login.js。
  const authOk = await authGuard.ensure('hellogen', STATE_PATH);
  if (!authOk) {
    console.error('GEN_FAIL: 登录未完成，无法出图');
    process.exit(3);
  }

  const out = path.isAbsolute(args.out) ? args.out : path.join(BASE, args.out);
  const browser = await chromium.launch({ executablePath: CHROME, headless: args.headless, args: ['--no-sandbox'] });
  const context = await browser.newContext({
    ignoreHTTPSErrors: true, locale: 'zh-CN', viewport: { width: 1440, height: 900 },
    storageState: STATE_PATH,
  });
  const page = await context.newPage();

  let taskId = '';
  page.on('response', async res => {
    if (res.url().includes('/api/generate') && res.request().method() === 'POST') {
      try {
        const d = await res.json();
        taskId = d.taskId || d.id || (d.task && d.task.id) || taskId;
      } catch (_) {}
    }
  });

  try {
    await page.goto('https://hellogen.ai/studio/?tab=premium', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForTimeout(2500);
    const body0 = await page.locator('body').innerText().catch(() => '');
    if (body0.includes('Sign in with Google') || body0.includes('Continue with Email')) {
      throw new Error('登录态已失效：请重新运行 node scripts/hellogen_login.js 登录');
    }

    // 设置比例
    const settings = page.locator('[aria-label="Settings"]').first();
    if (await settings.count()) {
      await settings.click().catch(() => {});
      await page.waitForTimeout(600);
      const opt = page.getByText(args.aspect, { exact: true }).first();
      if (await opt.count()) await opt.click().catch(() => {});
      await page.keyboard.press('Escape').catch(() => {});
      await page.waitForTimeout(300);
    }

    // 填词 + Ctrl+Enter 提交
    const ta = page.locator('textarea.create-prompt').first();
    await ta.fill(args.prompt);
    await page.waitForTimeout(400);
    await ta.focus();
    await page.keyboard.press('Control+Enter');
    console.error('[hellogen] 已提交生成请求，等待出图（最多 ' + args.timeout + 's）...');

    const deadline = Date.now() + args.timeout * 1000;
    // 先等 taskId（POST /api/generate 的响应 intercepted 到 taskId）
    while (!taskId && Date.now() < deadline) await page.waitForTimeout(500);
    if (!taskId) throw new Error('未拿到 taskId（生成请求可能未提交/被限流）');

    // 关键修复：SSE 事件流（/events）永不结束，重复 fetch 或 EventSource 都会
    //   在页面累积挂起连接导致 Page crashed，且本环境收不到事件。实测站点提供
    //   GET /api/tasks/<id> 轮询接口，返回 JSON：status/queuePosition/resultUrl。
    //   改为 Node 侧定时轮询该接口，不碰 SSE，页面稳定且能拿到结果。
    let resultUrl = '';
    let lastStatus = '';
    while (Date.now() < deadline) {
      const r = await context.request.get(API + '/api/tasks/' + taskId, { timeout: 30000 }).catch(() => null);
      if (r && r.ok()) {
        try {
          const d = await r.json();
          const status = d.status || '';
          if (status && status !== lastStatus) {
            lastStatus = status;
            console.error('[hellogen] 状态:', status, '| 队位:', d.queuePosition ?? '-', '| 预计:', d.etaMs ? Math.round(d.etaMs / 1000) + 's' : '-');
          }
          if (status === 'done' && d.resultUrl) { resultUrl = d.resultUrl; break; }
          if (status === 'failed' || d.error) throw new Error('生成失败: ' + (d.error || d.errorCode || 'unknown'));
        } catch (pe) {
          if (String(pe).startsWith('生成失败')) throw pe;
          // JSON 解析异常忽略，下轮重试
        }
      }
      await sleepMs(3000);
    }

    if (!resultUrl) throw new Error('等待超时：未拿到 resultUrl。可能免费次数用尽/排队过长/生成失败。');

    // 下载结果图：resultUrl 是 /results/<id>.jpg，域名用 api.hellogen.ai
    const url = resultUrl.startsWith('http') ? resultUrl : API + resultUrl;
    const imgRes = await context.request.get(url, { timeout: 60000 });
    const buf = await imgRes.body();
    if (!imgRes.ok() || buf.length < 1000) throw new Error('结果图下载失败: HTTP ' + imgRes.status());
    fs.mkdirSync(path.dirname(out), { recursive: true });
    fs.writeFileSync(out, buf);
    console.log(JSON.stringify({ ok: true, out, bytes: buf.length, aspect: args.aspect, taskId, source: url }));
    await browser.close();
  } catch (e) {
    console.error('GEN_FAIL:', e.message);
    await browser.close().catch(() => {});
    process.exit(1);
  }
}

main();
