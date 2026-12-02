# Codex GABRIEL 验证记录

[English](VALIDATION.md) · **简体中文**

## 2026-12-02 · v1.1.0 精简重构与通用 GABRIEL 验证

在 `v1.1.0` 移除过度防御锁定、解锁零参数 `CodexDispatcher()`、补全 `--disable shell_tool` 与 `--reasoning-effort`、改为按条目的 `checkpoint.jsonl` 断点续跑并修复 CSV 前导零/空文本/空白符去重/负分误抹除/全 `unknown` 抽取报错后，基于 PyPI 官方 `openai-gabriel 1.1.9` 与桌面版 Codex CLI `0.171.0-alpha.13.2`（`--model gpt-6.2-astra --reasoning-effort low`）完成了以下验证：

- **离线测试**：`unittest` 共 **27 项全部通过**（耗时 0.602s），覆盖环境探测、`CodexDispatcher`、官方 `gabriel.rate` / `gabriel.whatever` 集成、Pipeline 边界数据修复、清单锁以及 CLI 参数解析。
- **`doctor` 检查**：确认返回 `status: ok`、ChatGPT 登录态正常、`codex-cli 0.171.0-alpha.13.2` 与 `openai-gabriel 1.1.9`。
- **实时 CLI 端到端（`examples/reviews.csv`）**：`rate`、`classify`、`extract` 全部一次跑通并直接写入指定输出目录，`results.csv` 为 `1` 行 × `27` 列（保留 `review_id="demo-1"`，按配置 `missing_values: [-1]` 正确转为 `NaN`），`run_manifest.json` 状态为 `completed`。
- **实时多行并发批次端到端（`chunk_size=2, workers=2`）**：验证 5 行合成 CSV（含 `00101`–`00105` 前导零 ID、空白变体重复行 `00103` 及空文本行 `00105`），产出 `(5, 27)` 的 `results.csv`，完整保留前导零 ID、`00103` 分类结果与 `00101` 一致、`00105` 跳过模型调用保留 `NaN`，各任务 `checkpoint.jsonl` 在并发写入下均逐行完整解析。
- **无网沙箱续跑检查**：在断网沙箱下原样重跑上述单行与 5 行并发命令，均直接命中 `checkpoint.jsonl` 完成合并输出，零模型请求。
- **实时 Python API 验证**：直接使用 `CodexDispatcher` 成功驱动 `gabriel.deidentify` 与 `gabriel.whatever`。

---

以下记录来自独立 `1.0.0` 发布前的两次验证。2026 年 12 月 1 日使用一条合成评论，7 月使用原开发环境中的研究数据。旧版标签、子模块和历史运行目录均指当时的原开发工作区。12 月验证使用的合成输入现收录在本仓库。[合成样例](examples/reviews.csv)

## 2026-12-01 · GPT-6.2-Astra 合成评论验证

使用固定的 GABRIEL 1.1.9 依赖和一条合成英文评论，以 ChatGPT 登录桌面应用自带的 Codex CLI `0.171.0-alpha.13.2`。通过 `--codex-bin` 选定该 CLI，三个批次都显式传入 `--model gpt-6.2-astra`。`rate`、`classify`、`extract` 各在第一次尝试时成功，最终 CSV 为 1 行 × 27 列，保留输入 ID。该样例验证调用链，样本规模不足以评估模型标注质量。

同机 PATH 中的 Homebrew CLI `0.149.1` 通过了 `doctor`，但在首次模型请求时返回 `model_not_in_accessible_catalog`。此次合并复核中，运行器的 28 项离线测试全部通过。[桌面 CLI 运行示例](README.zh-CN.md)

## 2026-07-15 · 原开发仓库验证

结论：**通过**。本目录可在不修改旧版的前提下，使用官方 GABRIEL 1.1.9，通过 ChatGPT 登录的 Codex 完成现有 OTC 项目的 `rate`、`classify`、`extract` 三类任务；验证过程中未提供或使用 OpenAI 开发者 API Key。

### 版本与隔离

- 旧版 Git 基线：commit `7b66f886f662ec8d68b06645dde6ebd254cd480f`，tag `legacy-working-v1.1.8`。
- 旧版 GABRIEL 子模块仍固定在 `559be86498ad61f7ea822fdb0ea80cfde1bd88c6`（v1.1.8）。
- 新版 GABRIEL：发行版与源码版本均为 `1.1.9`。
- 新版官方源码提交：`56b42e084d0599fcb7c7739b668d0f9f89877b0b`。
- 新版使用独立 `.venv`、独立源码目录和独立输出目录。
- 对旧版所有已跟踪脚本、notebook、子模块指针做了逐文件差异检查，结果为零差异；根目录只增加 Git 忽略规则，不改变旧版运行逻辑。

