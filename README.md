# Codex GABRIEL

**English** · [简体中文](README.zh-CN.md)

Codex GABRIEL scores, classifies, and extracts information from text in a CSV file using your ChatGPT login. GABRIEL builds the prompts for `rate`, `classify`, and `extract`. The runner sends each batch to the selected model through `codex exec` and joins the results back to the input rows by ID. You need an internet connection and a Codex-enabled account. No OpenAI developer API key is required.

pc9413 independently maintains this runner. Version `1.0.0` uses GABRIEL `1.1.9`, pinned to a specific upstream commit. [Upstream GABRIEL](https://github.com/openai/GABRIEL) · [Pinned source](https://github.com/openai/GABRIEL/tree/56b42e084d0599fcb7c7739b668d0f9f89877b0b)

## Install

You need Git, Python 3.11 or later, and the Codex CLI. The commands below were tested on macOS with Python 3.12.

```bash
git clone https://github.com/pc9413/codex-gabriel.git
cd codex-gabriel
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

## Try one synthetic review

Run the following commands from the repository root. If your desktop session sets `CODEX_APP_RUNTIME_CLI_PATH`, the first command selects the bundled CLI. Otherwise it uses `codex` from your `PATH`. You can also set `codex_bin` to the full path of your preferred Codex CLI.

```bash
codex_bin="${CODEX_APP_RUNTIME_CLI_PATH:-codex}"
model="gpt-6.2-astra"
"$codex_bin" login status
.venv/bin/gabriel-codex doctor --codex-bin "$codex_bin" --model "$model"
```

Look for `Logged in using ChatGPT`. If you need to sign in, run `"$codex_bin" login` and choose your ChatGPT account. The `doctor` command checks your login, model configuration, and GABRIEL version locally. The following `run` command sends live requests and uses your Codex allowance. Choose a model available to your account through the selected CLI.

```bash
.venv/bin/gabriel-codex run \
  --input examples/reviews.csv \
  --output outputs/demo \
  --config configs/otc_hearing_aids.json \
  --codex-bin "$codex_bin" --model "$model" \
  --row-limit 1 --chunk-size 1 --workers 1
```

The input contains one fictional hearing-aid review with ID `demo-1`. In the validation run, this configuration produced one row with 27 columns. On success, the CLI prints the paths to the results CSV and the run manifest. The manifest records the model name passed to each Codex batch. Only a live request confirms that the selected CLI and account can access that model. [Sample input](examples/reviews.csv) · [Task configuration](configs/otc_hearing_aids.json) · [Validation record](VALIDATION.md)

## Run on your own data

Point `--input` to your CSV. Use `--row-limit` to select a pilot sample (`0` processes all rows), `--chunk-size` to set the batch size, and `--workers` to set concurrency. By default, the runner reads IDs from `review_id`, analyzes `full_text`, and keeps the `rating` column. Use `--id-column`, `--text-column`, and `--keep-columns` to specify your own column names. Your input text is sent to the Codex service as part of the prompt.

Check these three things before using the results in an analysis.

- **IDs.** CSV type inference can strip leading zeros from numeric IDs. If those zeros matter, add a text prefix before importing the CSV and check that the output IDs match the inputs row by row.
- **Empty text.** A missing value can become the literal text `nan` and receive a score. Exclude missing or whitespace-only text before running the analysis.
- **Field completeness and score ranges.** A response with missing fields or an out-of-range score can reach the results file and be cached. Check required fields, allowed missing values, and score ranges against your task configuration before computing statistics.

The runner resumes from checkpoints by default. Changing the model, input file, or task configuration creates a separate run directory. Each directory contains the merged `results.csv` and a `run_manifest.json` with the run settings and file hashes. Task subdirectories hold intermediate results and batch responses. Outputs may contain the original input text.

## Offline tests and license

In the installed environment, run `.venv/bin/python -m unittest discover -s tests`. The tests use simulated model responses. Codex GABRIEL is licensed under the Apache License 2.0. [License](LICENSE) · [Attribution](NOTICE)
