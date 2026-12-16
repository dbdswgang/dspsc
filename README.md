# 玄学科普短视频自动生成工作流

自动完成：选题 → 标题 → 口播稿 → AI 配音 → **逐句分镜提示词 → 按分镜顺序生成配图** → 字幕混剪 → **16:9 横屏成片（美人篆字幕 + 分镜配图）** → 发布物料，
并生成「发布信息卡」。**只做生成 + 人工审核 + 官方定时发布引导，绝无程序化自动发布代码。**

分镜与画面严格按顺序一一对应：`分镜[i] ← 字幕帧[i] ← 画面帧[i] ← 视频片段[i]`，避免合成乱序。

**音画同步**：配音按字幕帧逐段合成，每帧的真实朗读时长同时驱动画面切换、`字幕.srt` 时间轴和视频片段时长；不再按「音频总时长 / 帧数」平均切分，彻底解决声音和字幕对不上。信息卡新增「音画同步 / 字幕帧数」字段供审核。

## 云端仓库

`https://github.com/dbdswgang/dspsc`（SSH 密钥 ~/.ssh/id_ed25519_dspsc 推送）

## 三种运行方式

| 场景 | 方式 |
| --- | --- |
| 本地手动 | 双击 `scripts/run_daily.bat`（自动检测 Python），或命令行 `python run_daily.py` |
| 本地自动 | 管理员运行 `powershell -ExecutionPolicy Bypass -File scripts/setup_windows_task.ps1`，注册任务 `XuanxueShortVideoDaily`（每天 08:00，自动探测 Python/ffmpeg 并生成包装脚本规避 Store 占位符） |
| 手机手动 / 云端自动 | GitHub Actions：Actions 页点 `Run workflow` 手动触发；定时 `0 0 * * *` UTC = 北京 08:00 |

`run_daily.bat` 自动检测顺序：`PYTHON_BIN` 环境变量 → `python3.11` → `python3` → `python`，会跳过 Microsoft Store 占位程序。若系统里 `python` 是 Store 占位符，可设 `PYTHON_BIN=C:\路径\python.exe` 直接指定。

云端产物在 Actions 运行的 Artifacts 里下载：`成片-<run号>`。换手机不影响，登录同一 GitHub 账号即可。

### 快速下载成片（推荐，解决 Azure 直连慢）

Artifact 存在微软 Azure，国内浏览器直接点下载只有 30~40KB/s（150MB 要下一个多小时）。用分段并发下载器可提速数倍到数十倍：

```bash
# 自动下载最近一次成功运行的成片（需 GH_TOKEN 环境变量）
python scripts/download_artifact.py --latest --out _tmp/成片.zip

# 或指定 run 号对应的 artifact id
python scripts/download_artifact.py --id 16964288675 --out _tmp/成片.zip

# 手机 Termux / 任意环境：调大并发（默认 16）
python scripts/download_artifact.py --latest --out 成片.zip -n 24
```

脚本用 HTTP Range 把文件切成多段并发下载，带宽叠加；带断点重试与大小校验。若只想在浏览器里下，也可以——但会比较慢。

> 云端上传已精简：只传成片 `video.mp4`、文案/信息卡/字幕、分镜配图，剔除帧 PNG、分段视频、混音 wav 和字体等中间产物，artifact 从约 200MB 降到约 50MB。

## 选题词三梯队挖掘

围绕「东北出马民俗 / 北方民间信仰」，按三梯队模型产出细分主题词（排除仙缘、打窍、婴灵、冤亲债主等宽泛大词）：

```
python mine_topics.py                # 生成 data/选题词三梯队.md
python mine_topics.py --adopt        # 同时把主题词写入选题库，供每日出片轮流选取
python mine_topics.py --material "补充检索素材文本"
```

- 三梯队：①高搜索核心词（打底）②高互动痛点词（涨粉）③爆款话题词（冲爆款），每梯队 ≥6 个细分主题词。
- 配了 `DEEPSEEK_API_KEY`（或旧名 `LLM_API_KEY`）时走 DeepSeek 按内置提示词生成；未配置时用内置种子库（基于公开检索整理），离线可用。
- **数据来源如实说明**：抖音/快手/视频号无公开热榜 API，未接付费数据源时结果并非平台官方实时数据；如有付费数据，用 `--material` 传入文本即可参与生成。

