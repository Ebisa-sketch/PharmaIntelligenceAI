"""Leak-free chronological train/validation/test partitioning for time-series datasets."""

from __future__ import annotations

from typing import Tuple
import pandas as pd


def chronological_split(
    df: pd.DataFrame,
    date_col: str,
    train_ratio: float = 0.7,
    val_ratio: float = 0.15,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Sorts ascending by date_col and partitions strictly by temporal order."""
    ordered = df.sort_values(date_col).reset_index(drop=True)
    n = len(ordered)
    train_end = int(n * train_ratio)
    val_end = int(n * (train_ratio + val_ratio))
    return ordered.iloc[:train_end].copy(), ordered.iloc[train_end:val_end].copy(), ordered.iloc[val_end:].copy()


def assert_no_temporal_leakage(train_df: pd.DataFrame, eval_df: pd.DataFrame, date_col: str) -> None:
    """Raises ValueError if any training timestamp post-dates an evaluation timestamp."""
    if train_df.empty or eval_df.empty:
        return
    max_train = pd.to_datetime(train_df[date_col]).max()
    min_eval = pd.to_datetime(eval_df[date_col]).min()
    if max_train > min_eval:
        raise ValueError(f"Temporal leakage detected: max train ({max_train}) > min eval ({min_eval})")
