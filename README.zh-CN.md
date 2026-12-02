# Codex GABRIEL

[English](README.md) · **简体中文**

Codex GABRIEL 通过你本地已用 ChatGPT 登录的 Codex CLI（`codex exec`）来运行官方 [OpenAI GABRIEL](https://github.com/openai/GABRIEL)，无需 OpenAI 开发者 API Key。项目提供两部分能力：

1. **`CodexDispatcher`**：标准 GABRIEL `get_all_responses_fn` 适配器，可直接用于官方 GABRIEL 的各类纯文本任务（`rate`、`classify`、`extract`、`deidentify`、`rank`、`codify`、`paraphrase`、`compare`、`bucket`、`poll`、`whatever` 等）。
2. **`gabriel-codex` CLI**：面向 CSV 的轻量命令行工具，支持 `rate`、`classify`、`extract` 三类任务、按条目断点续跑、自动重试与原子写盘。

整个流程需要联网以及支持 Codex 的 ChatGPT 账户（启动 Codex 子进程时会自动剥离 `OPENAI_*` API 环境变量）。

## 安装

需要 Git、Python 3.11+ 和 Codex CLI。已在 macOS、Python 3.12 与 `openai-gabriel >= 1.1.9` 环境验证。

```bash
git clone https://github.com/pc9413/codex-gabriel.git
cd codex-gabriel
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

## 在 Python / Notebook 中调用官方 GABRIEL 全家桶

实例化 `CodexDispatcher()`（默认自动读取 `~/.codex/config.toml` 中的模型并自动探测 Codex CLI），直接作为 `get_all_responses_fn` 传给任何纯文本 GABRIEL 函数：

```python
import asyncio
import pandas as pd
import gabriel
from gabriel_codex import CodexDispatcher

dispatcher = CodexDispatcher(
    model="gpt-6.2-astra",      # 可选；不传则读取 ~/.codex/config.toml
    reasoning_effort="low",     # 可选；推荐用于评分/分类等结构化任务
    chunk_size=10,
    workers=5,
)

df = pd.DataFrame([
    {"review_id": "001", "text": "Clear sound and comfortable fit."},
    {"review_id": "002", "text": "Battery died after two weeks."},
])

async def main():
    rated = await gabriel.rate(
        df,
        column_name="text",
        attributes={"sound_quality": "0-100 rating of sound quality."},
        save_dir="outputs/rate_demo",
        get_all_responses_fn=dispatcher,
    )
    deidentified = await gabriel.deidentify(
        df,
        column_name="text",
        save_dir="outputs/deidentify_demo",
        get_all_responses_fn=dispatcher,
    )
    return rated, deidentified

asyncio.run(main())
```

`CodexDispatcher` 会在 `codex exec` 时禁用 `shell_tool`、`plugins` 和 `apps`，校验结构化 JSON 输出，并将已完成的条目按 ID 写入 `<save_stem>_codex_raw/checkpoint.jsonl`——即使 GABRIEL 内部打乱了属性顺序或你中途调整了 `chunk_size`，断点续跑依然有效。

## 用一条合成评论试跑 CLI

先检查 Codex CLI、ChatGPT 登录状态、默认模型与 GABRIEL 安装情况：

```bash
.venv/bin/gabriel-codex doctor
```

如果本机同时装有多个 Codex CLI（例如 PATH 里是较旧的 Homebrew CLI，而桌面端内置了新版 CLI），可通过 `--codex-bin` 指定路径：

```bash
codex_bin="/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
.venv/bin/gabriel-codex doctor --codex-bin "$codex_bin" --model gpt-6.2-astra
```

运行随附的合成评论样例（[合成样例](examples/reviews.csv) · [任务配置](configs/otc_hearing_aids.json) · [实跑记录](VALIDATION.zh-CN.md)）：

```bash
.venv/bin/gabriel-codex run \
  --input examples/reviews.csv \
  --output outputs/demo \
  --config configs/otc_hearing_aids.json \
  --keep-columns rating \
  --codex-bin "$codex_bin" \
  --model gpt-6.2-astra \
  --reasoning-effort low \
  --row-limit 1 --chunk-size 1 --workers 1
```

结果会直接输出到 `outputs/demo/results.csv`（样例配置为 1 行 × 27 列），同时生成 `outputs/demo/run_manifest.json` 与任务检查点。

## 在自己的 CSV 上运行 CLI

将 `--input` 指向你的 CSV，`--output` 指向输出目录：

- `--id-column`（默认 `review_id`）：以字符串读取（`dtype=str`），保留 `00123` 等前导零。
- `--text-column`（默认 `full_text`）：空值或纯空白行会跳过模型调用，结果保留 `NA`（不会把 `NaN` 当成文本 `"nan"` 送去打分）。
- `--keep-columns`（默认为空）：逗号分隔的需保留原表列名；传 `""` 表示不额外保留列。
- `--tasks`（默认 `rate,classify,extract`）：可任选其中一项或多项。
- `--reasoning-effort`：可选推理档位覆盖（如 `low`、`medium`、`high`）。
- `--row-limit`：`0` 表示全部行。
- 任务配置中的 `rate.missing_values`：可选数值哨兵列表（如 `[-1]`），仅当配置了该字段时才将对应数值转为 `NA`；未配置时负数评分会原样保留。
- `--resume` / `--no-resume`：默认开启断点续跑；若同一输出目录已存在不同任务配置的历史记录，会阻止混跑（可用 `--no-resume` 强制覆盖或换新输出目录）。

## 适用范围与限制

`CodexDispatcher` 仅支持 **`n=1` 的纯文本 GABRIEL 任务**。若传入 `prompt_images`、`prompt_audio`、`prompt_pdfs`、`web_search=True`、自定义 `tools` 或 `n != 1`，会直接抛出 `NotImplementedError`；依赖 embedding 接口的 GABRIEL 功能不在 Codex CLI 支持范围内。

## 离线测试与许可

```bash
.venv/bin/python -m unittest discover -s tests -v
```

项目采用 Apache License 2.0。[许可证](LICENSE) · [归属说明](NOTICE)