## 自动选题（三梯队穿插 + 跳过已发布）

每日出片不传选题时，自动从三梯队按「第一→第二→第三」穿插选取，流量属性轮换，
不连续几天同类；并自动跳过 `data/已发布记录.md` 里已发布过的主题：

```
python run_daily.py                                  # 自动选题出片
python mark_published.py "选题名"                    # 发布后标记，之后不再被抽到
python mark_published.py --card 成片/待审核/时间戳/发布信息卡.json
python mark_published.py --list                      # 查看已发布记录
SHORTVIDEO_TOPIC_SOURCE=library python run_daily.py  # 回退到旧选题库轮换
```

发布是人工在平台完成的，程序无法得知，所以发布后请标记一条（也可直接编辑 `data/已发布记录.md`）。

## 口播稿文案（六板块固定结构）

`src/script_prompt.py` 把《生成口播稿文案的提示词》固化为可调用能力：角色设定（正统出马文化传承研究者）、核心立场、六板块结构、文风语气、篇幅控制、价值导向红线，全部写进 `build_prompt()`，配了 `LLM_API_KEY` 时按此提示词写稿；未配则用内置六板块模板兜底，信息卡「口播稿来源」如实标为 `六板块内置模板（非大模型）`，不冒充。

六板块严格按顺序：①名词主题详解（核心，含正统定义/本源由来/主流分类/核心内涵/常见误解）→ ②[主题词]详解 → ③仙家/传统视角 → ④劫难的意义与正信正念 → ⑤行业乱象与骗局揭露 → ⑥结尾劝导。各板块过渡语自动生成。

**篇幅档位**：`SHORTVIDEO_SCRIPT_STYLE=short`（默认，14-20 句、约 60-90 秒竖屏片）或 `full`（按「不限制但讲清楚」展开，1200 字以上、成片 4 分钟以上）。原提示词「总时长不限制」与现有竖屏短片形态冲突，故分档处理。

**条件启用**：主题不含磨难/考验/劫/关等词时，板块二/三/四不硬讲劫难，改用「传统说法 / 常见情形 / 现实落点」精简写法（避免「报价构成」类选题硬套「磨难是考验」）。

**文风校验**：`lint_script()` 检查儿化音、文言词、超长句，结果写入信息卡；每句 15 字为佳属软性要求（超 20 字仅提示），硬性要求为无儿化音、无文言词、无超 25 字句。字幕帧由 `group_sentences()` 按标点切成短句（默认每帧 ≤18 字，可用 `SHORTVIDEO_SUBTITLE_MAX_CHARS` 调整）。

**四处适配说明**：①篇幅分档；②板块三/四条件启用；③「客观承认存在」统一为「承认其作为民俗文化与传统观念的真实存在，不作超自然客观事实断言」，与风控限定前缀一致；④产出是口播稿 + 图文卡片成片，不生成真人出镜画面。另：正统定义段在风控中保留术语不弱化，六板块结尾已含金句时风控不重复插入。

## 双钩子开场（口播稿之前自动拼接）

`src/hook.py` 生成三句开场，可直接编辑 `data/钩子库.md` 自定义：

1. **3 秒痛点钩子**：一句话戳中最普遍困扰，开门见山，不铺垫、不制造恐慌
2. **身份引入 + 价值承诺**：点明「我是三生静心」，告诉观众看完能收获什么
3. **踩坑扩容**：一句具体的亲身小坑，增强真实感

开篇合规：明确是聊民俗文化，不用绝对化断言。钩子区在风控中整体豁免（不加限定前缀、不被弱化），保住 3 秒留人；第二句的价值承诺不会被风控重复插入。可用 `SHORTVIDEO_HOOK` 环境变量强制指定痛点句（内容含账号名则视为完整钩子）。

## 强制合规风控（钩子之后自动执行）

`src/risk_control.py` 在「钩子之后、配音之前」自动改写文案，逐条改动写入成片目录下的 `风控报告.md` 和发布信息卡的「风控报告」字段，供人工审核：

