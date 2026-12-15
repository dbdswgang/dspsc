// image.z.ai（GLM-Image 免费网页）文生图：复用本地登录态生成并下载 16:9 结果图。
//
// 抓包还原的内部链路（2026-12-15 核实）：
//   POST https://image.z.ai/api/proxy/images/generate
//   body = {"prompt":"...","ratio":"16:9","resolution":"1K","rm_label_watermark":true}
//   -> 200 {"code":200,"data":{"image":{"image_url":"https://.../z_image/xxx.png?签名..."}}}
//   结果图 OSS 直链常因 AccessKey 被禁用返回 403；网页自身用 Next.js 图片代理加载：
//   GET https://image.z.ai/_next/image?url=<encodeURIComponent(image_url)>&w=1920&q=90
//   实测该代理返回 200（内容为 JPEG 1728x960）。
//
// 用法：
//   node scripts/zai_gen.js "画面描述" --out data/素材/背景/x.jpg --api
//   node scripts/zai_gen.js "画面描述" --out x.jpg --api --timeout 150
//   node scripts/zai_gen.js "画面描述" --out x.jpg            （不用 --api 则模拟网页点击）
//
// 前置：先运行 node scripts/zai_login.js 手动登录一次（登录态存 scripts/.zai-state.json，已 gitignore）。
// 说明：非官方接口，依赖站点前端结构；改版/加验证码可能失效。免费账号有每日额度与排队，
//       批量调用有被限流风险，请自行评估条款。
const { chromium } = require('playwright-core');
const fs = require('fs');
const path = require('path');
const authGuard = require('./auth_guard');

const BASE = path.resolve(__dirname, '..');
const STATE_PATH = path.join(__dirname, '.zai-state.json');
const CHROME = process.env.CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const HOME = 'https://image.z.ai/';
const GENERATE_API = 'https://image.z.ai/api/proxy/images/generate';

