# 墨匠 InkSmith —— 本地优先的一键小说写作工具

[![CI](https://github.com/fengxingxuerong/write/actions/workflows/ci.yml/badge.svg)](https://github.com/fengxingxuerong/write/actions/workflows/ci.yml) ![Coverage](https://img.shields.io/badge/coverage-80%25%20gate-brightgreen) ![Tests](https://img.shields.io/badge/tests-CI-blue) ![Dart](https://img.shields.io/badge/dart-3.12%2B-blue) ![Flutter](https://img.shields.io/badge/flutter-3.44%2B-blue)

> 单代码库 Flutter / Dart。默认离线、零外部 API；用户主动启用云端 LLM、崩溃日志上报或网页端 AI 请求时才会联网。
> 支持接入本地大模型（llama.cpp / Ollama）实现 AI 辅助写作；不启用联网功能时仍可使用本地模板引擎。

> **AI 辅助创作 · 作者主权 · 人工把关。** 墨匠是写作辅助编辑器，不是全自动代笔：工具链路为 **生成初稿 → 机器门禁 → 人工试读复核 → 签约评估**，成稿发表前须由作者完成人工复核与修改。

[English](README_EN.md)

## 特性

### 写作体验
- **三栏工作区**：章节列表 / 编辑器 / 角色·世界观·设置面板
- **文风参考（学分布，不抄句子）**：设置面板导入一篇你喜欢的网文（.txt/.md 或直接粘贴），提取**九项文风指纹**（句长均值与变异、对白占比、段落均长、单句成段、「的」字密度、叠词、句首连接词、比喻密度）随项目保存；生成时把指纹注入写手提示词，让本书的**句长与段落呼吸**向参考文靠拢。弹窗内可预览「将注入模型的提示块」与**本书现有正文与参考文的距离**。只存分布数值、**不留原文**，并附禁抄与「与准则冲突以准则为准」两条（避免学成分布就学成低对白）。样本不足 500 字时不予采用
- **外显爽点闭环（不靠「掌心发烫」冒充爽点）**：每章至少一处读者可感知的**外显兑现**（打脸 / 收获 / 揭露 / 当众反应）。① 场景规划把「转」场景定为爽点场景并强制要求写出旁观者反应；② 跨章连续多章无外显兑现时判定为**爽点断供**，在全书体检与签约评估中告警；③ 章末自动补修一轮（只补外部可见的兑现，主线与设定不动，绝不劣化原文）
- **编辑器**：防抖 3 秒自动保存 + 失焦/退出立即保存；字数实时统计 + **字数目标进度条**；字号（10~28）/ 行距（1.4~2.0）调节
- **写作统计**：当前章节字数 / 段落数 / 句子数 / 今日写作量 / 平均句长
- **章节分割**：按空行块把长章节一键拆分为多章（自动重排顺序）
- **章节删除可恢复**：删除单章会先移入章节回收站，保留 30 天（每本最多 50 章），可从章节栏右上角恢复，并尽量放回原位置
- **查找替换（Ctrl+F）**：实时匹配计数、↑/↓ 循环跳转、替换当前 / 全部替换；替换后自动触发敏感词复查
- **全书检索**：支持搜索章节正文、章节标题、章节大纲、角色档案和世界观设定，并显示命中来源与上下文片段
- **番茄钟**：25 分钟专注计时，编辑时随时开关
- **敏感词检查**：内置 100+ 词分 5 类词库（暴力血腥/色情低俗/脏话辱骂/违法违规/广告引流），命中列表带上下文展示、分类统计、**历史累计命中 TOP 排行**，支持自定义词增删；保存/替换时自动复查
- **AI 辅助**：编辑器内「✨ 续写」（选字数流式中途接龙）/「📝 修改」（选中文本改）/「🔍 校对」（错别字/病句/重复，勾选应用），三个动作均把角色对话风格注入 prompt
- **存稿箱**：不满意的正文可一键存入草稿箱，工作区弹窗管理（转正/删除）
- **专注模式（F11）**：一键隐藏侧栏沉浸写作
- **快捷键**：`Ctrl+S` 保存 / `Ctrl+B` 一键生成 / `Ctrl+E` 导出 / `Ctrl+N` 新增章节 / `Ctrl+F` 编辑器内查找替换 / `Ctrl+Shift+F` 全书搜索 / `F11` 专注模式

### 小说管理
- **JSON 文件存储**：每个小说项目单个 `.json` 文件（meta + chapters + characters + worldSettings），跨端拷贝即迁移
- **导入原稿**：书架「导入」支持 **TXT / Markdown**，自动识别「第 X 章 / 序章 / 楔子 / 番外」与 Markdown 标题，先预览拆章结果与字数，再建成新作品；只读源文件、不覆盖现有项目。支持 UTF-8（含 BOM）与 UTF-16 LE/BE（含 BOM；无 BOM 的 ASCII 也会嗅探）；Windows 桌面还能直接用系统解码器导入 GBK / GB18030 中文 TXT，其他平台或无法识别的编码会提示另存为 UTF-8，不会静默解成乱码
- **项目列表**：标题搜索、筛选（全部/进行中/已归档）、卡片显示题材·章数·字数·更新时间；支持**归档/取消归档**（不删数据）；删除作品会移入**回收站**保留 30 天，可恢复或永久删除
- **备份恢复**：书架可直接导入 JSON 备份；导入会复制为新作品并重写内部 ID，不会覆盖现有项目。
- **角色 / 世界观 / 大纲**：结构化编辑，随章节推进持续维护；**卷纲总览**弹窗汇总全书各章大纲要点，可一键复制为多章连写的卷纲输入
- **作品信息**：书名、题材、基调与单章目标字数都可随时修改；单章目标用于章节进度与写作统计（0 = 不设目标），不再把生成上限当成写作目标
- **阅读模式**：内置阅读器（白/米黄/夜间三主题，字号/行距/衬线可调并持久化）

### 生成引擎（可插拔）
- `GenerationEngine` 抽象接口，两种实现：
  - **模板引擎（TemplateEngine）**：完全离线、零依赖，内置中文网文语料（5 大题材 × 30+ 姓名 / 20+ 地名 / 40+ 句式 / 10+ 情节骨架），Isolate 中运行、可取消、回报进度、种子可控随机
  - **LLM 引擎（LlmEngine）**：接入本地大模型（llama-server / Ollama，OpenAI 兼容协议），支持流式输出、进度回报、8 秒连接超时
- **AI 生成配置**：题材（玄幻/都市/科幻/言情/悬疑）、基调、目标字数、随机度、主角名、大纲驱动、**AI 扩写大纲开关**
- **写作风格控制**：段落结构（标准/精炼短句/绵长细腻/对话密集）× 文风（网文/古龙/金庸/日轻），正交叠加进 prompt，且偏好随项目持久化
- **多章连写**：一次生成 1~10 章，每章承接上一章结尾（continuation），卷纲按行分配到各章；每章标题由 AI 提炼（超时自动回退）
- **AI 章节标题**：正文生成后并行提炼 8~15 字标题，失败不阻塞
- **AI 记忆**：自动提取新角色与设定并累积，生成时随上下文注入（最多等待 8 秒，超时后台继续）
- **单章上限 20000 字**：生成性能安全线（可配置常量）

### 本地 AI 接入（推荐 Qwen3-2B）
1. 启动本地推理服务（如 llama-server，端口 19110）
2. 墨匠 → AI 生成设置 →「检测本地模型」自动填入 `Qwen3-2B` + `http://127.0.0.1:19110`
3. 保存后即可 AI 生成

> ⚠️ 注意：本地模型走「云端 API」提供商分支 + Base URL 指向本机；llama-server 仅支持 OpenAI 格式 `/v1/chat/completions`；推理模型（如 Qwen3 系列）需关闭思维链（`enable_thinking: false`），否则思维链会吃光 token 导致正文空白。
>
> 🚀 GPU 加速：llama-server 自带 Vulkan 后端，NVIDIA 显卡可加 `--n-gpu-layers 999 --device Vulkan0` 启动，2B 模型生成速度可从 ~10 字/s 提升到 **~140 字/s**（2000 字章节约 15 秒）。

### 导出
- **纯文本（.txt）** / **Markdown（.md）** / **EPUB 电子书（.epub，纯 Dart 手写 zip）** / **Word（.docx，纯 Dart 手写 OOXML）** / **JSON 备份（.json）** 五种格式
- 支持**附带角色与世界观设定附录**（txt/md/docx）、**一键导出全部格式**（跳过取消项汇总提示）；导出偏好（上次格式/是否附设定）自动记忆
- 由 `file_picker` 让用户自选保存路径

## 目录结构

`SKILL.md` 把本项目的核心能力封装为 coding-agent 可调用的 skill（Claude Code / OpenClaw 等生态可直接发现），含常用命令、产物读法与常见故障对照——**给 agent 看的说明书，也是人看的速查表**。

> 📚 文档入口在 [`docs/README.md`](docs/README.md)：按「你要解决什么问题」组织，并标注了哪些是历史归档（勿照其改代码）。

```
lib/
├── main.dart / app.dart            # 入口与根组件
├── core/                           # 路由 / 主题 / DI / 常量 / 异常
│   └── di/providers.dart           # Riverpod 依赖注入（引擎切换、设置、敏感词等）
├── models/                         # Novel / Chapter / Character / WorldSetting / GenerationConfig / LlmConfig
├── storage/                        # AppDatabase(JSON) + Novel/Chapter/Setting 仓库
├── engine/                         # 生成引擎抽象 + TemplateEngine + LlmEngine + 语料 + 可控随机 + 约束
├── services/                       # 敏感词检查 / 搜索服务
├── features/                       # project_list / workspace / editor / generate / export / reader
│   ├── project_list/               # 项目列表（搜索/筛选/归档）
│   ├── generate/                   # 生成对话框 + GenerateViewModel（多章循环 / AI 标题 / AI 记忆）
│   ├── editor/                     # 编辑器（查找替换/番茄钟/敏感词/写作统计/章节分割）
│   ├── export/                     # 导出页 + 五种格式导出 + 封面生成
│   └── workspace/                  # 三栏工作区 + 设置面板 + LLM 设置 + 卷纲总览 / 统计
└── widgets/                        # 通用组件
```

> 辅助目录：`scripts/`（Python 辅助脚本：`generate_novel.py` 长篇小说 LLM 批量生成、`novel_pipeline.py` 多角色协作流水线（已拆为 `pipeline_llm` / `pipeline_prompts` / `pipeline_quality` / `pipeline_state` 兄弟模块，见 `scripts/README.md`）、`demo_novel_gen.py` 模板引擎演示、`rules_codegen.py` 规则代码生成、`human_eval_sample.py` 人评取样器、`human_eval_correlation.py` 人评相关性实验）、`tool/`（Dart 工具：`write_demo_novel.dart` 离线三章成书 + 番茄过审双质检端到端演示，支持 `DEMO_RANDOM_LEVEL` 抽样——⚠️ 因生成链路传递依赖 package:flutter，**不能用 `dart run` 跑**，改由 `flutter test test/smoke/write_demo_novel_test.dart` 驱动、`write_long_novel.dart` 离线五章约 1 万字连写（验跨章承接与质量不随篇幅衰减，由 `flutter test test/smoke/write_long_novel_test.dart` 驱动，随 CI 覆盖率任务一并执行）；`verify_*_parity_test.dart` 依赖本地基线的**手动**双端对账）、`data/`（本地语料数据，已 gitignore）、`verify-logs/`（本地验证日志，已被 .gitignore 忽略）、`.env.example`（密钥模板，入库；真值放 `.env.local`，不入库）。

### 质检判据与阈值（单一数据源）

词表（钩子/爽点/变强异动/侧面反响/开场强弱/三件套/首屏冲突信号…共 867 词、31 组，以 `rules_codegen.py --check` 实测为准）与阈值（对白下限、水段上限、断供三参、定点修字数下限、编辑采纳下限…共 10 项）只存在一份：`rules/quality_rules.json`。

```bash
# 改判据：只改 JSON，然后重新生成三份产物（Dart 常量 / Python 常量 / 人读总表）
python scripts/rules_codegen.py

# 校验（CI 门禁）：生成物与 JSON 必须逐字一致，否则失败
python scripts/rules_codegen.py --check

# 想知道两端词表差在哪、该不该收编：用真实成书 A/B（只测量、不改表）
python scripts/ab_rules_parity

# 想知道当前「达线」是否已与人评对齐（当前：0 条真实标注 = 未对齐）
python scripts/quality_validation
```

| 想知道 | 看哪里 |
|---|---|
| 当前阈值是多少、为什么是这个数 | `docs/quality-rules-current.md`（生成物，别手改） |
| 双端常量是否被手改 | `test/engine/quality/quality_rules_parity_test.dart` + `scripts/test_quality_rules_parity.py` |
| 两端词表差在哪、收编影响面多大 | `python scripts/ab_rules_parity`（实测语料出结论，不靠推断） |
| 指标与人评是否真的相关（该不该用） | `docs/human-eval-workflow.md` + `python scripts/quality_validation` |
| 真实成书上双端**算法**是否一致 | `tool/verify_*_parity_test.dart`；其中 **payscene 与 drought 两份在 CI 跑**（`Dual-end parity (corpus-free)` 步骤显式执行）——它们读入库固化基线 `rules/payoff_scene_parity.json` / `rules/payoff_drought_parity.json`，Python 侧由 `scripts/test_payoff_scene_parity.py` 与 `scripts/test_drought_parity.py` 守（逐例比对 + 基线过期检测 + 阈值单一数据源）。stylefp 一份仍依赖 `data/generated/` 语料（输入是整篇正文，无法不提交生成产物而固化），需本地跑 `python tool/gen_parity_baselines.py` 生成基线，`--check` 可重算比对 |

> CI 里跑的 `flutter test` **不再**包含「基线缺失即 SKIP 通过」的用例——这类检查已移入 `tool/`，缺依赖时会直接失败，避免「测试全绿但双端口径其实不一致」的假绿。
>
> 2026-10-14：payscene（纯函数枚举 240 例）与 drought（18 本真实成书逐章密度输入随基线固化）两份对账不再受语料限制，CI 新增 `Dual-end parity (corpus-free)` 步骤显式执行它们。三处形成闭环：Python 测试钉「基线 == 当前 Python 重算」（防过期后 Dart 与旧 JSON 假绿）+ Dart 对账钉「Dart == 基线」+ 阈值单一数据源/通道语义护栏。drought 的真机全链路（原文→密度→断供带）另有 `tool/verify_drought_corpus_e2e_test.dart` 按需本机跑（密度带 ±0.05/千字容差——Python round 到 2 位、Dart 不舍入，zones 仍精确比对）。stylefp 无法固化（输入是整篇正文），仍需本地语料。

## 本地运行与构建

### 前置

- 安装 [Flutter 3.44+ / Dart 3.12+](https://docs.flutter.dev/get-started/install) 与 Windows 工具链。**Windows 桌面为主力平台**（仓库维护 `windows/` 运行器且 CI 构建验证）；另有独立网页工作台；其余端未随仓库提供。
- 国内镜像（可选）：
  ```bash
  $env:PUB_HOSTED_URL='https://pub.flutter-io.cn'
  $env:FLUTTER_STORAGE_BASE_URL='https://storage.flutter-io.cn'
  ```

### 安装依赖

```bash
flutter pub get
```

### 运行

```bash
flutter run -d windows # Windows 桌面（主力平台）
```

> 另有独立网页工作台：`web/index.html` + `web/app.js` + `web/ai.js`，直接用浏览器打开即可；它不是 Flutter Web 构建产物，功能与桌面端不完全一致。工作台内可进入**关系引导图**（`web/relations.html`，亦可单独打开）：梳理人物关系 / 情节 / 伏笔的可视化画布，支持从作品设定自动播种与桌面项目 JSON 导入。

> Android / iOS / macOS / Linux 运行器未随仓库提供，也未在 CI 验证；如需支持请自行 `flutter create .` 生成运行器后适配（见下节）。

### 平台运行器（首次需要）

`windows/` 与 `web/` 运行器已随仓库提供；若目录缺失或需要其他平台，请先执行一次：

```bash
flutter create .
```

该命令会按当前 `pubspec.yaml` 补齐平台运行器与配置，**不会覆盖你已写的 `lib/` 代码**。

### 核心验证（与 CI 保持同一组核心门禁）

```bash
# Windows 便携包：共享构建入口（正常走 Flutter，VS 探测失败时受控回退 MSVC/Ninja）
python scripts/build_windows.py
python scripts/smoke_windows_release.py --seconds 6
python scripts/package_windows.py

# 规则单一数据源校验（CI 同口径）：生成物与 rules/quality_rules.json 必须一致
python scripts/rules_codegen.py --check

# 本地全量验证：analyze、测试/覆盖率、双端对账、Python、Web 四套回归、Windows 构建与便携包校验
powershell -ExecutionPolicy Bypass -File verify-novel.ps1
```

> CI 生成 `InkSmith-<version>-windows-x64.zip` 便携包及 SHA-256 校验文件；ZIP 使用正斜杠路径、包含 `LICENSE`，并校验 EXE、Flutter 运行库、AOT、ICU 与资源清单完整。构建后必须通过真实 EXE 首帧窗口与 6 秒稳定性冒烟；`installer.iss` 是可选的 Inno Setup 安装脚本，需要本机安装 Inno Setup 后手动编译。

### 本地验证参数

```powershell
powershell -ExecutionPolicy Bypass -File verify-novel.ps1            # analyze + Flutter 测试/覆盖率 + 双端对账 + Python + Web 四套回归 + Windows 构建/启动冒烟/便携包
powershell -ExecutionPolicy Bypass -File verify-novel.ps1 -SkipBuild # 跳过 Release 构建与便携包
powershell -ExecutionPolicy Bypass -File verify-novel.ps1 -SkipPython -SkipWeb # 仅跑 analyze + Flutter 测试
```

> 日志输出到 `verify-logs/`。Flutter 测试会生成 `coverage/lcov.info`，本地脚本与 CI 都要求行覆盖率 ≥ 80%。

### 静态检查与测试

```bash
flutter analyze
flutter test
```

当前测试与覆盖率以 CI 实际输出为准；CI 要求已采集生产文件的行覆盖率不低于 **80%**，并校验 12 个关键安全/存储/质检文件必须进入 LCOV（`secret_store` / `llm_config` / `novel` / `pipeline_storage` / `composite_quality_gate` / `app_database` / `chapter_repository` / `chapter_snapshot_service` / `novel_repository` / `setting_repository` / `novel_quality_checker` / `fanqie_gate_checker`）。测试覆盖模型序列化、模板生成、存储可靠性、导出、AI 流水线、断点续传、导入幂等、隐私文案、Windows DPAPI 通道，以及**质检词表/阈值的双端对账**（`quality_rules_parity_test`）。

**写作能力下限护栏**（`test/engine/quality/writing_ability_test.dart`）：不再只验「引擎跑得通」，而是断言**引擎真实产出的小说达到质量下限**——5 题材 × 2 章连写，逐章钉住番茄闸门达线（≥80 分且无阻断项/否决）、文笔卫生分、AI 味密度、相邻段落重复率、对白占比与成章字数；全书钉住敏感词干净、跨章一致性（世界观/剧情/主角连续性为 0）与主角真实落地。同文件另带**负样本对照**（注水稿、AI 味堆砌稿必须跌破能力线），确保这些分数断言不是「质检器坏了也照样绿」的恒真命题。阈值全部取自实测基线并留余量，只拦能力塌陷级退化；离线冒烟（三章 `test/smoke/write_demo_novel_test.dart`、1 万字长文 `test/smoke/write_long_novel_test.dart`）与全链路 E2E（`test/features/full_novel_e2e_test.dart`）同口径校验分数下限。

### CI 流水线

仓库已配置 GitHub Actions（`.github/workflows/ci.yml`）：push / PR 到 `main` 或 `master` 自动执行。Windows 构建会等待 Flutter 测试和 Web 回归全部通过后才打包上传。

1. **dart analyze --fatal-infos** — 静态检查零告警（任何 info 含 deprecation 都算失败）
2. **Python 侧门禁** — `compileall` + `ruff --select=F` + **`rules_codegen.py --check`（规则生成物与数据源一致性）** + 全量 `unittest` + 各模块 `--help` 入口回归 + 离线三章成书冒烟
3. **flutter test --coverage** — 全量测试 + 双端对账 + 覆盖率门槛 **80%**，并校验 12 个关键安全/存储/质检文件进入 LCOV
4. **Web 回归** — 书架、编辑器、AI 守卫、导入原子性、错误路径与关系引导图四套无依赖浏览器回归
5. **Windows 专属测试与 Release 交付冒烟** — 先跑 GBK 解码/导入与密钥存储测试；`build_windows.py` 构建并校验运行资源，`smoke_windows_release.py` 验证真实 EXE 首帧可见、稳定 6 秒，并以两个独立进程验证 DPAPI、保存、重启读回、索引恢复与 TXT 导出
6. **Windows 便携包** — ZIP + LICENSE + LF 格式 SHA-256 校验文件自动上传

本地等效命令：`powershell -ExecutionPolicy Bypass -File verify-novel.ps1`（默认含 analyze、Flutter 测试/覆盖率、双端对账、Python、Web 四套回归、Windows 构建/启动与跨进程交付冒烟、便携包校验）。覆盖率、构建、交付冒烟和打包分别由 `scripts/verify_coverage.py`、`scripts/build_windows.py`、`scripts/smoke_windows_release.py`、`scripts/package_windows.py` 提供，CI 与本地调用同一实现；`scripts/test_delivery_gate.py` 防止门禁范围再次漂移。

## 数据存储位置

- 项目数据：各平台 `applicationSupportDirectory/novels/`，每个项目一个 `<id>.json` 文件 + 一个 `index.json` 索引；删除的项目暂存于 `novels/trash/projects/`（30 天或最多 50 份，可在书架「回收站」恢复），删除的章节暂存于 `novels/trash/chapters/`。
- AI 设置：`llm_settings.json`（原子写 tmp+rename；Windows 桌面版使用 DPAPI 加密 API Key，本地 Ollama 地址免 API Key）。
- 阅读设置：`app_settings.json`（主题/字号/行距/衬线）。
- 敏感词：`sensitive_words.json`（自定义词）+ `sensitive_stats.json`（历史命中统计）。
- 跨端迁移：直接拷贝对应的 `<id>.json` 文件到目标设备的 `novels/` 目录即可；也可以在书架使用「导入」选择 JSON 备份恢复为新作品，或导入 TXT / Markdown 原稿继续写。

## 密钥与安全

- **模板入库、真值不入库**：把 `.env.example` 复制成 `.env.local` 填真 Key；`.gitignore` 的 `.env.*` 规则覆盖它，且 `scripts/test_secret_hygiene.py`（CI 跑）会断言它确实处于被忽略状态、并扫描**已入库文件**里是否出现高熵密钥串（防止 `git add -f` 与误粘贴）。
- **真机跑书默认不花钱**：`python tool/live_run.py` 只做 Key 体检 + 花费试算，不发一次请求；确认后显式加 `--yes` 才会拉起 `novel_pipeline.py`。
- **凭据加密**：应用内的 AI 设置在 Windows 桌面用 DPAPI 加密 API Key（`lib/core/security/secret_store.dart`），不落明文 JSON；DPAPI 通道本身有单测。
- 本仓库**禁止**在代码/文档/日志里写入真 Key；`.env.local` 若曾被分享或提交过，请到各平台轮换密钥。

## 架构要点

- **引擎切换**：`generationEngineProvider` 按设置 `useLlm` 切换 `LlmEngine` / `TemplateEngine`。
- **Windows 单实例**：运行器使用 `Local\\MoJiangInkSmith_SingleInstance` 互斥体，避免重复开实例竞争项目文件。
- **降级路径**：AI 标题失败回退「第 N 章」、AI 记忆超时后台继续、连接超时 8 秒、生成取消保留已生成章节。
- **本地模型接入**：走「云端 API」提供商分支 + Base URL `http://127.0.0.1:19110`（llama-server）或 `http://localhost:11434`（Ollama）。

## 说明

- 本工程为 MVP 基线的持续演进版本；模板生成质量依赖内置语料规模，可继续扩充题材与句式库。
- 测试由 QA 负责，详见各自的单元测试 / 组件测试。