- **限定前缀**：民俗概念句从第二句起加「在东北出马民俗传承中/民间传说里/老辈讲究/按民俗说法」（钩子豁免，保 3 秒留人）
- **敏感词弱化**：外仙闯堂→外来杂缘闯堂、附体→感应、招邪→气场杂乱（揭批场景保留原词）
- **骗子话术标注**：恐吓转述前强制加「骗子会拿民俗说法吓唬你」
- **危害落地 / 禁用词**：玄学恐怖后果落到现实层面；显灵/改命/根治/必遭报应/家破人亡合规替换
- **医疗兜底**：仅真提到失眠/情绪崩溃等具体问题时才提示就医（选题名含「心理」不会误触发）
- **边界与正向**：区分民俗文化与诈骗、结尾回归理性与相信科学
- **抖音流量规则**：3 秒钩子、30 秒价值承诺、中段留存钩子（全片 1 处）、2 处互动指令、账号身份强化（开篇画面角标 + 结尾口播）、金句锚点

账号名默认 `三生静心`，可用环境变量 `SHORTVIDEO_ACCOUNT` 覆盖；`SHORTVIDEO_RISK=off` 可临时关闭风控。所有改动仅辅助人工审核，不代替平台审核。

## 背景音乐（BGM）

`src/bgm.py` 在「配音之后、合成之前」把配音与背景音乐混成一条音轨，再合成进成片。信息卡「BGM」字段记录来源与音量，便于审核。

- **上传音乐（推荐）**：把你的音乐文件放进仓库根目录的 `bgm/` 文件夹，工作流**每次随机挑一首**，做首尾交叉淡化生成无缝循环体，**无限循环并严格裁剪到与口播等长**，开头淡入、结尾淡出。支持的格式：mp3/wav/m4a/aac/flac/ogg/wma 等。详见 `bgm/README.md`。**音乐版权由使用者自行负责**，音频文件默认不入库（`.gitignore` 已排除）。
- **自有音乐（指定单首）**：设 `BGM_FILE=C:\路径\music.mp3`，固定用这一首（优先级高于 `bgm/` 随机）。
- **默认兜底（免费背景音乐）**：`bgm/` 为空或云端未同步音乐时，程序生成一段柔和轻音乐——五声音阶旋律（含泛音与颤音）+ 三和弦铺底 + 根音低音，带整段淡入淡出；纯 Python 标准库生成，离线可用、云端 Actions 同样可用，**完全免费、无版权风险**。本地与云端同一算法。
- **音量与开关**：`BGM_VOLUME=0.12`（默认，配音清晰优先），范围 0–1；`SHORTVIDEO_BGM=off` 关闭；`BGM_XFADE=0` 关闭首尾跨淡（不推荐，循环接缝可能有跳变）。
- 混音严格裁到口播长度，成片时长不受影响；原始配音仍保留在成片目录的 `配音.wav`。信息卡「BGM」字段如实记录本次来源（随机文件名 / 指定文件 / 程序生成）。

## 画幅、字幕字体与背景图

- **画幅**：默认 16:9 横屏（1920×1080）。设 `SHORTVIDEO_ASPECT=9:16` 可切回竖屏（1080×1920）。标题/正文/字幕排版会随画幅自动调整。
- **字幕字体**：只使用**美人篆**（Aa字库付费商用字体，请自行确认授权）。把字体文件放进 `data/字体/`（文件名含「美人篆」或 `meiren`）即自动加载；或设 `SHORTVIDEO_FONT_SEAL` 指定路径。**找不到字体时明确报错，不用任何替代字体**。详见 `data/字体/字体授权说明.md`。
  - **云端定时出片**：字体文件已随仓库分发（你已确认授权无异议），Actions checkout 后直接用。如需换字体/更新版本，可在 Secrets 里配 `FONT_SEAL_URL`（`.ttf` 直链）覆盖。
- **字幕样式**：亮金黄文字（`#ffde00`）+ 深棕细描边，**不加深色背景块/底部黑条**，画面左上角不烧录标题（标题保留在发布信息卡）。字幕按标点切成短句帧，每帧默认不超过 18 字（可用 `SHORTVIDEO_SUBTITLE_MAX_CHARS` 覆盖），画面/配音/分镜/配图按帧序一一对应。
- **画面特效**（默认开启，均不影响音画同步与帧序）：
  - **随机转场**：相邻分镜之间从 19 种转场（淡入淡出/溶解/滑动/开合等）中随机选择，转场 0.4s，用时长补偿保证成片总时长与配音严格一致。
  - **文字 logo**：左上角「三生堂」、右下角「@三生静心」按 47s 周期在不同时间窗淡入淡出（不定时出现）。
  - **右侧竖排**：右侧居中竖排八字「正信正念切勿迷信」。
  - 关闭某项：设环境变量 `SHORTVIDEO_TRANSITION=off` / `SHORTVIDEO_LOGOS=off` / `SHORTVIDEO_VERTICAL=off`。
