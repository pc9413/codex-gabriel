# Codex GABRIEL validation record

**English** · [简体中文](VALIDATION.zh-CN.md)

## 2026-12-02 · v1.1.0 Refactor & Universal GABRIEL Verification

Following the v1.1.0 cleanup (removing strict provenance/commit locks, enabling zero-arg `CodexDispatcher()`, adding `--disable shell_tool` and `--reasoning-effort`, switching to per-identifier `checkpoint.jsonl` resume, and fixing CSV ID/blank-text/whitespace-dedup/negative-score/all-NA extract bugs), the runner was verified against PyPI `openai-gabriel 1.1.9` and desktop Codex CLI `0.171.0-alpha.13.2` (`--model gpt-6.2-astra`, `--reasoning-effort low`):

- **Offline suite**: All **27 `unittest` tests** passed in 0.602s (covering environment resolution, `CodexDispatcher`, GABRIEL `rate` & `whatever` integration, pipeline edge cases, manifest locking, and CLI parsing).
- **`doctor` command**: Verified `status: ok`, ChatGPT login, `codex-cli 0.171.0-alpha.13.2`, and `openai-gabriel 1.1.9`.
- **Live CLI E2E (`examples/reviews.csv`)**: `rate`, `classify`, and `extract` completed directly into the target output directory, producing `results.csv` (`1` row × `27` columns, `review_id="demo-1"`, `-1` sentinels masked to `NaN` via `missing_values`, `status="completed"` in `run_manifest.json`).
- **Live concurrent multi-row batch E2E (`chunk_size=2, workers=2`)**: Verified a 5-row synthetic CSV containing leading-zero IDs (`00101`–`00105`), a whitespace-variant duplicate (`00103`), and a blank-text row (`00105`), producing `(5, 27)` `results.csv` with all leading-zero IDs preserved, `00103` classified identically to `00101`, `00105` skipped and left `NaN`, and all `checkpoint.jsonl` files cleanly written across concurrent workers.
- **Offline resume check**: Re-running both the single-row and 5-row CLI commands inside a network-disabled sandbox reused all `checkpoint.jsonl` caches with zero Codex API calls.
- **Live Python API check**: Verified `gabriel.deidentify` and `gabriel.whatever` end-to-end via `CodexDispatcher`.

---

Two rounds of testing preceded the initial `1.0.0` release. The December 1 run used one synthetic English review, which is included here. The July runs used research data in the original development workspace. The historical Git tags, submodule and run directories below refer to that workspace. [Synthetic review](examples/reviews.csv)

## 2026-12-01 · Synthetic review with GPT-6.2-Astra

The runner used the pinned GABRIEL 1.1.9 dependency and the desktop app’s Codex CLI `0.171.0-alpha.13.2`, signed in with ChatGPT. The operator selected that CLI with `--codex-bin` and passed `--model gpt-6.2-astra` to each batch. All three tasks (`rate`, `classify` and `extract`) succeeded on the first attempt. The final CSV contained one row and 27 columns and preserved the input ID. This single review tested the end-to-end workflow. Assessing annotation quality would require a larger sample.

On the same machine, the Homebrew CLI `0.149.1` on `PATH` passed `doctor`. Its first model request returned `model_not_in_accessible_catalog`. All 28 offline runner tests passed during this validation. [Run the example with the desktop CLI](README.md)

## 2026-07-15 · Validation in the original development workspace

The runner completed `rate`, `classify` and `extract` on over-the-counter (OTC) hearing aid reviews using official GABRIEL 1.1.9 and a ChatGPT login for Codex. The run used no OpenAI developer API key.

### Versions and environment

- The previous working baseline was commit `7b66f886f662ec8d68b06645dde6ebd254cd480f`, tagged `legacy-working-v1.1.8`. Its GABRIEL submodule was pinned to `559be86498ad61f7ea822fdb0ea80cfde1bd88c6` (v1.1.8).
- Both the new distribution and the installed source reported version `1.1.9`. The official source commit was `56b42e084d0599fcb7c7739b668d0f9f89877b0b`.
- The new runner used its own `.venv`, source directory and output directory. A file-by-file comparison confirmed that all tracked scripts, notebooks and submodule references from the previous version matched the baseline. The only change at the repository root was an update to Git ignore rules.

