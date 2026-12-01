"""Current OTC-hearing-aid pipeline on official GABRIEL 1.1.9 APIs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

import pandas as pd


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


def _write_csv_atomic(frame: pd.DataFrame, path: Path) -> None:
    """Write a CSV without exposing a partially written final result."""

    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        frame.to_csv(temporary, index=False)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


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
    return config


def _merge_columns(
    base: pd.DataFrame,
    source: pd.DataFrame,
    *,
    id_column: str,
    columns: list[str],
    task_name: str,
) -> pd.DataFrame:
    if id_column not in source.columns:
        raise RuntimeError(f"{task_name} output is missing identifier column {id_column}.")
    if source[id_column].isna().any() or source[id_column].duplicated().any():
        raise RuntimeError(
            f"{task_name} output must contain exactly one row per {id_column}."
        )
    missing_columns = [column for column in columns if column not in source.columns]
    if missing_columns:
        raise RuntimeError(f"{task_name} output is missing columns: {missing_columns}")
    merged = base.merge(
        source[[id_column, *columns]],
        on=id_column,
        how="left",
        validate="one_to_one",
    )
    if merged[columns].isna().all(axis=1).any():
        missing_ids = merged.loc[merged[columns].isna().all(axis=1), id_column].head(5).tolist()
        raise RuntimeError(f"{task_name} output is missing identifier(s): {missing_ids}")
    return merged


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
    source = pd.read_csv(settings.input_path)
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
    if source[settings.id_column].isna().any():
        raise ValueError(f"Input {settings.id_column} contains missing values.")
    if source[settings.id_column].duplicated().any():
        raise ValueError(f"Input {settings.id_column} contains duplicate values.")
    source[settings.id_column] = source[settings.id_column].astype(str)

    settings.output_dir.mkdir(parents=True, exist_ok=True)
    result = source.copy()
    common = {
        "column_name": settings.text_column,
        "model": settings.model,
        "n_runs": 1,
        "reset_files": not settings.resume,
        "modality": "text",
        "get_all_responses_fn": dispatcher,
    }

    if "rate" in settings.tasks:
        rate_config = config["rate"]
        rate_output = await gabriel.rate(
            source,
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
            task_name="rate",
        )
        for column in rate_columns:
            result[column] = pd.to_numeric(result[column], errors="coerce").mask(
                lambda values: values < 0
            )

    if "classify" in settings.tasks:
        classify_config = config["classify"]
        classify_output = await gabriel.classify(
            source,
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
            task_name="classify",
        )

    if "extract" in settings.tasks:
        extract_config = config["extract"]
        extract_output = await gabriel.extract(
            source,
            attributes=extract_config["fields"],
            additional_instructions=extract_config.get("additional_instructions"),
            save_dir=str(settings.output_dir / "extract"),
            **common,
        )
        extract_columns = list(extract_config["fields"])
        if "entity_name" in extract_output.columns:
            extract_columns.insert(0, "entity_name")
        result = _merge_columns(
            result,
            extract_output,
            id_column=settings.id_column,
            columns=extract_columns,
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