- **背景图**：`data/素材/背景/` 下按主题分文件夹（节气历法/出马民俗/命理八字/风水家居/梦境解梦/易卦术数/修身心性）。工作流统计文案关键词，自动匹配对应主题的背景图；你只需把免费网站下载的图放进对应文件夹即可，无需改代码。无素材时回退渐变底色。详见 `data/素材/背景/README.md`。

## AI 文生图生成背景（可选，Cloudflare 免费额度）

不想自己找图时，可以用免费的 AI 文生图自动生成背景。**没有"装到 GitHub 就能用的免费插件"**——本质是 Actions 里跑脚本调用免费 API。本项目已内置这套方案：

- 模型：Cloudflare Workers AI 的 `@cf/black-forest-labs/flux-1-schnell`（FLUX.1 schnell，Apache-2.0 可商用无水印）。
- 免费额度：每天 10,000 Neurons（UTC 00:00 重置），约可生成 50–170 张 1024 级图，**无需信用卡**。
- 官方链接（已核实）：模型页 `https://developers.cloudflare.com/workers-ai/models/flux-1-schnell/`；定价页 `https://developers.cloudflare.com/workers-ai/platform/pricing/`。
- 注意：官方 input 只接受 `prompt` 与 `steps`(≤8)，网传 `width/height/guidance` 会报 400；脚本出图后自行裁剪为 16:9。

**本地用**：
```
# 设好环境变量后：
python scripts/gen_background.py "金色莲花祥云，暖色调" --theme 修身心性
python scripts/gen_background.py "..." --out data/素材/背景/自定义.jpg
```
凭据只从环境变量读：`CLOUDFLARE_ACCOUNT_ID`、`CLOUDFLARE_API_TOKEN`（Token 需 Workers AI - Read/Edit 权限）。在 Cloudflare 控制台创建，不要写进代码。

**GitHub 上直接用**：
1. Cloudflare 注册免费账号，拿到 Account ID 和 API Token；
2. 仓库 Settings → Secrets and variables → Actions，新增 Secret：`CLOUDFLARE_ACCOUNT_ID`、`CLOUDFLARE_API_TOKEN`；
3. Actions 页选「文生图生成背景素材」→ Run workflow，填画面描述和主题即可；每天还自动跑一次生成通用背景。

- **中文画面描述可正常使用**：脚本从 GitHub 的 UTF-8 event 数据读取输入，不经过 shell（否则中文会变成 `?` 导致出图错误）。
- Token 填 Secret 时注意以 `cfut_` 开头、完整复制，别把页面标签 `token` 一起粘进去（否则会以 `tokencfu` 开头导致 401）；workflow 已加格式校验，填错会明确报错。
- 云端生成的文件名用纯 ASCII（`bg_<运行序号>.jpg`），避开中文文件名在 Windows/Artifact 上的路径问题；生成后可自行改成语义化中文名。

生成的图自动裁剪成 16:9，存进 `data/素材/背景/`，下次出片就会被自动匹配使用。密钥只在 Secrets 里，不进代码、不进对话。

> 提示：免费模型画质有涂抹感，若追求精细可用你免费网站的高质量素材；AI 生成图在国内发布需按《人工智能生成合成内容标识办法》做相应标识。

## 逐句分镜配图（默认开启）

成片流程在配音后、画面前插入一步分镜：把每个字幕帧转成水墨风分镜（编号/情绪/景别/象征物/完整提示词），
再按编号顺序生成配图。分镜表在成片目录的 `分镜提示词.md` / `.json`，可人工审核。

