"""Data, checks and knowledge – owner: Patricia.

Generic: NO topic-specific file names, column names or rules in here.
Interfaces: PROJECT_PROMPT.md section 5.3.
"""
from dataclasses import dataclass, field

import pandas as pd


@dataclass
class Dataset:
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)  # file name -> table
    texts: dict[str, str] = field(default_factory=dict)            # file name -> raw text


def load(data_dir: str) -> Dataset:
    """Load all CSV / JSON / TXT / MD files of a folder (UTF-8, keep raw strings – no type guessing yet)."""
    raise NotImplementedError


def profile(ds: Dataset) -> dict:
    """Per file: columns, types, row count, 3 sample rows, candidate id / date columns."""
    raise NotImplementedError


def run_checks(ds: Dataset, mission: dict) -> list[dict]:
    """Generic traps: duplicates, missing values, mixed date formats, spelling variants,
    orphan ids, PII (regex), prompt injection patterns.
    Each trap: {"type", "where", "description", "handling"}."""
    raise NotImplementedError


def items(ds: Dataset, mission: dict, task: dict) -> list[dict]:
    """Records to process for a task (from task 'items' config), or [task] if the task has no items.
    Each item has an "id"."""
    raise NotImplementedError


def context(ds: Dataset, mission: dict, item: dict) -> str:
    """Context for one item: small tables in full, big tables as profile, text files."""
    raise NotImplementedError


def compute(ds: Dataset, code: str) -> dict:
    """Run pandas code with tables available as dict `t`; code stores its output in `result`.
    Return {"result": ...} or {"error": "..."}. No imports, no file / network access, timeout."""
    raise NotImplementedError


def load_knowledge(mission: dict) -> str:
    """Approved entries from wiki/ as short text for the system prompt."""
    raise NotImplementedError


def save_proposals(run_id: str, proposals: list[dict]) -> None:
    """Write knowledge proposals of a run for human approval."""
    raise NotImplementedError
