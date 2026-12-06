# PharmaIntelligence AI - Research & Experimentation Workspace

This directory houses reproducible academic experiments, literature synthesis, benchmark JSON outputs, and automated evaluation reports supporting **RQ1–RQ6** for Ethiopian public-sector pharmaceutical logistics.

## Directory Structure

```text
research/
├── research-log.md                         # Chronological research log and experimental milestones
├── experiments/
│   ├── experiment_001/                     # RQ2: Intermittent demand decensoring & forecasting benchmarks
│   ├── experiment_002/                     # RQ3 & RQ6: Stockout risk classifier & XAI feature attribution
│   └── experiment_003/                     # RQ2, RQ4 & RQ5: Empirical ATC forecasting + FEFO/MILP stress tests
├── literature/
│   ├── references.bib                      # BibTeX citations (forecasting, stockout, XAI, inventory OR)
│   ├── papers/literature_matrix.md         # Paper-to-module mapping across RQ1–RQ6
│   └── summaries/methodology_synthesis.md  # Scientific rationale for selected algorithms
├── results/
│   ├── forecasting/                        # Empirical forecasting & stockout evaluation JSON summaries
│   ├── stockout/                           # Epidemic demand surge stress-test metrics
│   ├── expiry/                             # Cold-chain shelf-life excursion metrics
│   └── redistribution/                     # Transport corridor closure MILP benchmarks
└── reports/
    ├── generate_research_report.py         # Compiles research/results/**/*.json into Markdown reports
    └── executive_research_report.md        # Consolidated empirical findings & benchmark tables
```

## Reproducing Experiments

Run from the repository root with the Python virtual environment activated:

```powershell
$env:PYTHONPATH = ".;backend"
.\.venv\Scripts\python.exe research/experiments/experiment_001/run_experiment.py
.\.venv\Scripts\python.exe research/experiments/experiment_002/run_experiment.py
.\.venv\Scripts\python.exe research/experiments/experiment_003/run_experiment.py
.\.venv\Scripts\python.exe research/reports/generate_research_report.py
```
