"""CSV pipeline running official GABRIEL rate/classify/extract via CodexDispatcher."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

import pandas as pd

from .dispatcher import _write_csv_atomic


ResponseDispatcher = Callable[..., Awaitable[pd.DataFrame]]
_SUPPORTED_TASKS = ("rate", "classify", "extract")


@dataclass(frozen=True)
class PipelineSettings:
    input_path: Path
    output_dir: Path
    config_path: Path
    text_column: str
    id_column: str
    keep_columns: tuple[str, ...]
    tasks: tuple[str, ...]
    row_limit: int
    model: str
    resume: bool = True


@dataclass(frozen=True)
class PipelineResult:
    results_path: Path
    row_count: int
    columns: tuple[str, ...]


def _load_task_config(path: Path, tasks: tuple[str, ...]) -> dict[str, Any]:
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Task config is not valid JSON: {path}: {exc}") from exc
    if not isinstance(config, dict):
        raise ValueError("Task config must be a JSON object.")

    unknown = sorted(set(tasks) - set(_SUPPORTED_TASKS))
    if unknown:
        raise ValueError(f"Unsupported task(s): {unknown}. Supported tasks: {_SUPPORTED_TASKS}")
    for task in tasks:
        section = config.get(task)
        if not isinstance(section, dict):
            raise ValueError(f"Task config is missing object section: {task}")
        field_name = {"rate": "attributes", "classify": "labels", "extract": "fields"}[task]
        values = section.get(field_name)
        if not isinstance(values, dict) or not values:
            raise ValueError(f"Task {task} requires a non-empty {field_name} mapping.")
        if not all(isinstance(key, str) and isinstance(value, str) for key, value in values.items()):
            raise ValueError(f"Task {task}.{field_name} must map strings to strings.")
        if task == "rate" and "missing_values" in section:
            missing_values = section["missing_values"]
            if not isinstance(missing_values, list) or not all(
                isinstance(item, (int, float)) and not isinstance(item, bool)
                for item in missing_values
            ):
                raise ValueError("Task rate.missing_values must be a list of numbers.")
    return config


def _unique_temp_column(frame: pd.DataFrame, prefix: str = "_gabriel_classify_text") -> str:
    candidate = prefix
    suffix = 1
    while candidate in frame.columns:
        candidate = f"{prefix}_{suffix}"
        suffix += 1
    return candidate


def _merge_columns(
    base: pd.DataFrame,
    source: pd.DataFrame,
    *,
    id_column: str,
    columns: list[str],
    expected_ids: set[str],
    task_name: str,
) -> pd.DataFrame:
    if id_column not in source.columns:
        raise RuntimeError(f"{task_name} output is missing identifier column {id_column}.")
    if source[id_column].isna().any() or source[id_column].duplicated().any():
        extra = (
            " Multiple extracted entities per row are not supported in flat CSV output."
            if task_name == "extract"
            else ""
        )
        raise RuntimeError(
            f"{task_name} output must contain exactly one row per {id_column}.{extra}"
        )
    missing_columns = [column for column in columns if column not in source.columns]
    if missing_columns:
        raise RuntimeError(f"{task_name} output is missing columns: {missing_columns}")
    collisions = [column for column in columns if column in base.columns]
    if collisions:
        raise RuntimeError(f"{task_name} output columns collide with existing columns: {collisions}")

    source_ids = set(source[id_column].astype(str))
    missing_ids = sorted(expected_ids - source_ids)
    if missing_ids:
        raise RuntimeError(f"{task_name} output is missing identifier(s): {missing_ids[:5]}")

    subset = source[[id_column, *columns]].copy()
    subset[id_column] = subset[id_column].astype(str)
    return base.merge(
        subset,
        on=id_column,
        how="left",
        validate="one_to_one",
    )


async def run_pipeline(
    settings: PipelineSettings, dispatcher: ResponseDispatcher
) -> PipelineResult:
    """Run rate/classify/extract through official GABRIEL and a custom dispatcher."""

    import gabriel

    if settings.row_limit < 0:
        raise ValueError("row_limit must be 0 (all rows) or a positive integer.")
    if not settings.input_path.exists():
        raise FileNotFoundError(settings.input_path)
    if not settings.config_path.exists():
        raise FileNotFoundError(settings.config_path)

    config = _load_task_config(settings.config_path, settings.tasks)
    source = pd.read_csv(settings.input_path, dtype={settings.id_column: str})
    required = {settings.id_column, settings.text_column, *settings.keep_columns}
    missing = sorted(required - set(source.columns))
    if missing:
        raise ValueError(f"Input CSV is missing required columns: {missing}")
    if settings.row_limit:
        source = source.head(settings.row_limit)
    selected_columns = list(
        dict.fromkeys([settings.id_column, *settings.keep_columns, settings.text_column])
    )
    source = source[selected_columns].copy()
    if (
        source[settings.id_column].isna().any()
        or source[settings.id_column].astype(str).str.strip().eq("").any()
    ):
        raise ValueError(f"Input {settings.id_column} contains missing or blank values.")
    if source[settings.id_column].duplicated().any():
        raise ValueError(f"Input {settings.id_column} contains duplicate values.")

    non_empty_mask = (
        source[settings.text_column].notna()
        & source[settings.text_column].astype(str).str.strip().ne("")
    )
    active_source = source.loc[non_empty_mask].copy()
    expected_ids = set(active_source[settings.id_column])

    settings.output_dir.mkdir(parents=True, exist_ok=True)
    result = source.copy()
    if active_source.empty:
        for task_name, field_key in (
            ("rate", "attributes"),
            ("classify", "labels"),
            ("extract", "fields"),
        ):
            if task_name in settings.tasks:
                for column in config[task_name][field_key]:
                    if column not in result.columns:
                        result[column] = pd.NA
        results_path = settings.output_dir / "results.csv"
        _write_csv_atomic(result, results_path)
        return PipelineResult(
            results_path=results_path,
            row_count=len(result),
            columns=tuple(result.columns),
        )

    common = {
        "model": settings.model,
        "n_runs": 1,
        "reset_files": not settings.resume,
        "modality": "text",
        "get_all_responses_fn": dispatcher,
    }

    if "rate" in settings.tasks:
        rate_config = config["rate"]
        rate_output = await gabriel.rate(
            active_source,
            column_name=settings.text_column,
            attributes=rate_config["attributes"],
            rating_scale=rate_config.get("rating_scale"),
            additional_instructions=rate_config.get("additional_instructions"),
            save_dir=str(settings.output_dir / "rate"),
            **common,
        )
        rate_columns = list(rate_config["attributes"])
        result = _merge_columns(
            result,
            rate_output,
            id_column=settings.id_column,
            columns=rate_columns,
            expected_ids=expected_ids,
            task_name="rate",
        )
        missing_values = rate_config.get("missing_values")
        for column in rate_columns:
            series = pd.to_numeric(result[column], errors="coerce")
            if missing_values:
                series = series.mask(series.isin(missing_values))
            result[column] = series

    if "classify" in settings.tasks:
        classify_config = config["classify"]
        classify_col = _unique_temp_column(active_source)
        classify_input = active_source.copy()
        classify_input[classify_col] = [
            " ".join(str(value).split())
            for value in classify_input[settings.text_column].tolist()
        ]
        classify_output = await gabriel.classify(
            classify_input,
            column_name=classify_col,
            labels=classify_config["labels"],
            additional_instructions=classify_config.get("additional_instructions"),
            save_dir=str(settings.output_dir / "classify"),
            **common,
        )
        result = _merge_columns(
            result,
            classify_output,
            id_column=settings.id_column,
            columns=list(classify_config["labels"]),
            expected_ids=expected_ids,
            task_name="classify",
        )

    if "extract" in settings.tasks:
        extract_config = config["extract"]
        extract_output = await gabriel.extract(
            active_source,
            column_name=settings.text_column,
            attributes=extract_config["fields"],
            additional_instructions=extract_config.get("additional_instructions"),
            save_dir=str(settings.output_dir / "extract"),
            **common,
        )
        extract_columns = list(extract_config["fields"])
        if (
            "entity_name" in extract_output.columns
            and "entity_name" not in extract_columns
            and "entity_name" not in result.columns
        ):
            extract_columns.insert(0, "entity_name")
        result = _merge_columns(
            result,
            extract_output,
            id_column=settings.id_column,
            columns=extract_columns,
            expected_ids=expected_ids,
            task_name="extract",
        )

    if len(result) != len(source) or result[settings.id_column].duplicated().any():
        raise RuntimeError("Pipeline changed the source row identity or row count.")
    results_path = settings.output_dir / "results.csv"
    _write_csv_atomic(result, results_path)
    return PipelineResult(
        results_path=results_path,
        row_count=len(result),
        columns=tuple(result.columns),
    )
