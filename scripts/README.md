# 墨匠 · Python 脚本与 AI 流水线说明

本目录存放「墨匠」小说写作项目的 Python 辅助脚本。**密钥一律经环境变量注入，不写入任何文件、不提交 git。**

## 脚本清单

| 脚本 | 用途 |
|---|---|
| `generate_novel.py` | 单模型长篇小说批量生成（多 pass + 断点续传 + 质检 + 导出）。已拆出下方兄弟模块，本文件保留生成编排 + 共享函数库 |
| `gen_llm.py` | generate_novel 的通用流式 LLM 调用 + JSON 解析层（2026-10-10 拆出） |
| `gen_quality.py` | generate_novel 的质检指标 / 文风指纹 / 文本卫生（爽点/异动/侧反密度、断供、AI 味深度、钩子判定）（2026-10-10 拆出） |
| `novel_pipeline.py` | **多模型协作流水线主程序**：多角色分工生成（规划/正文/润色/标题/审校/终审…）+ 断点续传 + 终审三级权力。已拆出下方兄弟模块，本文件保留**触网编排** |
| `pipeline_llm.py` | novel_pipeline 的 LLM 调用层：角色槽位配置 / 健康池 / 故障转移（2026-10-03 拆出） |
| `pipeline_prompts.py` | novel_pipeline 的各角色提示词（纯字符串构建，无 I/O、无网络）（2026-10-10 拆出） |
| `pipeline_quality.py` | novel_pipeline 的纯规则质检 / 采纳闸 / 文本卫生（无网络、无 LLM 调用）（2026-10-10 拆出） |
| `pipeline_state.py` | novel_pipeline 的断点续传状态读取（读者反馈 / 评审 / 打回补丁 / 跨章状态）（2026-10-10 拆出） |
| `foreshadow.py` | 伏笔台账 / 跨章状态清单（2026-10-03 拆出） |
| `fanqie_review.py` | **番茄过审评审器**（本地零成本）：合规红线 / 评审门 / 定点修 prompt。已拆出下方兄弟模块，本文件保留红线合规 + review_chapter/review_book/fix_prompt |
| `fanqie_text.py` | fanqie_review 的文本基础工具：字数 / 句 / 段 / 对白占比 / 章切分（2026-10-10 拆出） |
| `fanqie_metrics.py` | fanqie_review 的完读率 / 同质化 / 结构指标：首屏、节奏、水段、套句、漂移、重复（2026-10-10 拆出） |
| `fanqie_world.py` | fanqie_review 的世界观专名一致性：抽专名、按专名判题材落地（2026-10-10 拆出） |
| `qa_semantic_check.py` | **投前语义硬伤检测器**（人称 / 称谓 / 题材内容 / 关系张冠李戴，关卡 1–4 纯规则零 LLM 成本）。已拆出下方兄弟模块，本文件保留 load_chapters / print_report / main |
| `qa_text.py` | qa_semantic_check 的文本基础：对白剥离（多关卡复用）（2026-10-10 拆出） |
| `qa_pov.py` | qa_semantic_check 关卡1：人称漂移 + 叙述块切分（2026-10-10 拆出） |
| `qa_names.py` | qa_semantic_check 关卡2：主角称谓漂移 + 候选名发现/聚类（2026-10-10 拆出） |
| `qa_content.py` | qa_semantic_check 关卡3：题材内容塌陷（标题-内容脱节）（2026-10-10 拆出） |
| `qa_relation.py` | qa_semantic_check 关卡4：人物关系张冠李戴（2026-10-10 拆出） |
| `fanqie_prompts.py` | 番茄向写作准则与 prompt 库（与 `fanqie_review.py` 指标一一对应） |
| `demo_novel_gen.py` | 离线模板引擎演示（纯语料拼接，无 API，用于对比） |
| `rules_codegen.py` | **质检规则单一数据源**：读 `rules/quality_rules.json` 生成 Dart/Python 双端常量与 `docs/quality-rules-current.md`；`--check` 为 CI 门禁 |
| `human_eval_correlation.py` | **人评相关性实验**：Spearman + 置换检验，回答「指标涨了人评涨了吗」（见 `docs/human-eval-workflow.md`） |
| `test_secret_hygiene.py` | 密钥卫生回归：`.env.local` 必须被忽略、入库文件不得出现真 Key |
| `verify_coverage.py` | 共享覆盖率门禁：校验 LCOV 完整性、80% 行覆盖率和 12 个关键生产文件；CI 与本地脚本共用 |
| `build_windows.py` | 共享 Windows Release 构建：正常走 Flutter，仅在 VS 探测失败时回退已安装的 MSVC/CMake/Ninja，并校验运行资源 |
| `smoke_windows_release.py` | 真实 EXE 交付冒烟：首帧可见且稳定 6 秒；临时目录两阶段验证 DPAPI、保存、跨进程重启读回、索引恢复与 TXT 导出，不碰用户数据 |
| `package_windows.py` | 共享 Windows 便携包门禁：正斜杠 ZIP 路径、LICENSE、运行资源完整性、ZIP CRC 与 LF 格式 SHA-256 |
| `test_delivery_gate.py` | 交付契约回归：CI 与本地一键验证不得漏掉双端对账、四套浏览器回归或共享门禁 |
| `pipeline_watchdog.py` | 长跑守护：Windows 防休眠、单实例锁、子进程退出后续传重启、指数退避与唤醒检测 |
| `windows_power_request.py` | Windows `SetThreadExecutionState` 电源请求封装；非 Windows 为显式空操作 |
| `watchdog_pipeline.ps1` / `watchdog_novel.ps1` | 长跑守护入口：转调统一 Python 守护器，保留原有参数 |

