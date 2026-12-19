from pathlib import Path
import pandas as pd
import pytest

from scripts.ml.prepare_training_data import (
    CANONICAL_TRANSACTION_COLUMNS,
    _load_all_ethiopian_transactions,
    normalize_transaction_frame,
)


def test_normalize_dataset_with_facility_code():
    df = pd.DataFrame(
        [
            {
                "facility_code": "ETH-AA-TASH-01",
                "medicine_code": "MED-AMOX-500",
                "transaction_type": "RECEIPT",
                "quantity": 100,
                "transaction_date": "2025-01-10",
                "batch_number": "B-001",
                "reference_number": "STV-01",
                "notes": "Restock",
            }
        ]
    )
    out = normalize_transaction_frame(df, source_name="with_code.csv")
    assert list(out.columns) == CANONICAL_TRANSACTION_COLUMNS
    assert len(out) == 1
    assert out.loc[0, "facility_code"] == "ETH-AA-TASH-01"
    assert out.loc[0, "transaction_type"] == "RECEIPT"


def test_normalize_legitimate_alias_and_verified_per_facility_filename():
    df_alias = pd.DataFrame(
        [
            {
                "FacilityCode": "eth-aa-sph-02",
                "medicine_code": "MED-AMOX-500",
                "transaction_type": "dispensation",
                "quantity": 25,
                "transaction_date": "2025-01-12",
                "reference_document": "DOC-99",
            }
        ]
    )
    out_alias = normalize_transaction_frame(df_alias, source_name="alias.csv")
    assert out_alias.loc[0, "facility_code"] == "ETH-AA-SPH-02"
    assert out_alias.loc[0, "reference_number"] == "DOC-99"

    # Per-facility synthetic export without facility_code column derives from verified filename pattern
    df_per_fac = pd.DataFrame(
        [
            {
                "medicine_code": "MED-AMOX-500",
                "transaction_type": "RECEIPT",
                "quantity": 50,
                "transaction_date": "2025-01-15",
            }
        ]
    )
    out_per_fac = normalize_transaction_frame(
        df_per_fac,
        source_name="transactions_ETH_AA_TASH_01.csv",
        source_path=Path("data/synthetic/sample_data/transactions_ETH_AA_TASH_01.csv"),
    )
    assert out_per_fac.loc[0, "facility_code"] == "ETH-AA-TASH-01"


def test_multiple_datasets_different_ordering_and_docker_without_raw_dir(tmp_path: Path):
    raw_dir = tmp_path / "raw"
    syn_dir = tmp_path / "synthetic"
    raw_dir.mkdir()
    syn_dir.mkdir()

    # Simulate Docker build: NO sample_transactions.csv in raw_dir
    df_a = pd.DataFrame(
        [
            {
                "transaction_date": "2025-02-01",
                "quantity": 40,
                "medicine_code": "MED-PARA-500",
                "transaction_type": "RECEIPT",
                "batch_number": "BA-1",
            }
        ]
    )
    df_b = pd.DataFrame(
        [
            {
                "medicine_code": "MED-PARA-500",
                "transaction_type": "RECEIPT",
                "transaction_date": "2025-02-01",
                "quantity": 40,
                "batch_number": "BA-1",
            }
        ]
    )
    df_a.to_csv(syn_dir / "transactions_ETH_AA_TASH_01.csv", index=False)
    df_b.to_csv(syn_dir / "transactions_ETH_OR_JUMC_03.csv", index=False)

    combined = _load_all_ethiopian_transactions(raw_dir, syn_dir)
    # Distinct facilities with otherwise identical transactions must BOTH be preserved
    assert len(combined) == 2
    assert set(combined["facility_code"]) == {"ETH-AA-TASH-01", "ETH-OR-JUMC-03"}


def test_deduplication_removes_exact_duplicates_but_preserves_distinct_batches(tmp_path: Path):
    raw_dir = tmp_path / "raw"
    syn_dir = tmp_path / "synthetic"
    raw_dir.mkdir()
    syn_dir.mkdir()

    pd.DataFrame(
        [
            {
                "facility_code": "ETH-AA-TASH-01",
                "medicine_code": "MED-AMOX-500",
                "transaction_type": "RECEIPT",
                "quantity": 100,
                "transaction_date": "2025-03-01",
                "batch_number": "B-1",
                "reference_number": "STV-1",
                "notes": "batch 1",
            },
            {
                "facility_code": "ETH-AA-TASH-01",
                "medicine_code": "MED-AMOX-500",
                "transaction_type": "RECEIPT",
                "quantity": 100,
                "transaction_date": "2025-03-01",
                "batch_number": "B-2",
                "reference_number": "STV-2",
                "notes": "batch 2",
            },
        ]
    ).to_csv(raw_dir / "sample_transactions.csv", index=False)

    # Duplicate row matching B-1 / STV-1 in synthetic file
    pd.DataFrame(
        [
            {
                "medicine_code": "MED-AMOX-500",
                "transaction_type": "RECEIPT",
                "quantity": 100,
                "transaction_date": "2025-03-01",
                "batch_number": "B-1",
                "reference_number": "STV-1",
                "notes": "batch 1 duplicate",
            }
        ]
    ).to_csv(syn_dir / "transactions_ETH_AA_TASH_01.csv", index=False)

    combined = _load_all_ethiopian_transactions(raw_dir, syn_dir)
    assert len(combined) == 2
    assert set(combined["batch_number"]) == {"B-1", "B-2"}


def test_missing_required_facility_identifier_raises_clear_error():
    df_missing = pd.DataFrame(
        [
            {
                "medicine_code": "MED-AMOX-500",
                "transaction_type": "RECEIPT",
                "quantity": 50,
                "transaction_date": "2025-01-15",
            }
        ]
    )
    with pytest.raises(ValueError, match="Missing required column 'facility_code'"):
        normalize_transaction_frame(
            df_missing,
            source_name="transactions_unknown.csv",
            source_path=Path("transactions_unknown.csv"),
        )


def test_empty_dataset_and_missing_optional_columns(tmp_path: Path):
    empty_df = normalize_transaction_frame(pd.DataFrame(), source_name="empty.csv")
    assert empty_df.empty
    assert list(empty_df.columns) == CANONICAL_TRANSACTION_COLUMNS

    df_no_opt = pd.DataFrame(
        [
            {
                "facility_code": "ETH-AA-TASH-01",
                "medicine_code": "MED-AMOX-500",
                "transaction_type": "DISPENSATION",
                "quantity": 12,
                "transaction_date": "2025-04-01",
            }
        ]
    )
    out = normalize_transaction_frame(df_no_opt, source_name="no_opt.csv")
    assert out.loc[0, "batch_number"] == ""
    assert out.loc[0, "reference_number"] == ""
    assert out.loc[0, "notes"] == ""

    raw_dir = tmp_path / "raw"
    syn_dir = tmp_path / "synthetic"
    raw_dir.mkdir()
    syn_dir.mkdir()
    pd.DataFrame(columns=["medicine_code", "transaction_type", "quantity", "transaction_date"]).to_csv(
        syn_dir / "transactions_ETH_AA_TASH_01.csv", index=False
    )
    loaded = _load_all_ethiopian_transactions(raw_dir, syn_dir)
    assert loaded.empty
    assert list(loaded.columns) == CANONICAL_TRANSACTION_COLUMNS