- **严格保序**：分镜直接由字幕帧生成，配图按 `shot_001…` 编号，画面帧 i 用配图 i，视频片段也按帧序拼接，不会乱。
- **风格统一**：固定「中国水墨画 + 宣纸质感 + 大面积留白」，主体偏左、右侧留白给字幕；负面词排除神像/恐怖/血腥/文字，符合风控。
- **开关**：默认开。设 `SHORTVIDEO_STORYBOARD=off` 关闭（回到关键词背景）；`SHORTVIDEO_STORYBOARD_STEPS` 调步数（默认 4）。
- **凭据**：按下述优先级链取对应凭据；全部后端都不可用时，该镜回退关键词背景，成片不中断，并在信息卡如实标注配图数。

#### 出图优先级（默认）

默认按下面顺序为每张分镜图尝试，**第一个成功的后端胜出**：

| 顺序 | 后端 | 画质 | 环境 | 凭据 |
|---|---|---|---|---|
| 1 | HelloGen（Z-Image Turbo） | 最好（宣纸水墨） | 本地+云端 | 登录态（本机文件或云端 Secret，可静默续期） |
| 2 | image.z.ai（GLM-Image 网页版） | 好 | 本地+云端 | 登录态（本机文件或云端 Secret） |
| 3 | 智谱 CogView-3-Flash | 一般（实测画面易跑偏） | 本地+云端 | `BIGMODEL_API_KEY`（免费，自动裁水印） |
| 4 | Cloudflare | 一般（偶有瑕疵） | 本地+云端 | `CLOUDFLARE_*`（免费，最后兜底） |

- 某后端**登录态/密钥失效**会立即熔断，本次运行内后续镜不再重试它；其他错误连续失败 2 次也熔断，避免 26 张图反复等超时。
- **本地与云端已同步**：两处都按同一优先级链出图。云端通过仓库 Secrets `HELLOGEN_STATE_B64`、`ZAI_STATE_B64` 注入登录态（值为登录态 JSON 的 base64），workflow 自动还原成文件；没配对应 Secret 就自动跳过该后端，走下一个。云端登录态失效不会弹窗（无显示器），直接熔断降级，不卡住。
- 想改顺序：设 `SHORTVIDEO_IMAGE_CHAIN=hellogen,zai,cogview,cloudflare`（逗号分隔，只写需要的）。
- 想只用某一个：设 `SHORTVIDEO_IMAGE_BACKEND=hellogen`（或 `zai`/`cogview`/`cloudflare`/`zai-api`），此时不降级。
- 信息卡「背景来源」会如实写明各后端实际出图张数与熔断情况。

### 可选：换用 HelloGen 水墨风后端（画质更好，本地+云端）

Cloudflare 免费模型画质偏写实、偶有瑕疵。想要更地道的中国水墨风，可切到 HelloGen 的免费 **Z-Image Turbo**（实测：宣纸水墨、主体偏左、右侧留白、无文字，原生 1280×720 16:9，正好匹配分镜模板）。它没有公开 API，本项目用网页自动化复用你的登录态调用（抓包还原其接口，非官方接口）。

一次性准备（本地）：
1. `npm install playwright-core`（复用本机 Chrome，无需下载浏览器）
2. `node scripts/hellogen_login.js` → 弹出 Chrome，**你手动登录一次** HelloGen，脚本保存登录态到 `scripts/.hellogen-state.json`（已 gitignore，绝不入库）
3. 运行成片时设环境变量 `SHORTVIDEO_IMAGE_BACKEND=hellogen`

例如：`SHORTVIDEO_IMAGE_BACKEND=hellogen python3 run_daily.py "出马民俗"`。
单张测试：`node scripts/hellogen_gen.js "水墨画，金色莲花，右侧留白，无文字" --out _tmp/x.jpg`。

限制（务必了解）：
- **本地+云端都可用**：本地用 `scripts/.hellogen-state.json`；云端用仓库 Secret `HELLOGEN_STATE_B64`（登录态 JSON 的 base64），workflow 自动还原。两处都按同一优先级链出图。
- **登录态自动续期**：HelloGen 登录态带长期 `hg_refresh`，出图前 `scripts/auth_guard.js` 会无头打开页面让前端静默换发新 token 并回写登录态，**无需手动重登**；只有 refresh 也过期（或首次使用）才自动弹 Chrome 请你登录一次。手动检查：`node scripts/auth_guard.js hellogen`。
- **云端续期不会回写 Secret**：云端每次都是全新 runner，无头续期只在本次运行内有效，不会把新 token 写回 Secret。因此云端 Secret 里的 HelloGen 登录态用久了 refresh 过期后会失效并降级——**定期用本地最新登录态更新一次 Secret 即可**（见下方「云端登录态维护」）。
- **灰色方案**：模拟真人操作网页、依赖对方前端结构，HelloGen 改版/加验证码就可能失效；服务条款禁止"用自动化规避限制"，批量出图有被限流/封号风险，请自行权衡。
- 免费账号每天有少量额度且会排队；出图失败的单镜仍会回退背景，成片不中断。

