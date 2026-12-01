# Codex GABRIEL

[English](README.md) · **简体中文**

用 ChatGPT 登录的 Codex CLI 给 CSV 文本评分（`rate`）、分类（`classify`）和抽取字段（`extract`）。GABRIEL 生成任务提示词，运行器通过 `codex exec` 把每个批次发送给所选模型，再将结果按输入 ID 合并为 CSV。整个流程需要联网，无需 OpenAI 开发者 API Key。

这是由 pc9413 独立维护的运行器。当前运行器版本为 `1.0.0`，依赖固定到 GABRIEL `1.1.9` 的源码提交。[上游 GABRIEL](https://github.com/openai/GABRIEL) · [固定的上游版本](https://github.com/openai/GABRIEL/tree/56b42e084d0599fcb7c7739b668d0f9f89877b0b)

## 安装

准备 Git、Python 3.11 或以上版本和可用的 Codex CLI。以下命令已在 macOS 和 Python 3.12 环境验证。

```bash
git clone https://github.com/pc9413/codex-gabriel.git
cd codex-gabriel
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

## 用一条合成评论试跑

以下命令在仓库根目录执行。桌面会话提供 `CODEX_APP_RUNTIME_CLI_PATH` 时，命令使用桌面内置 CLI；在普通终端中会从 PATH 查找 `codex`。也可以把 `codex_bin` 设为已安装的 CLI 的绝对路径。

```bash
codex_bin="${CODEX_APP_RUNTIME_CLI_PATH:-codex}"
model="gpt-6.2-astra"
"$codex_bin" login status
.venv/bin/gabriel-codex doctor --codex-bin "$codex_bin" --model "$model"
```

登录状态应显示 `Logged in using ChatGPT`。如需登录，运行 `"$codex_bin" login` 并选择 ChatGPT 账户。`doctor` 只检查登录状态、模型配置和 GABRIEL 版本。下面的 `run` 命令会实际使用 Codex 账户额度；模型名可换为该账户和 CLI 有权使用的型号。

```bash
.venv/bin/gabriel-codex run \
  --input examples/reviews.csv \
  --output outputs/demo \
  --config configs/otc_hearing_aids.json \
  --codex-bin "$codex_bin" --model "$model" \
  --row-limit 1 --chunk-size 1 --workers 1
```

随附样例只有一条虚构的助听器评论，ID 为 `demo-1`。运行成功后，终端会打印最终 CSV 和清单的路径。使用这份配置的验证结果是 1 行、27 列。清单记录显式传给每个 Codex 批次的模型名；服务端可用性以实际请求为准。[合成样例](examples/reviews.csv) · [任务配置](configs/otc_hearing_aids.json) · [实跑记录](VALIDATION.zh-CN.md)

## 在自己的数据上运行

将 `--input` 换为自己的 CSV，再按需调整 `--row-limit`（`0` 表示全部行）、`--chunk-size` 和 `--workers`。默认用 `review_id` 标识原始行，用 `full_text` 提供原文，并保留 `rating`。可通过 `--id-column`、`--text-column` 和 `--keep-columns` 改列名。输入文本会作为提示词的一部分发送给登录的 Codex 服务。

当前版本有三项会影响结果复核的限制。

- **标识符。** CSV 读取时会做类型推断，纯数字 ID 的前导零可能丢失。含前导零的数据可先加固定文本前缀，再核对输出 ID 与输入逐行一致。
- **空文本。** 缺失值可能被转换为文字 `nan` 并得到评分。运行前请检查原文列，排除空值和纯空白行。
- **字段校验。** 部分缺字段或超出评分范围的回复可能写入结果并被缓存。请依据任务配置核查字段、允许的缺失值和评分范围，再使用统计结果。

默认开启断点续跑。模型、输入文件或任务配置变化会生成不同的运行目录。`results.csv` 保存合并结果，`run_manifest.json` 记录运行规格和校验值，任务子目录保存中间结果和批次回复。运行输出可能包含输入原文。

## 离线测试与许可

在安装完成的虚拟环境中执行 `.venv/bin/python -m unittest discover -s tests`。测试使用模拟模型回复。项目采用 Apache License 2.0。[许可证](LICENSE) · [归属说明](NOTICE)
