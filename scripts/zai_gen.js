// image.z.ai（GLM-Image 免费网页）文生图：复用本地登录态，模拟网页操作并下载结果图。
//
// 用法：
//   node scripts/zai_gen.js "水墨画，金色莲花，右侧留白，无文字" --out data/素材/背景/x.jpg
//   node scripts/zai_gen.js "..." --out x.jpg --aspect 16:9 --timeout 150
//
// 前置：先运行 node scripts/zai_login.js 手动登录一次（登录态存 scripts/.zai-state.json，已 gitignore）。
// 说明：这是网页自动化方案，依赖 image.z.ai 前端结构；改版/加验证码可能失效。
//       免费账号有每日额度与排队，批量出图请自行评估条款与限流风险。
const { chromium } = require('playwright-core');
const fs = require('fs');
const path = require('path');

const BASE = path.resolve(__dirname, '..');
const STATE_PATH = path.join(__dirname, '.zai-state.json');
const CHROME = process.env.CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const HOME = 'https://image.z.ai/';

function parseArgs(argv) {
  const a = { prompt: '', out: '', aspect: '16:9', timeout: 150, headless: true };
  const pos = [];
  for (let i = 0; i < argv.length; i++) {
    const s = argv[i];
    if (s === '--out') a.out = argv[++i];
    else if (s === '--aspect') a.aspect = argv[++i];
    else if (s === '--timeout') a.timeout = parseInt(argv[++i], 10) || 150;
    else if (s === '--headed') a.headless = false;
    else if (s.startsWith('--')) { /* ignore */ }
    else pos.push(s);
  }
  a.prompt = pos.join(' ');
  return a;
}

function collectUrls(obj, bag) {
  if (!obj) return;
  if (typeof obj === 'string') {
    if (/^https?:\/\//.test(obj) && /\.(jpg|jpeg|png|webp)(\?|$)/i.test(obj)) bag.add(obj);
    return;
  }
  if (Array.isArray(obj)) { obj.forEach(v => collectUrls(v, bag)); return; }
  if (typeof obj === 'object') { Object.values(obj).forEach(v => collectUrls(v, bag)); }
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (!args.prompt) { console.error('用法: node scripts/zai_gen.js "画面描述" --out <路径>'); process.exit(2); }
  if (!args.out) { console.error('请用 --out 指定输出路径'); process.exit(2); }
  if (!fs.existsSync(STATE_PATH)) {
    console.error('缺少登录态：请先运行 node scripts/zai_login.js 登录一次');
    process.exit(3);
  }

  const out = path.isAbsolute(args.out) ? args.out : path.join(BASE, args.out);
  const browser = await chromium.launch({ executablePath: CHROME, headless: args.headless, args: ['--no-sandbox'] });
  const context = await browser.newContext({
    ignoreHTTPSErrors: true, locale: 'zh-CN', viewport: { width: 1440, height: 900 },
    storageState: STATE_PATH,
  });
  const page = await context.newPage();
  const found = new Set();

  page.on('response', async res => {
    const url = res.url();
    if (!/\/api\//.test(url)) return;
    try {
      const ct = res.headers()['content-type'] || '';
      if (/image\//.test(ct) && res.ok()) { found.add(url); return; }
      if (/json/.test(ct)) collectUrls(await res.json(), found);
    } catch (_) {}
  });

  try {
    await page.goto(HOME, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForTimeout(2500);
    const body0 = await page.locator('body').innerText().catch(() => '');
    if (!/Start Generation|开始生成|生成图片/i.test(body0)) {
      throw new Error('登录态已失效或页面结构变化：请重新运行 node scripts/zai_login.js');
    }

    // 设置画幅：先点比例下拉（如 9:16），再选目标比例按钮
    const ratioTrigger = page.locator('button').filter({ hasText: /^(1:1|3:4|4:3|16:9|9:16|21:9|9:21)$/ }).first();
    if (await ratioTrigger.count()) {
      await ratioTrigger.click().catch(() => {});
      await page.waitForTimeout(500);
      const opt = page.getByRole('button', { name: args.aspect, exact: true }).last();
      if (await opt.count()) {
        await opt.click();
      } else {
        throw new Error('比例选项中未找到 ' + args.aspect + '（页面结构可能变化）');
      }
      await page.waitForTimeout(400);
    }

    // 记录生成前已有图片，避免误取画廊旧图
    const before = await page.locator('img[src^="http"]').evaluateAll(els => els.map(e => e.src));

    const editor = page.locator('textarea:visible, [contenteditable="true"]:visible, [role="textbox"]:visible').first();
    if (!await editor.count()) throw new Error('未找到提示词输入框，页面结构可能已改版');
    await editor.fill(args.prompt);
    await page.waitForTimeout(500);

    const btn = page.getByRole('button', { name: /Start Generation|开始生成|生成图片|Generate/i }).first();
    if (!await btn.count()) throw new Error('未找到生成按钮，页面结构可能已改版');
    await btn.click();
    console.error('[zai] 已提交生成请求，等待出图（最多 ' + args.timeout + 's）...');

    const deadline = Date.now() + args.timeout * 1000;
    let imageUrl = '';
    while (Date.now() < deadline) {
      // 网络响应里新出现的图片 URL
      for (const u of found) { if (!before.includes(u)) { imageUrl = u; break; } }
      if (!imageUrl) {
        // 页面上新出现的图片元素
        const now = await page.locator('img[src^="http"]').evaluateAll(els => els.map(e => e.src));
        const fresh = now.filter(u => !before.includes(u) && /\.(jpg|jpeg|png|webp)(\?|$)/i.test(u));
        if (fresh.length) imageUrl = fresh[fresh.length - 1];
      }
      if (imageUrl) break;
      const body = await page.locator('body').innerText().catch(() => '');
      if (/生成失败|failed|insufficient|额度不足|quota/i.test(body)) {
        throw new Error('页面提示生成失败或额度不足');
      }
      await page.waitForTimeout(2500);
    }
    if (!imageUrl) throw new Error('等待超时：未拿到结果图。可能额度用尽/排队过长/页面结构变化。');

    const imgRes = await context.request.get(imageUrl, { timeout: 60000 });
    const buf = await imgRes.body();
    if (!imgRes.ok() || buf.length < 1000) throw new Error('结果图下载失败: HTTP ' + imgRes.status());
    fs.mkdirSync(path.dirname(out), { recursive: true });
    fs.writeFileSync(out, buf);
    console.log(JSON.stringify({ ok: true, out, bytes: buf.length, aspect: args.aspect, source: imageUrl }));
    await browser.close();
  } catch (e) {
    console.error('GEN_FAIL:', e.message);
    await browser.close().catch(() => {});
    process.exit(1);
  }
}

main();