### 可选：image.z.ai（GLM-Image）网页后端 / 官方 API

`https://image.z.ai/` 是智谱 GLM-Image 的免费网页版（页面显示每日免费额度，如 4000）。
本项目支持两种接法：

**A. 网页版（免费额度，本地+云端）**

1. 确保已 `npm install playwright-core`；
2. 运行 `node scripts/zai_login.js`，在弹出的 Chrome 里**手动登录一次** image.z.ai；
   登录态存到 `scripts/.zai-state.json`（已 gitignore，绝不入库）。若窗口没弹出来，看任务栏/Alt+Tab，脚本已加 `--new-window` 和置前；
3. 出片时设 `SHORTVIDEO_IMAGE_BACKEND=zai`（`zai-web` 也接受）：
   ```
   SHORTVIDEO_IMAGE_BACKEND=zai python3 run_daily.py "出马民俗"
   ```
4. 单张测试：`node scripts/zai_gen.js "水墨画，金色莲花，右侧留白，无文字" --out _tmp/zai_test.jpg --api`。

已抓包确认站内接口：`POST /api/proxy/images/generate`，body `{"prompt":...,"ratio":"16:9","resolution":"1K","rm_label_watermark":true}`，返回 1728×960 图。脚本默认走这个接口（`--api`）；不带 `--api` 则回退为模拟点击。站点返回的 OSS 签名链接常返回 403，脚本会自动改走网站自己的 `_next/image` 图片代理下载（实测可用）。

限制：和 HelloGen 一样依赖登录态 + Chrome；网页改版/加验证码可能失效；免费额度与排队由网站决定，出图失败的单镜回退背景并在信息卡如实标注。

**登录态自动处理**：出图前 `scripts/auth_guard.js` 会检查登录态——有效则直接用；失效时按「邮箱密码无头自动登录 → 本地弹窗人工登录」顺序自愈。邮箱密码从环境变量读取（云端对应 Secret，见下）；未配置凭证则跳过自动登录。**云端**无显示器不会弹窗，自动登录失败才熔断降级到下一后端。手动检查：`node scripts/auth_guard.js zai`。云端也可用仓库 Secret `ZAI_STATE_B64`（登录态 JSON 的 base64）注入已有登录态。

### 云端登录态维护（重要）

两个网页后端的登录态都有时效，云端 Secret 里的登录态失效后不会像本地那样自动弹窗重登（云端无显示器）。有两种维护方式，可并用：

**方式一：邮箱密码自动重登（云端免人工维护）**

1. 先用邮箱在两站注册并激活账号（人工，可能要去邮箱点验证链接；注册环节无法自动化）。
2. 在仓库 Secrets 配置四组凭证：`HELLOGEN_EMAIL` / `HELLOGEN_PASSWORD`、`ZAI_EMAIL` / `ZAI_PASSWORD`（只存 Secret，不入库、不在对话回显）。
3. 云端掉线后，`auth_guard.js` 会无头打开登录页、自动填邮箱密码重登，成功后把新登录态写回本次运行。
   - 前提：登录不弹短信/图形验证码、不触发陌生设备二次验证；若站点触发风控/设备验证，自动登录会失败并在日志打诊断，上层降级到下一后端。
   - 这是模拟真人自动操作，批量调用有被限流/封号风险，请自行权衡条款。

**方式二：同步本地登录态到云端 Secret**

1. 本地保持登录态最新：HelloGen 每次出图会自动静默续期；z.ai 失效则手动跑 `node scripts/zai_login.js` 重登一次。
2. 把本地最新登录态同步到云端 Secret（只同步值，内容不回显）：
   ```
   set GH_TOKEN=<你的PAT>
   python _tmp/upload_state_secrets.py
   ```
   脚本会读取本地 `scripts/.hellogen-state.json` 和 `scripts/.zai-state.json`，base64 + 加密后写入仓库 Secrets。
