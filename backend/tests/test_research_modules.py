from pathlib import Path

from research.experiments.experiment_001.run_experiment import run_experiment_001
from research.experiments.experiment_002.run_experiment import run_experiment_002
from research.experiments.experiment_003.run_experiment import run_experiment_003
from research.reports.generate_research_report import build_executive_research_report


def test_research_experiments_and_report_generation(tmp_path: Path):
    exp1 = run_experiment_001(output_dir=tmp_path / "exp1")
    assert exp1["champion_model"] is not None
    assert (tmp_path / "exp1" / "metrics.json").exists()
    assert (tmp_path / "exp1" / "summary.md").exists()

    exp2 = run_experiment_002(output_dir=tmp_path / "exp2")
    assert exp2["random_forest_metrics"]["roc_auc"] >= 0.85
    assert len(exp2["global_feature_importance"]) == 6
    assert (tmp_path / "exp2" / "metrics.json").exists()

    exp3 = run_experiment_003(output_dir=tmp_path / "exp3", results_dir=tmp_path / "results")
    assert exp3["ml_evaluation"]["stockout_classifier"]["metrics"]["roc_auc"] >= 0.85
    assert "expiry" in exp3["scenario_benchmarks"]
    assert "stockout" in exp3["scenario_benchmarks"]
    assert "redistribution" in exp3["scenario_benchmarks"]

    report_md = build_executive_research_report(
        results_dir=tmp_path / "results",
        output_path=tmp_path / "report.md",
    )
    assert "Consolidated Research & Benchmark Report" in report_md
    assert (tmp_path / "report.md").exists()
