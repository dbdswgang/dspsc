# 玄学科普短视频自动生成工作流

自动完成：选题 → 标题 → 口播稿 → AI 配音 → 素材混剪 → 字幕 → 竖屏成片 → 发布物料，
并生成「发布信息卡」。**只做生成 + 人工审核 + 官方定时发布引导，绝无程序化自动发布代码。**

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

## 选题词三梯队挖掘

围绕「东北出马民俗 / 北方民间信仰」，按三梯队模型产出细分主题词（排除仙缘、打窍、婴灵、冤亲债主等宽泛大词）：

```
python mine_topics.py                # 生成 data/选题词三梯队.md
python mine_topics.py --adopt        # 同时把主题词写入选题库，供每日出片轮流选取
python mine_topics.py --material "补充检索素材文本"
```

- 三梯队：①高搜索核心词（打底）②高互动痛点词（涨粉）③爆款话题词（冲爆款），每梯队 ≥6 个细分主题词。
- 配了 `LLM_API_KEY` 时走大模型按内置提示词生成；未配置时用内置种子库（基于公开检索整理），离线可用。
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

## 依赖

- Python 3.11、ffmpeg/ffprobe、中文字体（默认 Noto Sans CJK）
- 环境变量（可选，均非必需）：
  - `LLM_API_KEY` / `LLM_API_ENDPOINT` / `LLM_MODEL`：大模型写稿，不配用内置模板
  - `TTS_ENGINE=edge` + `TTS_VOICE`：使用 edge-tts 在线配音；默认离线 pyttsx3
  - `SHORTVIDEO_FONT` / `SHORTVIDEO_FONT_BOLD`：自定义中文字体路径
  - `FFMPEG_BIN` / `FFPROBE_BIN`：自定义 ffmpeg 可执行文件路径
  - `PYTHON_BIN`：手动指定 python.exe 完整路径（bat 脚本用，跳过 Store 占位程序）

## 合规说明

发布前**必须人工审核**。工作流不接触抖音/快手等平台的发布接口，
`发布信息卡.json` 只给出标题、标签、时长、发布时间建议，由人在平台官方「定时发布」入口手动设置。

## 目录

- `成片/待审核/<时间戳>/`：`video.mp4`、`发布信息卡.json`、`字幕.srt`、`口播稿.txt`、`配音.wav`
- `data/选题库.md`、`data/口播稿库.md`：可自行维护内容源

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
