# Codex GABRIEL

**English** · [简体中文](README.zh-CN.md)

Codex GABRIEL runs [OpenAI GABRIEL](https://github.com/openai/GABRIEL) using your ChatGPT-authenticated Codex CLI (`codex exec`) instead of an OpenAI developer API key. It provides:

1. **`CodexDispatcher`** — a drop-in `get_all_responses_fn` adapter you can pass to any text-based official GABRIEL function (`rate`, `classify`, `extract`, `deidentify`, `rank`, `codify`, `paraphrase`, `compare`, `bucket`, `poll`, `whatever`, etc.).
2. **`gabriel-codex` CLI** — a streamlined CSV runner for `rate`, `classify`, and `extract` with per-item checkpointing, automatic retries, and atomic output.

No OpenAI developer API key is required (and `OPENAI_*` API credentials are stripped from Codex subprocesses). You need an internet connection and a Codex-enabled ChatGPT account.

## Install

Requires Git, Python 3.11 or later, and the Codex CLI. Tested on macOS with Python 3.12 and `openai-gabriel >= 1.1.9`.

```bash
git clone https://github.com/pc9413/codex-gabriel.git
cd codex-gabriel
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

## Use with any GABRIEL text task (Python / Notebook)

Instantiate `CodexDispatcher()` (it reads your default model from `~/.codex/config.toml` and auto-detects the Codex CLI binary) and pass it as `get_all_responses_fn`:

```python
import asyncio
import pandas as pd
import gabriel
from gabriel_codex import CodexDispatcher

dispatcher = CodexDispatcher(
    model="gpt-6.2-astra",      # optional; defaults to ~/.codex/config.toml
    reasoning_effort="low",     # optional; speeds up classification/rating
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

`CodexDispatcher` disables `shell_tool`, `plugins`, and `apps` on `codex exec`, validates structured JSON outputs, and checkpoints completed identifiers in `<save_stem>_codex_raw/checkpoint.jsonl` so interrupted runs resume cleanly even when GABRIEL shuffles attribute order or you adjust `--chunk-size`.

## Try the CLI with one synthetic review

Verify your Codex CLI, ChatGPT login, model resolution, and GABRIEL installation:

```bash
.venv/bin/gabriel-codex doctor
```

If you have multiple Codex CLIs installed (for example, an older Homebrew CLI on `PATH` and a newer ChatGPT desktop CLI), pass `--codex-bin`:

```bash
codex_bin="/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
.venv/bin/gabriel-codex doctor --codex-bin "$codex_bin" --model gpt-6.2-astra
```

Run the synthetic review example ([Sample input](examples/reviews.csv) · [Task configuration](configs/otc_hearing_aids.json) · [Validation record](VALIDATION.md)):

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

Results are written directly to `outputs/demo/results.csv` (1 row, 27 columns for the example config) alongside `outputs/demo/run_manifest.json` and task checkpoints.

## Run the CLI on your own CSV

Point `--input` to your CSV and `--output` to your destination directory:

- `--id-column` (default `review_id`): read as string (`dtype=str`), preserving leading zeros such as `00123`.
- `--text-column` (default `full_text`): empty or whitespace-only rows are skipped cleanly and left as `NA` rather than sent to the model.
- `--keep-columns` (default empty): comma-separated extra columns to carry through to `results.csv` (pass `""` for none).
- `--tasks` (default `rate,classify,extract`): subset of `rate`, `classify`, `extract`.
- `--reasoning-effort`: optional reasoning effort override (e.g. `low`, `medium`, `high`).
- `--row-limit`: `0` processes all rows.
- `rate.missing_values` (in task JSON config): optional list of numeric sentinel values (e.g. `[-1]`) to convert to `NA`. Negative scores without `missing_values` are preserved as-is.
- `--resume` / `--no-resume`: resumes completed items from `checkpoint.jsonl` by default (guards against reusing an output directory with a different task config unless `--no-resume` is passed).

## Scope and limitations

`CodexDispatcher` supports **text-based GABRIEL tasks with `n=1`**. Requests with `prompt_images`, `prompt_audio`, `prompt_pdfs`, `web_search=True`, custom `tools`, or `n != 1` raise `NotImplementedError`. GABRIEL workflows that require embeddings (such as `seed`/`discover` deduplication with embeddings) are outside the scope of Codex CLI dispatch.

## Offline tests and license

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Licensed under the Apache License 2.0. [License](LICENSE) · [Attribution](NOTICE)