> **novel_pipeline 模块拆分约定**：`novel_pipeline.py` 已按职责拆为上述兄弟模块，
> 用 `from pipeline_x import (...)` **转发导入**，使 `import novel_pipeline as np` /
> `from novel_pipeline import Y` 两种用法零改动（仓库内 16 个测试/探针脚本依赖此契约）。
> 触网编排函数（`main` / `fact_check_stage` / `plan_scenes_or_fallback` …）**必须留在
> `novel_pipeline.py`**——测试用 `patch.object(novel_pipeline, "llm_call"/"call_chain"/…)`
> 打桩，搬到子模块会让补丁落空、静默发真网络请求。对外符号面由
> `scripts/test_pipeline_surface.py` 锁死，漏转发即红。

---

## 环境变量（密钥注入）

| 变量 | 用途 |
|---|---|
| `NOVEL_KEY_AMD` | AMD Radeon 端点（正文写手主力） |
| `NOVEL_KEY_SENSE_K1/K2/K3` | Sensenova（商汤）三个工作区 Key（规划/润色/标题/审校） |

启动前设置（PowerShell 示例）：

```powershell
$env:NOVEL_KEY_AMD = "..."
$env:NOVEL_KEY_SENSE_K1 = "..."
$env:NOVEL_KEY_SENSE_K2 = "..."
$env:NOVEL_KEY_SENSE_K3 = "..."
```

---

## novel_pipeline.py 使用

```bash
# 10 万字全书（断点续传：中断后重跑同一命令自动继续）
python -u novel_pipeline.py --total-words 100000 --max-chapters 40 \
  --output D:\path\novel.jsonl

# 小规模验证（推荐先跑 3000~6000 字）
python -u novel_pipeline.py --total-words 3000 --max-chapters 1 --output test.jsonl

# 守护模式（Windows 防休眠 + 崩溃后续传重启）
powershell -ExecutionPolicy Bypass -File watchdog_pipeline.ps1

# 换机/换书时可用参数覆盖（缺省值由脚本自身位置推导仓库根，不再硬编码绝对路径）
powershell -ExecutionPolicy Bypass -File watchdog_pipeline.ps1 `
  -TotalWords 15000 -MaxChapters 5 -OutputFile D:\path\novel.jsonl

# 也可直接运行 Python 入口；恢复既有 10 万字长跑时指定原 jsonl
py -3.12 scripts/pipeline_watchdog.py --output D:\path\novel.jsonl `
  --total-words 100000 --max-chapters 40 --max-restarts 8
```

PowerShell 入口默认使用 `py -3.12`，避免Windows PATH 中其他 `python.exe` 抢占；可用 `-Python <解释器路径>` 显式覆盖。

输出：`--output` 指定 jsonl 进度文件（大纲 + 章节 + 评审卡 + 日志），完成自动导出同名 `.txt`、`.评估卡.txt`、`.上架包.txt`。

---

## 番茄过审闭环（2026-09-09）

目标：不靠换模型，把「写完就算」改成「写完必须过一把可量化的尺」。

```
写手（fanqie_prompts 准则）
   ↓ 每章
fanqie_review.review_chapter()  ← 对白占比/首屏/四件套/水段/套句/漂移/红线
   ↓ 不达标（默认 <78 分）
fix_prompt() → 编辑器只改问题处 → 重评，分数不升则丢弃
   ↓ 前 3 章额外一轮首屏 300 字强化（降分则丢弃）
全书末尾：.评估卡.txt + .上架包.txt（书名 3 选 1 / 简介 / 标签 / 卖点）
```

新增参数：

| 参数 | 默认 | 作用 |
|---|---|---|
| `--review-pass` | 78 | 单章评审低于此分触发一轮定点修 |
| `--golden-chapters` | 3 | 前 N 章额外做首屏强化 |
| `--no-fanqie-pack` | — | 不生成评估卡与上架包（评审闸门仍生效） |