3. 建议每隔一两周同步一次；某后端在云端失效时，信息卡「背景来源」会写明该后端被熔断，成片不中断。
4. **失效判断**：日志出现 `Invalid access token` / `HTTP 401`（z.ai）说明登录态已过期，必须本地重登该站再同步 Secret；出现 `Page crashed` / 出图超时（HelloGen）多为站点或网络波动，重跑一次即可。当前实测（2026-12-15）：z.ai 登录态的 API token 已过期需重登；HelloGen 偶发页面崩溃。两者失效时会自动降级到智谱/Cloudflare，云端出片不中断，只是画质暂时回退。

**B. 官方 API（按量付费，云端也能用）**

GLM-Image 官方定价 **$0.015/张**，endpoint `https://api.z.ai/api/paas/v4/images/generations`，模型 `glm-image`，16:9 推荐尺寸 `1728x960`。

1. 在 Z.AI 开放平台创建 API Key，只放进环境变量 `ZAI_API_KEY`，不要写进代码或对话；
2. 本地：`SHORTVIDEO_IMAGE_BACKEND=zai-api ZAI_API_KEY=你的密钥 python3 run_daily.py "选题"`；
3. 云端：仓库 Secrets 里加 `ZAI_API_KEY`，仓库 Variables 里加 `SHORTVIDEO_IMAGE_BACKEND=zai-api`（不设则默认 Cloudflare），`daily.yml` 已把两者传入流程。

两种后端与 Cloudflare/HelloGen 一样，只影响分镜配图来源，不改变字幕/画幅/合规流程。

### 可选：智谱 BigModel 免费 CogView-3-Flash（云端可用，自动裁水印）

**智谱哪个文生图模型免费？—— `cogview-3-flash`**（官方模型页与定价页均标「免费」）。
GLM-Image 虽然也在智谱旗下，但 API 是 $0.015/张，只有 image.z.ai 网页版免费。
CogView-3-Flash 是官方常驻免费模型，按次计费为 0，无需信用卡。

- 官方模型页：`https://docs.bigmodel.cn/cn/guide/models/free/cogview-3-flash`
- API 文档：`https://docs.bigmodel.cn/api-reference/模型-api/图像生成`
- endpoint：`POST https://open.bigmodel.cn/api/paas/v4/images/generations`，body `{"model":"cogview-3-flash","prompt":...,"size":"1024x1024"}`；返回 `data[0].url`（30 天有效）。

**水印处理**：CogView-3-Flash 默认在右下角叠加「AI生成」显式水印。官方 `watermark_enabled=false` 只在控制台签过免责声明后生效，未签会被静默忽略。因此脚本**默认直接裁掉图片底部 10%**，再按 16:9 偏左取景（保留「主体偏左、右侧留白」构图，顺带裁掉右侧水印残留）。已签声明的用户可设 `COGVIEW_NO_WATERMARK=1` 传官方去水印参数，并把 `COGVIEW_CROP_BOTTOM` 调小。

用法：

1. 在 `open.bigmodel.cn` 注册并创建 API Key，只放进环境变量 `BIGMODEL_API_KEY`（兼容 `ZHIPU_API_KEY`），不要写进代码或对话；
2. 本地：`SHORTVIDEO_IMAGE_BACKEND=cogview python3 run_daily.py "出马民俗"`；
3. 云端：仓库 Secrets 加 `BIGMODEL_API_KEY`，Variables 加 `SHORTVIDEO_IMAGE_BACKEND=cogview`（`daily.yml` 已把密钥传入流程）；
4. 单张测试：`python scripts/cogview_gen.py "水墨画，金色莲花，右侧留白，无文字" --out _tmp/cog.jpg`（需先设密钥）。

别名 `cogview-flash` / `zhipu` / `bigmodel` 都可用。缺密钥或某镜失败仍回退关键词背景并在信息卡如实标注，不中断成片。

## 依赖

