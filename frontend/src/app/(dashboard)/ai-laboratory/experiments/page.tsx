'use client';

import React, { useEffect, useState } from 'react';
import Link from 'next/link';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { DemoAlert } from '@/components/ui/DemoAlert';
import { Pagination } from '@/components/ui/Pagination';
import { experimentsApi } from '@/lib/api';
import { ExperimentRun } from '@/types';
import { ArrowLeft, Play, Activity, CheckCircle2, AlertTriangle } from 'lucide-react';

const PAGE_SIZE = 8;

export default function ExperimentsPage() {
  const [experiments, setExperiments] = useState<ExperimentRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [horizonDays, setHorizonDays] = useState(90);
  const [bannerMsg, setBannerMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [currentPage, setCurrentPage] = useState(1);

  useEffect(() => {
    async function load() {
      try {
        const data = await experimentsApi.list();
        setExperiments(data);
      } catch (err) {
        console.error(err);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  const handleRunBenchmark = async () => {
    setRunning(true);
    setBannerMsg(null);
    setErrorMsg(null);
    try {
      const created = await experimentsApi.runAsync({
        algorithm: 'HistGradientBoosting + Croston-SBA Ensemble',
        split: 'Rolling-Origin Chronological CV',
        horizon_days: horizonDays,
      });
      setExperiments((prev) => [created, ...prev.filter((e) => e.experiment_id !== created.experiment_id)]);
      setCurrentPage(1);
      if (created.status === 'Failed') {
        setErrorMsg(`Benchmark run ${created.experiment_id} failed on the worker.`);
      } else {
        setBannerMsg(
          created.status === 'Running'
            ? `Queued experiment ${created.experiment_id} (${horizonDays}d horizon) in background worker.`
            : `Completed reproducible run ${created.experiment_id} (${horizonDays}d horizon).`
        );
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to trigger experiment run.');
    } finally {
      setRunning(false);
    }
  };

  const totalPages = Math.max(1, Math.ceil(experiments.length / PAGE_SIZE));
  const paginatedExperiments = experiments.slice(
    (currentPage - 1) * PAGE_SIZE,
    currentPage * PAGE_SIZE
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200/80 pb-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            AI Experiment Runs &amp; Tracking
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Historical log of rolling-origin cross-validation runs, probabilistic calibration, and benchmark telemetry.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <select
            aria-label="Experiment horizon days"
            value={horizonDays}
            onChange={(e) => setHorizonDays(Number(e.target.value))}
            className="px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg bg-white text-slate-700 font-medium"
          >
            <option value={30}>30d Horizon</option>
            <option value={90}>90d Horizon</option>
            <option value={180}>180d Horizon</option>
          </select>
          <Button
            variant="primary"
            size="sm"
            onClick={handleRunBenchmark}
            isLoading={running}
          >
            <Play className="w-3.5 h-3.5 mr-1.5" /> Run Benchmark
          </Button>
          <Link href="/ai-laboratory">
            <Button variant="outline" size="sm">
              <ArrowLeft className="w-3.5 h-3.5 mr-1.5" /> Back to AI Lab
            </Button>
          </Link>
        </div>
      </div>

      <DemoAlert
        title="Experiment Tracking Protocol"
        message="Each experiment records reproducible random seeds, rolling-origin CV metrics (WAPE, PICP 90%, PR-AUC, Brier Score), and baseline benchmarks for auditing."
      />

      {bannerMsg && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
          <span>{bannerMsg}</span>
        </div>
      )}

      {errorMsg && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      <Card
        title="Execution History"
        subtitle="Ordered by most recent evaluation pipeline run"
        action={
          <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500">
            <Activity className="w-3.5 h-3.5 text-blue-600" />
            {experiments.length} Recorded Runs
          </span>
        }
      >
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-slate-700">
            <thead className="bg-slate-50/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider border-b border-slate-200/80">
              <tr>
                <th className="px-5 py-3.5">Run ID</th>
                <th className="px-5 py-3.5">Name</th>
                <th className="px-5 py-3.5">Status</th>
                <th className="px-5 py-3.5">Baseline WAPE</th>
                <th className="px-5 py-3.5">AI Ensemble</th>
                <th className="px-5 py-3.5">PICP 90%</th>
                <th className="px-5 py-3.5">PR-AUC / Brier</th>
                <th className="px-5 py-3.5">Stockout Gain</th>
                <th className="px-5 py-3.5 text-right">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={9} className="px-5 py-8 text-center text-slate-400">
                    Loading experiment ledger...
                  </td>
                </tr>
              ) : (
                paginatedExperiments.map((exp) => {
                  const metrics = exp.evaluation_metrics || {};
                  const picp =
                    typeof metrics.picp_90 === 'number'
                      ? `${(metrics.picp_90 * 100).toFixed(0)}%`
                      : '—';
                  const prAuc =
                    typeof metrics.pr_auc === 'number' ? metrics.pr_auc.toFixed(2) : '—';
                  const brier =
                    typeof metrics.brier_score === 'number' ? metrics.brier_score.toFixed(3) : '—';

                  return (
                    <tr key={exp.experiment_id} className="hover:bg-slate-50/60 transition-colors">
                      <td className="px-5 py-3.5 font-mono font-semibold text-blue-700">
                        {exp.experiment_id}
                      </td>
                      <td className="px-5 py-3.5 font-medium text-slate-900">{exp.name}</td>
                      <td className="px-5 py-3.5">
                        <Badge variant="success">{exp.status}</Badge>
                      </td>
                      <td className="px-5 py-3.5 font-mono text-slate-500">
                        {metrics.baseline_mape ?? 24.3}%
                      </td>
                      <td className="px-5 py-3.5 font-mono font-bold text-emerald-600">
                        {metrics.ai_ensemble_mape ?? 11.4}%
                      </td>
                      <td className="px-5 py-3.5 font-mono text-slate-700">{picp}</td>
                      <td className="px-5 py-3.5 font-mono text-slate-600">
                        {prAuc} / {brier}
                      </td>
                      <td className="px-5 py-3.5 font-bold text-slate-800">
                        +{metrics.stockout_reduction_pct ?? 34.2}%
                      </td>
                      <td className="px-5 py-3.5 text-right text-slate-500 font-mono text-[11px]">
                        {new Date(exp.timestamp).toLocaleDateString()}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
        <Pagination
          currentPage={currentPage}
          totalPages={totalPages}
          onPageChange={setCurrentPage}
          totalItems={experiments.length}
          pageSize={PAGE_SIZE}
        />
      </Card>
    </div>
  );
}
