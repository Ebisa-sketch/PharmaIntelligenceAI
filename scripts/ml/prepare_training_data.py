"""
Feature Engineering Pipeline for PharmaIntelligence AI.

Transforms:
1. Real-world Community Pharmacy ATC daily sales (data/external/pharma_sales/salesdaily.csv)
   into chronological forecasting features -> data/processed/forecasting_features.csv
2. Ethiopian facility transaction ledgers (data/raw/ + data/synthetic/sample_data/)
   into monthly facility-medicine stockout risk features ->
   data/interim/ethiopian_facility_monthly.csv & data/processed/stockout_features.csv
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

ATC_COLUMNS: List[str] = ["M01AB", "M01AE", "N02BA", "N02BE", "N05B", "N05C", "R03", "R06"]

FORECAST_FEATURE_COLUMNS: List[str] = [
    "lag_1d",
    "lag_7d",
    "lag_14d",
    "rolling_7d_mean",
    "rolling_30d_mean",
    "day_of_week",
    "month",
    "category_id",
]

STOCKOUT_FEATURE_COLUMNS: List[str] = [
    "dsr_lead_ratio",
    "safety_buffer_ratio",
    "dsr_days",
    "p90_mean_ratio",
    "demand_cv",
    "hist_stockout_rate",
]

_STOCKOUT_NOTE_RE = re.compile(r"demand=([\d.]+),\s*stockout_days=(\d+)")
_LEADTIME_NOTE_RE = re.compile(r"lead time\s*(\d+)\s*days", re.IGNORECASE)
_PER_FACILITY_FILENAME_RE = re.compile(r"^transactions_(ETH_[A-Z0-9]+(?:_[A-Z0-9]+)+)$", re.IGNORECASE)

REQUIRED_TRANSACTION_COLUMNS: Tuple[str, ...] = (
    "facility_code",
    "medicine_code",
    "transaction_type",
    "quantity",
    "transaction_date",
)
OPTIONAL_TRANSACTION_COLUMNS: Tuple[str, ...] = (
    "batch_number",
    "reference_number",
    "notes",
)
CANONICAL_TRANSACTION_COLUMNS: List[str] = list(REQUIRED_TRANSACTION_COLUMNS) + list(
    OPTIONAL_TRANSACTION_COLUMNS
)
TRANSACTION_DEDUP_COLUMNS: List[str] = [
    "facility_code",
    "medicine_code",
    "transaction_type",
    "quantity",
    "transaction_date",
    "batch_number",
    "reference_number",
]
TRANSACTION_COLUMN_ALIASES: Dict[str, str] = {
    "facilitycode": "facility_code",
    "medicinecode": "medicine_code",
    "transactiontype": "transaction_type",
    "transactiondate": "transaction_date",
    "reference_document": "reference_number",
}


def build_forecasting_features(
    salesdaily_path: Path,
    output_path: Path,
) -> pd.DataFrame:
    """Builds strict causal lag & rolling demand features sorted chronologically."""
    df = pd.read_csv(salesdaily_path)
    df["datum"] = pd.to_datetime(df["datum"])
    df = df.sort_values("datum").reset_index(drop=True)

    frames: List[pd.DataFrame] = []
    for cat_idx, col in enumerate(ATC_COLUMNS):
        if col not in df.columns:
            continue
        series = pd.to_numeric(df[col], errors="coerce").fillna(0.0).clip(lower=0.0)
        # Predict 7-day forward replenishment demand strictly from causal pre-t lags
        forward_7d_demand = series.shift(-6).rolling(window=7).sum()
        cat_df = pd.DataFrame(
            {
                "date": df["datum"],
                "atc_category": col,
                "category_id": cat_idx,
                "day_of_week": df["datum"].dt.dayofweek,
                "month": df["datum"].dt.month,
                "lag_1d": series.shift(1),
                "lag_7d": series.shift(7),
                "lag_14d": series.shift(14),
                "rolling_7d_mean": series.shift(1).rolling(window=7, min_periods=3).mean(),
                "rolling_30d_mean": series.shift(1).rolling(window=30, min_periods=7).mean(),
                "target_demand": forward_7d_demand,
            }
        )
        cat_df = cat_df.dropna().reset_index(drop=True)
        frames.append(cat_df)

    if not frames:
        raise ValueError(f"No ATC demand columns found in {salesdaily_path}")

    combined = pd.concat(frames, ignore_index=True)
    combined = combined.sort_values(["date", "category_id"]).reset_index(drop=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    combined.to_csv(output_path, index=False)
    print(f"[✓] Built forecasting_features.csv: {len(combined)} rows ({output_path})")
    return combined


def _normalize_column_name(col: object) -> str:
    cleaned = re.sub(r"[\s\-]+", "_", str(col).strip().lower())
    return TRANSACTION_COLUMN_ALIASES.get(cleaned, cleaned)


def _extract_facility_code_from_path(source_path: Path | None) -> str | None:
    """
    Derives facility_code only from verified per-facility synthetic export filenames
    matching 'transactions_ETH_<PARTS>.csv' (e.g., transactions_ETH_AA_TASH_01.csv -> ETH-AA-TASH-01).
    """
    if source_path is None:
        return None
    match = _PER_FACILITY_FILENAME_RE.match(source_path.stem)
    if not match:
        return None
    return match.group(1).upper().replace("_", "-")


def _empty_transaction_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=CANONICAL_TRANSACTION_COLUMNS)


def normalize_transaction_frame(
    df: pd.DataFrame,
    source_name: str = "<dataframe>",
    source_path: Path | None = None,
) -> pd.DataFrame:
    """
    Validates and normalizes a single transaction dataset into the canonical schema
    before concatenation. Raises ValueError when required identifiers/fields are missing.
    """
    if df is None:
        raise ValueError(f"Transaction dataset '{source_name}' is None.")

    normalized = df.copy()
    normalized.columns = [_normalize_column_name(c) for c in normalized.columns]

    if normalized.empty:
        return _empty_transaction_frame()

    if "facility_code" not in normalized.columns:
        derived_code = _extract_facility_code_from_path(source_path)
        if derived_code is None:
            raise ValueError(
                f"Missing required column 'facility_code' in transaction dataset '{source_name}'. "
                f"Columns found: {list(normalized.columns)}"
            )
        normalized["facility_code"] = derived_code

    missing_required = [c for c in REQUIRED_TRANSACTION_COLUMNS if c not in normalized.columns]
    if missing_required:
        raise ValueError(
            f"Transaction dataset '{source_name}' is missing required columns {missing_required}. "
            f"Columns found: {list(normalized.columns)}"
        )

    # Validate non-empty required identifier columns
    for col in ("facility_code", "medicine_code", "transaction_type"):
        series = normalized[col]
        invalid_mask = series.isna() | (series.astype(str).str.strip() == "")
        if invalid_mask.any():
            raise ValueError(
                f"Transaction dataset '{source_name}' contains {int(invalid_mask.sum())} row(s) "
                f"with missing or blank required field '{col}'."
            )
        normalized[col] = series.astype(str).str.strip()

    normalized["facility_code"] = normalized["facility_code"].str.upper()
    normalized["transaction_type"] = normalized["transaction_type"].str.upper()
    normalized["quantity"] = pd.to_numeric(normalized["quantity"], errors="raise")
    if normalized["quantity"].isna().any():
        raise ValueError(
            f"Transaction dataset '{source_name}' contains missing values in required field 'quantity'."
        )
    normalized["transaction_date"] = pd.to_datetime(normalized["transaction_date"], errors="raise")
    if normalized["transaction_date"].isna().any():
        raise ValueError(
            f"Transaction dataset '{source_name}' contains missing values in required field 'transaction_date'."
        )

    for opt_col in OPTIONAL_TRANSACTION_COLUMNS:
        if opt_col not in normalized.columns:
            normalized[opt_col] = ""
        else:
            normalized[opt_col] = normalized[opt_col].fillna("").astype(str).str.strip()

    return normalized[CANONICAL_TRANSACTION_COLUMNS].copy()


def _load_all_ethiopian_transactions(raw_dir: Path, synthetic_dir: Path) -> pd.DataFrame:
    tx_frames: List[pd.DataFrame] = []
    sample_tx = raw_dir / "sample_transactions.csv"
    if sample_tx.exists():
        tx_frames.append(
            normalize_transaction_frame(
                pd.read_csv(sample_tx),
                source_name=str(sample_tx),
                source_path=sample_tx,
            )
        )
    for path in sorted(synthetic_dir.glob("transactions_*.csv")):
        tx_frames.append(
            normalize_transaction_frame(
                pd.read_csv(path),
                source_name=str(path),
                source_path=path,
            )
        )

    if not tx_frames:
        # Clean CI checkouts exclude gitignored raw/synthetic CSVs; synthesize deterministic baseline transactions.
        from data.synthetic.generators.synthetic_generator import SyntheticDataGenerator

        generator = SyntheticDataGenerator(num_facilities=8, num_months=36, anomaly_rate=0.03, seed=42)
        dataset = generator.generate_full_dataset()
        tx_records = dataset.get("transactions", [])
        if not tx_records:
            raise FileNotFoundError("No Ethiopian transaction CSVs found in data/raw or data/synthetic/sample_data.")
        tx_frames.append(
            normalize_transaction_frame(
                pd.DataFrame(tx_records),
                source_name="SyntheticDataGenerator",
            )
        )

    non_empty_frames = [frame for frame in tx_frames if not frame.empty]
    if not non_empty_frames:
        return _empty_transaction_frame()

    combined = pd.concat(non_empty_frames, ignore_index=True)
    combined = combined.drop_duplicates(subset=TRANSACTION_DEDUP_COLUMNS)
    return combined.sort_values(
        ["facility_code", "medicine_code", "transaction_date", "transaction_type", "batch_number", "reference_number"]
    ).reset_index(drop=True)


def _extract_stockout_days(note: object) -> float:
    if not isinstance(note, str):
        return 0.0
    m = _STOCKOUT_NOTE_RE.search(note)
    return float(m.group(2)) if m else 0.0


def _extract_lead_time(note: object) -> float | None:
    if not isinstance(note, str):
        return None
    m = _LEADTIME_NOTE_RE.search(note)
    return float(m.group(1)) if m else None


def build_stockout_features(
    raw_dir: Path,
    synthetic_dir: Path,
    interim_path: Path,
    output_path: Path,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Reconstructs facility-medicine stock trajectories and computes StockoutRiskClassifier features."""
    tx_df = _load_all_ethiopian_transactions(raw_dir, synthetic_dir)
    med_meta: Dict[str, Dict[str, float]] = {}
    medicines_master = raw_dir / "medicines_master.csv"
    if medicines_master.exists():
        meds_df = pd.read_csv(medicines_master)
        for _, row in meds_df.iterrows():
            med_meta[str(row["code"])] = {
                "minimum_stock_level": float(row.get("minimum_stock_level", 100.0)),
                "lead_time_days": float(row.get("lead_time_days", 30.0)),
            }
    else:
        from data.synthetic.generators.synthetic_generator import MEDICINE_TEMPLATES

        for item in MEDICINE_TEMPLATES:
            med_meta[str(item["code"])] = {
                "minimum_stock_level": float(item.get("base_monthly_demand", 200.0)) * 0.5,
                "lead_time_days": 30.0,
            }

    interim_rows: List[Dict[str, object]] = []
    feature_rows: List[Dict[str, object]] = []

    for (fac_code, med_code), grp in tx_df.groupby(["facility_code", "medicine_code"]):
        grp = grp.sort_values("transaction_date").reset_index(drop=True)
        meta = med_meta.get(str(med_code), {"minimum_stock_level": 100.0, "lead_time_days": 30.0})
        safety_stock = max(1.0, meta["minimum_stock_level"])
        running_lead_time = max(1.0, meta["lead_time_days"])
        running_stock = safety_stock * 0.8

        demand_history: List[float] = []
        stockout_history: List[int] = []
        group_snapshots: List[Dict[str, object]] = []

        for _, tx in grp.iterrows():
            tx_type = str(tx["transaction_type"]).upper()
            qty = max(0.0, float(tx["quantity"]))
            note = tx.get("notes", "")

            if tx_type in {"RECEIPT", "TRANSFER_IN", "ADJUSTMENT_POSITIVE"}:
                running_stock += qty
                parsed_lt = _extract_lead_time(note)
                if parsed_lt is not None and parsed_lt > 0:
                    running_lead_time = parsed_lt
                continue

            if tx_type in {"DISPENSATION", "ISSUE", "TRANSFER_OUT", "WASTAGE", "EXPIRY", "ADJUSTMENT_NEGATIVE"}:
                pre_tx_stock = running_stock
                running_stock = max(0.0, running_stock - qty)
                stockout_days = _extract_stockout_days(note)
                demand_history.append(qty)
                hist_len = len(demand_history)

                rolling_mean_monthly = float(np.mean(demand_history[-6:]))
                rolling_std_monthly = (
                    float(np.std(demand_history[-6:])) if len(demand_history[-6:]) > 1 else rolling_mean_monthly * 0.25
                )
                daily_rate = max(0.05, rolling_mean_monthly / 30.0)
                dsr = running_stock / daily_rate
                dsr_lead_ratio = dsr / max(1.0, running_lead_time)
                safety_buffer_ratio = (running_stock - safety_stock) / safety_stock
                p90_est = rolling_mean_monthly + 1.28 * rolling_std_monthly
                p90_mean_ratio = p90_est / max(1.0, rolling_mean_monthly)
                demand_cv = rolling_std_monthly / max(1.0, rolling_mean_monthly)
                hist_stockout_rate = (
                    sum(stockout_history[-12:]) / min(12, len(stockout_history))
                    if stockout_history
                    else 0.0
                )

                # Record current-period stockout event strictly AFTER computing pre-outcome features
                current_stockout_event = int(stockout_days > 0 or running_stock <= 0.0)
                stockout_history.append(1 if stockout_days > 0 else 0)

                if hist_len >= 2:
                    tx_date = pd.Timestamp(tx["transaction_date"]).strftime("%Y-%m-%d")
                    group_snapshots.append(
                        {
                            "interim": {
                                "transaction_date": tx_date,
                                "facility_code": fac_code,
                                "medicine_code": med_code,
                                "pre_tx_stock": round(pre_tx_stock, 2),
                                "post_tx_stock": round(running_stock, 2),
                                "dispensed_qty": round(qty, 2),
                                "lead_time_days": round(running_lead_time, 1),
                                "stockout_days": int(stockout_days),
                            },
                            "features": {
                                "transaction_date": tx_date,
                                "facility_code": fac_code,
                                "medicine_code": med_code,
                                "dsr_lead_ratio": round(dsr_lead_ratio, 4),
                                "safety_buffer_ratio": round(safety_buffer_ratio, 4),
                                "dsr_days": round(dsr, 2),
                                "p90_mean_ratio": round(p90_mean_ratio, 4),
                                "demand_cv": round(demand_cv, 4),
                                "hist_stockout_rate": round(hist_stockout_rate, 4),
                            },
                            "current_stockout_event": current_stockout_event,
                            "post_tx_stock": running_stock,
                        }
                    )

        # Pair features at period t with FUTURE stockout outcome at period t+1 (eliminates same-step target leakage)
        for idx in range(len(group_snapshots) - 1):
            snap = group_snapshots[idx]
            next_snap = group_snapshots[idx + 1]
            future_stockout = int(
                bool(next_snap["current_stockout_event"])
                or float(next_snap["post_tx_stock"]) <= safety_stock
            )
            interim_rows.append(snap["interim"])  # type: ignore[arg-type]
            feat_row = dict(snap["features"])  # type: ignore[arg-type]
            feat_row["is_stockout"] = future_stockout
            feature_rows.append(feat_row)

    if interim_rows:
        interim_df = pd.DataFrame(interim_rows).sort_values("transaction_date").reset_index(drop=True)
    else:
        interim_df = pd.DataFrame(
            columns=[
                "transaction_date",
                "facility_code",
                "medicine_code",
                "pre_tx_stock",
                "post_tx_stock",
                "dispensed_qty",
                "lead_time_days",
                "stockout_days",
            ]
        )
    if feature_rows:
        features_df = pd.DataFrame(feature_rows).sort_values("transaction_date").reset_index(drop=True)
    else:
        features_df = pd.DataFrame(
            columns=["transaction_date", "facility_code", "medicine_code", *STOCKOUT_FEATURE_COLUMNS, "is_stockout"]
        )

    interim_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    interim_df.to_csv(interim_path, index=False)
    features_df.to_csv(output_path, index=False)
    print(f"[✓] Built ethiopian_facility_monthly.csv: {len(interim_df)} rows ({interim_path})")
    print(f"[✓] Built stockout_features.csv: {len(features_df)} rows ({output_path})")
    return interim_df, features_df


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare interim & processed ML datasets.")
    parser.add_argument("--salesdaily", type=Path, default=Path("data/external/pharma_sales/salesdaily.csv"))
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--synthetic-dir", type=Path, default=Path("data/synthetic/sample_data"))
    parser.add_argument("--interim-dir", type=Path, default=Path("data/interim"))
    parser.add_argument("--processed-dir", type=Path, default=Path("data/processed"))
    args = parser.parse_args()

    build_forecasting_features(
        salesdaily_path=args.salesdaily,
        output_path=args.processed_dir / "forecasting_features.csv",
    )
    build_stockout_features(
        raw_dir=args.raw_dir,
        synthetic_dir=args.synthetic_dir,
        interim_path=args.interim_dir / "ethiopian_facility_monthly.csv",
        output_path=args.processed_dir / "stockout_features.csv",
    )


if __name__ == "__main__":
    main()