### Codex 登录与调用方式

- Codex CLI：`codex-cli 0.144.1`。
- 登录方式：`ChatGPT`；`doctor` 会拒绝 API-key 登录状态。
- 验证模型：`gpt-5.6-luna`，由命令行显式指定，并在每个 `codex exec` 调用中显式传入。
- 每次运行 GABRIEL 和每个 Codex 子进程时，均移除 OpenAI API Key、Base URL、组织和项目环境变量。
- 适配器源码静态检查确认没有导入 OpenAI SDK，也没有直接 API 主机名。
- 说明：Codex 仍通过 ChatGPT/Codex 登录态联网推理；“不用 API”特指不走 OpenAI 开发者 API 和开发者 API Key/账单链路。

### 自动测试

`unittest` 共 **28 项，28 项通过**。覆盖：

- 模型解析、显式传参和模型变更导致缓存失效；
- ChatGPT 登录限制及 API 环境隔离；
- 官方 GABRIEL 1.1.9 三任务集成；
- 分块、并发、限次重试及子进程取消；
- 输出 schema、ID 完整性和 JSON 校验；
- 缓存 key、元数据类型、模型/Codex 身份及回复 SHA-256 校验；
- 损坏检查点自动重算；
- 同指纹进程互斥、最终 CSV 原子写入；
- 续跑失败时保留仍通过 SHA-256 核验的上次成功结果。

### 真实 10 行验证

- 运行目录：`final_validation_outputs/first10/run_ee2bd23f11d9aefa/`
- 运行指纹：`ee2bd23f11d9aefa58d78458a38b93e8f50dfbfb8a07e1537a78851f46340ad1`
- 适配器源码 SHA-256：`0de760a43530484f7297f26385bf9b62d6760699ef79f1002aea547f8dc8ed4b`
- 结果：10 行 × 27 列，10 个唯一 ID，无重复；三个任务均完成。
- 结果 SHA-256：`15559c135b790a4a0f77623cdb528687ee5a4af09b7a72dece018141f489991c`
- 同规格续跑耗时约 2.3 秒，三个批次均 `cache_hits=1`；回复文件哈希均与元数据绑定。

### 真实 100 行验证与旧版对照

- 运行目录：`final_validation_outputs/first100/run_1b808002340f9b57/`
- 运行指纹：`1b808002340f9b575e1e4f7718ed19c9d55a913d81baa7c1a892ac4ffb7f7959`
- 结果：100 行 × 27 列；与旧版 first-100 的列名、列顺序、ID 顺序、原文和原始星级完全一致。
- 结果 SHA-256：`58969fd38424a92fd770035cc105c9f929d31216cf40ea1d96604836c11dde2b`
- 共 30 个真实 Codex 批次、30 个不同 Codex thread；29 个首试成功，1 个在第二次尝试成功，验证了自动重试。
- 8 个评分字段的所有非空值均位于 0–100；与旧版两边均非空数据的平均绝对差为 3.01–6.91 分。
- 10 个分类字段均为合法布尔值；逐字段与旧版的一致率为 91%–100%。
- 四个受枚举约束的抽取字段全部合法；六个抽取/实体字段与旧版的一致率为 78%–100%。
- 新旧模型结果不要求逐值相同；上述差异符合升级模型和非确定性推理的预期，未发现结构、值域、ID 对齐或解析错误。
- 同规格续跑约 3.0 秒，30 个检查点全部 `cache_hits=1`、全部通过回复 SHA-256 校验，结果哈希保持不变。

### 验证产物与范围

- 已删除本次开发产生的失败 smoke 目录、过期验证目录、根目录误生成的 raw schema、`__pycache__` 和 editable-install 元数据。
- 保留最终 10/100 行验证产物，因为它们是本报告的可复核证据；这些产物被 Git 忽略，不进入源码提交。
- 保留旧版在基线前已经存在的 smoke 文件和输出，因为用户要求旧版原样保留。
- 当前交付和真实验证平台为 macOS/POSIX、Python 3.12；Windows 不在本次已验证平台范围内。
- 当前功能范围是本项目正在使用的 `rate`、`classify`、`extract`。GABRIEL 其他需要 embedding 的任务不在本次交付范围内，不能据此声称已验证。