- Python 3.11、ffmpeg/ffprobe、**美人篆字体文件**（`data/字体/`，用户自备）
- （仅 HelloGen / image.z.ai 网页后端需要）Node.js + `npm install playwright-core` + 本机 Chrome
- 环境变量（可选，均非必需）：
  - `DEEPSEEK_API_KEY`：文案大模型默认 DeepSeek，密钥只放环境变量/Secrets；不配则用内置模板。`LLM_API_KEY`（旧名，兼容）、`LLM_API_ENDPOINT`（默认 `https://api.deepseek.com/chat/completions`）、`LLM_MODEL`（默认 `deepseek-flash`）可覆盖；DeepSeek 调用自动关闭思考链
  - `TTS_ENGINE=edge` + `TTS_VOICE`：使用 edge-tts 在线配音；默认离线 pyttsx3。在线配音默认男声「云健」(`zh-CN-YunjianNeural`)，配低沉参数 `TTS_RATE_EDGE=-8%`、`TTS_PITCH_EDGE=-8Hz`（近似「霸气青叔」的成熟有力感）；可用 `TTS_VOICE` 覆盖（如 `zh-CN-YunyangNeural` 云扬、`zh-CN-YunxiNeural` 云希）
  - `SHORTVIDEO_FONT_SEAL`：美人篆字体文件路径（否则自动扫描 data/字体/）
  - `SHORTVIDEO_ASPECT`：`16:9`（默认）或 `9:16`
  - `SHORTVIDEO_IMAGE_BACKEND`：`auto`（默认，优先级链 HelloGen→image.z.ai→智谱→Cloudflare）/ `hellogen` / `zai`（网页免费）/ `zai-api`（官方付费）/ `cogview`（智谱免费，自动裁水印）/ `cloudflare`（单独指定则不降级）
  - `SHORTVIDEO_IMAGE_CHAIN`：自定义优先级顺序，逗号分隔，如 `hellogen,zai,cogview,cloudflare`（仅 `auto` 模式生效）
  - `ZAI_API_KEY`：官方 GLM-Image API 密钥（仅 `zai-api` 后端需要，付费；只放环境变量/Secrets）
  - `BIGMODEL_API_KEY`：智谱开放平台 API Key（仅 `cogview` 后端需要，模型免费；只放环境变量/Secrets）
  - `COGVIEW_CROP_BOTTOM`：底部水印裁切比例，默认 `0.10`；`COGVIEW_SIZE` 请求尺寸，默认 `1024x1024`
  - `FFMPEG_BIN` / `FFPROBE_BIN`：自定义 ffmpeg 可执行文件路径
  - `PYTHON_BIN`：手动指定 python.exe 完整路径（bat 脚本用，跳过 Store 占位程序）

## 合规说明

发布前**必须人工审核**。工作流不接触抖音/快手等平台的发布接口，
`发布信息卡.json` 只给出标题、标签、时长、发布时间建议，由人在平台官方「定时发布」入口手动设置。

## 目录

- `成片/待审核/<时间戳>/`：`video.mp4`、`发布信息卡.json`、`字幕.srt`、`口播稿.txt`、`配音.wav`
  - `选题.md`：本次自动选题结果 + 来源梯队（本地与云端一致生成，随 artifact 上传）
  - `文案.md`：本次标题、开头钩子、完整口播稿与来源（同上）
  - `分镜提示词.md` / `风控报告.md`：分镜顺序与风控改写记录
- `data/选题库.md`、`data/口播稿库.md`、`data/选题词三梯队.md`：可自行维护的内容源，随仓库同步到云端（本地与云端同一份）

## 多端接入（WorkBuddy / 豆包）

豆包与 WorkBuddy 的电脑/手机端都是 AI 对话客户端，通过统一的 GitHub Actions 触发器出片：
- 统一触发器：`scripts/trigger.py`（本地包装 `trigger.bat` / `trigger.sh`）
- 凭证：GitHub PAT 只放环境变量 `GH_TOKEN`，不写进代码/提交
- 各端详细步骤见 `多端接入指南.md`；豆包电脑端接入包见 `integrations/doubao/`

触发一次：先设 `GH_TOKEN`，再 `python scripts/trigger.py "选题"`（选题可省略）。

## Python API

```python
from kit import ShortVideoKit
k = ShortVideoKit()
k.check_compliance("二十四节气科普")  # (True, [])
k.latest_card()                       # 最近一次发布信息卡 dict
k.run()                               # 完整生成一次
```