单独评审已有成书（不调 API）：

```bash
python fanqie_review.py ../data/generated/genre_lishi_v2.txt --genre 历史 --protagonist 顾沉舟
python fanqie_review.py novel.txt --json          # 嗂给脚本或 CI 用

# 加 --outline-json 后额外做「大纲↔正文」一致性检查：
# 大纲 world 专名在正文一个都不命中 = 写手跑题，直接计为硬伤（旧版 14 本里 6 本属此种）
python fanqie_review.py novel.txt --genre 科幻 \
  --protagonist 奚照 --outline-json novel.jsonl
```

口径提醒：词表与阈值是「编辑初审」的代理，不是番茄官方规则；命中不等于被拒。
它的作用是给生成端一把能量化的尺，取代旧的「爽点词命中次数」——那个指标会奖励套路。

> **双端同步**：`fanqie_prompts.py` ↔ `lib/engine/writing_guidelines.dart`（`fanqieGate` 块）、
> `lib/ai_pipeline/prompts/pipeline_prompts.dart`（`writerSystemPrompt`）。
> 改任一处必须同步另一处，并跑 `test/engine/writing_guidelines_test.dart`（里面钉住了
> 「通用技法不得含修仙意象」「非修仙题材拿不到丹田/周天」两条防渗漏断言）。

---

## 角色分配（2026-09-05 全量实测定稿）

| 角色 | 主用 | 备选 | 参数要点 |
|---|---|---|---|
| 规划官（大纲/场景） | AMD `DeepSeek-V4-Flash` | NVIDIA `deepseek-v4-flash-0731` | temp=0.8，max_tokens=4000；正常延迟可达 240s，与 300s 硬超时很贴 |
| 正文写手 | AMD `DeepSeek-V4-Flash` | dsf (K2) | temp=0.8，约 17~20 字/s |
| 去AI味编辑 | Sensenova `kimi-k3` (K2) | AMD 兜底 → 保原文 | temp=1.0；kimi 配额波动大，失败自动降级 |
| 标题官 | dsf (K2) | — | temp=0.8，max_tokens≈300 |
| 一致性审校 | Sensenova `glm-5.2` (K1) | dsf (K2) | temp=1.0，max_tokens≥3000，每 5 章一次 |

Key 负载：K1=glm 低频角色；K2=dsf+kimi 中频；AMD=写手主+编辑兜底；K3 闲置应急。

> **所有 Sensenova 系模型必须传 `chat_template_kwargs.enable_thinking=false`**
> （推理模型默认开思维链，会把 token 吃光导致 content 为空）。

---

## API 实测状态（2026-09-05）

**✅ 可用**：AMD `DeepSeek-V4-Flash`、Sensenova `glm-5.2`(K1/K3)、`deepseek-v4-flash`(K2)、`kimi-k3`(K2)

**❌ 弃用**：
- `sensenova-6.8-flash-lite`：当日全灭（429/空响应）
- `deepseek-v4-pro`：思维链不可控，content 常空
- OpenRouter：账户 402 余额不足；模型 `stealth/ox-alpha` 已更名 `z-ai/glm-5.3-flash`
- NVIDIA：`z-ai/glm-5.2` 已 EOL（410），其余常见模型 404/410

> 商汤平台配额**波动剧烈**（同一组合几小时内 可用→429→恢复 都发生过）。
> 某角色频繁失败时：① 先查该 key 配额状态 ② 检查 glm 系 max_tokens 是否 ≥4000。

---

## 常见问题

| 现象 | 处理 |
|---|---|
| 规划输出为空/JSON 截断 | glm 需 temp=1.0 + max_tokens≥4000；换 dsf(K2) 备选 |
| kimi 429（token plan / RPM） | 自动切 AMD 兜底润色，再失败保原文（不影响成书） |
| 进程无输出 | `Start-Process` 重定向时 Python 全缓冲，用 `python -u` 或看 jsonl 行数 |
| 长任务中途退出 | 断点续传自动恢复；配合 `watchdog_pipeline.ps1` 自动拉起 |
| Windows 睡眠后守护消失 | 使用新版 `watchdog_pipeline.ps1` / `pipeline_watchdog.py`；守护存活期间会注册 `ES_SYSTEM_REQUIRED` 电源请求。手动合盖、强制关机或系统崩溃仍可能终止进程，重启后需重新拉起守护 |
| 章节缺失 | 大纲 33 章实际生成可能跳章，重跑同一命令会自动补缺章 |

---

## 与墨匠应用的关系

`lib/ai_pipeline/`（Dart）是同一流水线的应用内实现，角色分工与参数要点与本文件一致。
端到端冒烟脚本：`tool/pipeline_smoke.dart`（`dart run tool/pipeline_smoke.dart`，需设置上述环境变量）。