function parseArgs(argv) {
  const a = { prompt: '', out: '', aspect: '16:9', resolution: '1K', timeout: 150, headless: true, api: false };
  const pos = [];
  for (let i = 0; i < argv.length; i++) {
    const s = argv[i];
    if (s === '--out') a.out = argv[++i];
    else if (s === '--aspect') a.aspect = argv[++i];
    else if (s === '--timeout') a.timeout = parseInt(argv[++i], 10) || 150;
    else if (s === '--headed') a.headless = false;
    else if (s === '--api') a.api = true;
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

async function downloadImage(context, imageUrl, out) {
  const direct = await context.request.get(imageUrl, {
    timeout: 60000,
    headers: { Referer: 'https://image.z.ai/' },
  });
  if (direct.ok()) {
    const buf = await direct.body();
    if (buf.length >= 1000) return buf;
  }
  // OSS 签名链接常因 AccessKey 被禁用而 403；走站点自己的 Next.js 图片代理。
  const proxy = 'https://image.z.ai/_next/image?url=' + encodeURIComponent(imageUrl) + '&w=1920&q=90';
  console.error('[zai] 直链不可用，改走站点图片代理...');
  const proxied = await context.request.get(proxy, { timeout: 60000 });
  if (!proxied.ok()) throw new Error('结果图下载失败（含代理）: HTTP ' + proxied.status());
  const buf = await proxied.body();
  if (buf.length < 1000) throw new Error('结果图为空');
  return buf;
}

async function generateByApi(context, args) {
  const res = await context.request.post(GENERATE_API, {
    data: {
      prompt: args.prompt,
      ratio: args.aspect,
      resolution: args.resolution,
      rm_label_watermark: true,
    },
    headers: {
      'Content-Type': 'application/json',
      'Accept-Language': 'zh',
      'X-Request-ID': Math.random().toString(36).slice(2),
    },
    timeout: args.timeout * 1000,
  });
  const text = await res.text();
  console.error('[zai] 生成接口响应:', res.status(), text.slice(0, 1200));
  if (!res.ok()) throw new Error('生成接口 HTTP ' + res.status());
  const data = JSON.parse(text);
  if (data.code !== 200 || !data.data || !data.data.image || !data.data.image.image_url) {
    throw new Error('生成接口返回异常: ' + (data.message || text.slice(0, 300)));
  }
  return data.data.image.image_url;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (!args.prompt) { console.error('用法: node scripts/zai_gen.js "画面描述" --out <路径> [--api]'); process.exit(2); }
  if (!args.out) { console.error('请用 --out 指定输出路径'); process.exit(2); }
  // 登录态自愈：有效直接用，失效自动弹 Chrome 请用户登录一次并保存登录态。
  // image.z.ai 是 Google 账号，无法静默刷新，掉线后需人工登录一次（验证码无法自动化）。
  const authOk = await authGuard.ensure('zai', STATE_PATH);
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
  const found = new Set();

  page.on('request', req => {
    const u = req.url();
    if (u.includes('/api/proxy/images/generate') && req.method() === 'POST') {
      console.error('[zai] 生成请求体:', req.postData());
    }
  });
  page.on('response', async res => {
    const url = res.url();
    if (!/\/api\//.test(url) || /\/images\/list/.test(url)) return;
    try {
      const ct = res.headers()['content-type'] || '';
      let txt = '';
      if (url.includes('/api/proxy/images/generate')) {
        txt = await res.text();
        console.error('[zai] 生成接口响应:', res.status(), txt.slice(0, 1200));
      }
      if (/image\//.test(ct) && res.ok()) { found.add(url); return; }
      if (/json/.test(ct)) {
        try { collectUrls(JSON.parse(txt || await res.text()), found); } catch (_) {}
      }
    } catch (_) {}
  });

  try {
    let imageUrl = '';
    if (args.api) {
      console.error('[zai] 直接调用生成接口（' + args.aspect + ' / ' + args.resolution + '）...');
      imageUrl = await generateByApi(context, args);
    } else {
      await page.goto(HOME, { waitUntil: 'domcontentloaded', timeout: 60000 });
      await page.waitForTimeout(2500);
      const body0 = await page.locator('body').innerText().catch(() => '');
      if (!/Start Generation|开始生成|生成图片/i.test(body0)) {
        throw new Error('登录态已失效或页面结构变化：请重新运行 node scripts/zai_login.js');
      }

      // 设置画幅：先点比例下拉（如 9:16），再选目标比例
      const ratioTrigger = page.locator('button').filter({ hasText: /^(1:1|3:4|4:3|16:9|9:16|21:9|9:21)$/ }).first();
      if (await ratioTrigger.count()) {
        const current = (await ratioTrigger.innerText().catch(() => '')).trim();
        if (current !== args.aspect) {
          await ratioTrigger.click().catch(() => {});
          await page.waitForTimeout(500);
          const opt = page.getByRole('option', { name: args.aspect, exact: true }).last();
          if (await opt.count()) await opt.click();
          else throw new Error('比例选项中未找到 ' + args.aspect + '（页面结构可能变化）');
          await page.waitForTimeout(400);
        }
      }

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
      while (Date.now() < deadline) {
        for (const u of found) { if (!before.includes(u)) { imageUrl = u; break; } }
        if (!imageUrl) {
          const now = await page.locator('img[src^="http"]').evaluateAll(els => els.map(e => e.src));
          const fresh = now.filter(u => !before.includes(u) && /\.(jpg|jpeg|png|webp)(\?|$)/i.test(u));
          if (fresh.length) imageUrl = fresh[fresh.length - 1];
        }
        if (imageUrl) break;
        const body = await page.locator('body').innerText().catch(() => '');
        // 注意：画廊里常有 "Failed to load"，不能用宽泛的 failed 判断生成失败
        if (/图片生成失败|生成失败|额度不足|quota exceeded|insufficient/i.test(body)) {
          throw new Error('页面提示生成失败或额度不足');
        }
        await page.waitForTimeout(2500);
      }
      if (!imageUrl) throw new Error('等待超时：未拿到结果图。可能额度用尽/排队过长/页面结构变化。');
    }

    console.error('[zai] 候选结果图 URL:', imageUrl);
    const buf = await downloadImage(context, imageUrl, out);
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