### Codex authentication and model requests

- The run used `codex-cli 0.144.1` with a `ChatGPT` login. The runner’s `doctor` command rejects API-key authentication.
- The operator explicitly selected `gpt-5.6-luna` on the command line. The runner passed that model name to each `codex exec` invocation.
- The runner removed OpenAI API key, base URL, organization and project environment variables before running GABRIEL and starting each Codex subprocess. Static inspection of the adapter found no OpenAI SDK imports or direct API hostnames.
- Inference took place online through the signed-in Codex account. This workflow used the account’s Codex allowance without a developer API key or developer API billing.

### Automated tests

All **28 `unittest` tests passed**. They covered the following behavior.

- Model selection, explicit model arguments and cache invalidation when the model changes
- ChatGPT login checks and isolation of API environment variables
- Integration with the three supported GABRIEL 1.1.9 tasks
- Batching, concurrency, bounded retries and subprocess cancellation
- Output schema, ID integrity and JSON validation
- Validation of cache keys, metadata types, model and Codex identity, and response SHA-256 checksums
- Recomputing corrupt checkpoints
- Locking concurrent runs with the same fingerprint and writing the final CSV atomically
- Preserving a previous successful result after a failed resume when its SHA-256 checksum still matches

### Live run on 10 rows

All three tasks completed. The result contained 10 rows, 27 columns and 10 unique IDs. Resuming with the same settings took about 2.3 seconds. Each of the three batches recorded `cache_hits=1`, and each response file’s checksum matched its metadata.

| Record | Value |
| --- | --- |
| Historical run directory | `final_validation_outputs/first10/run_ee2bd23f11d9aefa/` |
| Run fingerprint | `ee2bd23f11d9aefa58d78458a38b93e8f50dfbfb8a07e1537a78851f46340ad1` |
| Adapter source SHA-256 | `0de760a43530484f7297f26385bf9b62d6760699ef79f1002aea547f8dc8ed4b` |
| Result CSV SHA-256 | `15559c135b790a4a0f77623cdb528687ee5a4af09b7a72dece018141f489991c` |

### Live run on 100 rows and comparison with the baseline

The result contained 100 rows and 27 columns. Column names, column order, ID order, source text and original star ratings all matched the previous version’s results for the first 100 reviews. The run used 30 batches in 30 distinct Codex threads. Of these, 29 succeeded on the first attempt and one succeeded on the second attempt through an automatic retry.

| Output | Comparison with the previous version |
| --- | --- |
| Eight rating fields | All nonmissing ratings fell within 0–100. Across the eight fields, mean absolute differences ranged from 3.01 to 6.91 points, using only pairs with ratings in both versions. |
| Ten classification fields | All values were valid booleans. Per-field agreement ranged from 91% to 100%. |
| Six extraction and entity fields | All four fields with a fixed list of allowed values used valid values. Per-field agreement across all six fields ranged from 78% to 100%. |

Exact agreement on every annotation was not an acceptance criterion. The observed differences were consistent with a model change and variation between inference runs. These 100 rows showed no structural, range, ID alignment or parsing errors.

Resuming with the same settings took about 3.0 seconds. All 30 checkpoints recorded `cache_hits=1` and passed response SHA-256 checks. The final CSV had the same checksum.

| Record | Value |
| --- | --- |
| Historical run directory | `final_validation_outputs/first100/run_1b808002340f9b57/` |
| Run fingerprint | `1b808002340f9b575e1e4f7718ed19c9d55a913d81baa7c1a892ac4ffb7f7959` |
| Result CSV SHA-256 | `58969fd38424a92fd770035cc105c9f929d31216cf40ea1d96604836c11dde2b` |

### Validation artifacts and scope

The original development workspace retained the final 10-row and 100-row outputs for verification. Git ignore rules excluded those files from the source commit. The workspace also retained the smoke-test files and outputs that predated the baseline. Cleanup removed failed smoke-test directories from this development cycle, obsolete validation directories, raw schemas generated at the repository root, `__pycache__` directories and editable-install metadata.

The live runs covered macOS (POSIX) with Python 3.12. Windows remains unverified. The validated tasks were `rate`, `classify` and `extract`. Other GABRIEL tasks, including those requiring embeddings, were outside the scope of these tests.
