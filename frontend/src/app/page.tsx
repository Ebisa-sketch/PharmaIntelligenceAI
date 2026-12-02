"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  Clock,
  Database,
  FileCheck2,
  HelpCircle,
  Layers,
  MapPin,
  Menu,
  PackageCheck,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  Truck,
  X,
} from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

type HorizonKey = "30d" | "90d" | "180d";
type MedicineKey = "amoxicillin" | "insulin" | "artemether";

interface HorizonPoint {
  period: string;
  actual: number | null;
  forecast: number;
}

interface RiskFacilityRow {
  medicine: string;
  facility: string;
  region: string;
  coverDays: string;
  severity: "critical" | "high" | "watch";
  statusLabel: string;
  href: string;
}

interface HorizonConfig {
  label: string;
  subtitle: string;
  kpis: {
    alerts: string;
    alertsDelta: string;
    expiryRisk: string;
    expiryNote: string;
    wape: string;
    wapeNote: string;
    transfers: string;
    transfersNote: string;
  };
  series: HorizonPoint[];
  risks: RiskFacilityRow[];
  explainSummary: string;
}

const HORIZON_DATA: Record<HorizonKey, HorizonConfig> = {
  "30d": {
    label: "30 Days",
    subtitle: "Short-term operational replenishment window",
    kpis: {
      alerts: "14",
      alertsDelta: "4 critical SKUs",
      expiryRisk: "1,840",
      expiryNote: "units ≤ 30d FEFO",
      wape: "7.8%",
      wapeNote: "Hybrid Ensemble",
      transfers: "9",
      transfersNote: "awaiting review",
    },
    series: [
      { period: "Wk 1", actual: 1180, forecast: 1210 },
      { period: "Wk 2", actual: 1265, forecast: 1250 },
      { period: "Wk 3", actual: 1340, forecast: 1320 },
      { period: "Wk 4", actual: 1410, forecast: 1395 },
      { period: "Wk 5", actual: null, forecast: 1490 },
      { period: "Wk 6", actual: null, forecast: 1560 },
    ],
    risks: [
      {
        medicine: "Amoxicillin 500 mg Cap",
        facility: "Tikur Anbessa Specialized",
        region: "Addis Ababa",
        coverDays: "3.5d cover",
        severity: "critical",
        statusLabel: "Critical",
        href: "/stockout-intelligence",
      },
      {
        medicine: "Human Insulin 100 IU/mL",
        facility: "Hawassa Univ. Referral",
        region: "Sidama",
        coverDays: "6.0d cover",
        severity: "high",
        statusLabel: "High Risk",
        href: "/stockout-intelligence",
      },
      {
        medicine: "Oxytocin 10 IU/mL Amp",
        facility: "Jimma Medical Center",
        region: "Oromia",
        coverDays: "18d to expiry",
        severity: "watch",
        statusLabel: "FEFO Alert",
        href: "/expiry-prevention",
      },
    ],
    explainSummary:
      "TreeSHAP top drivers: 14-day outpatient velocity (+31%), regional referral admissions (+22%), and EPSS lead-time buffer (+14%).",
  },
  "90d": {
    label: "90 Days",
    subtitle: "Quarterly procurement & redistribution cycle",
    kpis: {
      alerts: "27",
      alertsDelta: "8 critical SKUs",
      expiryRisk: "6,420",
      expiryNote: "units ≤ 90d FEFO",
      wape: "8.9%",
      wapeNote: "LightGBM + Ridge",
      transfers: "18",
      transfersNote: "hub-to-spoke",
    },
    series: [
      { period: "Month 1", actual: 4650, forecast: 4580 },
      { period: "Month 2", actual: 4920, forecast: 4990 },
      { period: "Month 3", actual: 5280, forecast: 5190 },
      { period: "Month 4", actual: null, forecast: 5640 },
      { period: "Month 5", actual: null, forecast: 5910 },
      { period: "Month 6", actual: null, forecast: 6150 },
    ],
    risks: [
      {
        medicine: "Artemether-Lumefantrine",
        facility: "Bahir Dar Felege Hiwot",
        region: "Amhara",
        coverDays: "5.2d cover",
        severity: "critical",
        statusLabel: "Critical",
        href: "/stockout-intelligence",
      },
      {
        medicine: "Ceftriaxone 1 g IV Vial",
        facility: "Mekelle Ayder Referral",
        region: "Tigray",
        coverDays: "9.4d cover",
        severity: "high",
        statusLabel: "High Risk",
        href: "/redistribution",
      },
      {
        medicine: "Metformin 500 mg Tab",
        facility: "Adama Hospital Medical",
        region: "Oromia",
        coverDays: "52d to expiry",
        severity: "watch",
        statusLabel: "FEFO Rebalance",
        href: "/expiry-prevention",
      },
    ],
    explainSummary:
      "TreeSHAP top drivers: Seasonal malaria precipitation lag (+38%), historical quarterly trend (+24%), and safety-stock depletion rate (+17%).",
  },
  "180d": {
    label: "180 Days",
    subtitle: "Semi-annual EPSS budget & cold-chain planning",
    kpis: {
      alerts: "39",
      alertsDelta: "11 priority SKUs",
      expiryRisk: "12,950",
      expiryNote: "units monitored",
      wape: "10.4%",
      wapeNote: "Multi-horizon",
      transfers: "31",
      transfersNote: "planned corridors",
    },
    series: [
      { period: "Jan", actual: 12400, forecast: 12150 },
      { period: "Feb", actual: 13100, forecast: 13300 },
      { period: "Mar", actual: 14250, forecast: 14100 },
      { period: "Apr", actual: 14800, forecast: 14950 },
      { period: "May", actual: null, forecast: 16200 },
      { period: "Jun", actual: null, forecast: 17050 },
    ],
    risks: [
      {
        medicine: "Insulin Glargine Pen",
        facility: "Dire Dawa Dil Chora",
        region: "Dire Dawa",
        coverDays: "Cold-chain cap",
        severity: "critical",
        statusLabel: "Capacity Watch",
        href: "/forecasting",
      },
      {
        medicine: "ORS + Zinc Co-Pack",
        facility: "Gondar Univ. Hospital",
        region: "Amhara",
        coverDays: "Seasonal peak",
        severity: "high",
        statusLabel: "Pre-Position",
        href: "/redistribution",
      },
      {
        medicine: "Rifampicin / Isoniazid",
        facility: "EPSS Central Hub",
        region: "Addis Ababa",
        coverDays: "84d FEFO batch",
        severity: "watch",
        statusLabel: "Audit Ready",
        href: "/expiry-prevention",
      },
    ],
    explainSummary:
      "TreeSHAP top drivers: 6-month seasonal harmonic (+41%), catchment population growth (+26%), and multi-hub lead-time variance (+15%).",
  },
};

interface MedicineScenario {
  id: MedicineKey;
  name: string;
  category: string;
  horizonBadge: string;
  accuracy: string;
  drivers: { label: string; weight: number; impact: string }[];
  series: { month: string; actual: number; forecast: number }[];
  transfer: {
    sourceHub: string;
    targetFacility: string;
    distanceKm: string;
    batchCode: string;
    expiryWindow: string;
    quantity: string;
    savingsLabel: string;
  };
}

const MEDICINE_SCENARIOS: Record<MedicineKey, MedicineScenario> = {
  amoxicillin: {
    id: "amoxicillin",
    name: "Amoxicillin 500 mg",
    category: "Essential Antibiotic",
    horizonBadge: "7-Month Ensemble",
    accuracy: "92.4% accuracy",
    drivers: [
      { label: "Respiratory seasonal index", weight: 78, impact: "+34%" },
      { label: "14-day outpatient momentum", weight: 64, impact: "+28%" },
      { label: "District clinic spillover", weight: 42, impact: "+16%" },
    ],
    series: [
      { month: "Jan", actual: 1840, forecast: 1790 },
      { month: "Feb", actual: 1960, forecast: 1920 },
      { month: "Mar", actual: 2150, forecast: 2110 },
      { month: "Apr", actual: 2040, forecast: 2090 },
      { month: "May", actual: 2380, forecast: 2340 },
      { month: "Jun", actual: 2620, forecast: 2590 },
      { month: "Jul", actual: 2810, forecast: 2770 },
    ],
    transfer: {
      sourceHub: "EPSS Adama Regional Hub",
      targetFacility: "Tikur Anbessa Specialized Hospital",
      distanceKm: "98 km corridor",
      batchCode: "BATCH-AMX-408",
      expiryWindow: "FEFO: 112 days remaining",
      quantity: "4,200 packs",
      savingsLabel: "Prevents 11-day projected gap",
    },
  },
  insulin: {
    id: "insulin",
    name: "Insulin, Human",
    category: "Cold-Chain Biologic",
    horizonBadge: "Cold-Chain Forecast",
    accuracy: "94.1% accuracy",
    drivers: [
      { label: "Chronic refill adherence cohort", weight: 86, impact: "+42%" },
      { label: "28-day rolling dispensation", weight: 58, impact: "+23%" },
      { label: "Cold-chain buffer rule", weight: 38, impact: "+12%" },
    ],
    series: [
      { month: "Jan", actual: 620, forecast: 610 },
      { month: "Feb", actual: 650, forecast: 645 },
      { month: "Mar", actual: 685, forecast: 690 },
      { month: "Apr", actual: 710, forecast: 705 },
      { month: "May", actual: 760, forecast: 750 },
      { month: "Jun", actual: 790, forecast: 805 },
      { month: "Jul", actual: 845, forecast: 835 },
    ],
    transfer: {
      sourceHub: "EPSS Central Cold Hub",
      targetFacility: "Hawassa University Referral",
      distanceKm: "273 km refrigerated",
      batchCode: "BATCH-INS-219",
      expiryWindow: "FEFO: 74 days remaining",
      quantity: "680 vials",
      savingsLabel: "Eliminates cold-chain expiry loss",
    },
  },
  artemether: {
    id: "artemether",
    name: "Artemether-Lumefantrine",
    category: "Antimalarial Co-Formulation",
    horizonBadge: "Seasonal Surge Model",
    accuracy: "90.8% accuracy",
    drivers: [
      { label: "Post-rainy season surge feature", weight: 90, impact: "+47%" },
      { label: "Regional incidence momentum", weight: 68, impact: "+29%" },
      { label: "Outreach camp schedule", weight: 36, impact: "+11%" },
    ],
    series: [
      { month: "Jan", actual: 910, forecast: 930 },
      { month: "Feb", actual: 980, forecast: 975 },
      { month: "Mar", actual: 1190, forecast: 1160 },
      { month: "Apr", actual: 1420, forecast: 1390 },
      { month: "May", actual: 1790, forecast: 1740 },
      { month: "Jun", actual: 2110, forecast: 2070 },
      { month: "Jul", actual: 2340, forecast: 2295 },
    ],
    transfer: {
      sourceHub: "EPSS Jimma Hub Surplus",
      targetFacility: "Bahir Dar Felege Hiwot Hospital",
      distanceKm: "412 km regional transfer",
      batchCode: "BATCH-ACT-774",
      expiryWindow: "FEFO: 95 days remaining",
      quantity: "3,150 blisters",
      savingsLabel: "Buffers 16-day seasonal spike",
    },
  },
};

const CAPABILITIES = [
  {
    value: "7d – 180d",
    label: "Multi-Horizon Forecasting",
    detail: "Hybrid LightGBM, Ridge & XGBoost ensemble across clinical tiers",
  },
  {
    value: "3-Tier",
    label: "Stockout Severity Engine",
    detail: "Critical, High & Watchlist alerts calibrated by lead-time cover",
  },
  {
    value: "FEFO",
    label: "Batch Expiry Prevention",
    detail: "30 / 60 / 90-day shelf-life triage with zero silent write-offs",
  },
  {
    value: "100%",
    label: "Human-in-the-Loop",
    detail: "Every AI redistribution proposal requires pharmacist sign-off",
  },
];

const PLATFORM_PILLARS = [
  {
    title: "Demand Forecasting",
    badge: "Hybrid ML + TreeSHAP",
    description:
      "Blend gradient boosted trees and regularized linear models to predict SKU consumption across hospitals, health centers, and EPSS hubs.",
    bullets: [
      "7-day to 180-day probabilistic intervals",
      "Feature attributions via TreeSHAP explainers",
      "Confidence-graded accuracy metrics (WAPE / MAE)",
    ],
    href: "/forecasting",
    linkLabel: "Open Forecasting Studio",
    icon: TrendingUp,
    accent: "blue",
  },
  {
    title: "Stockout Intelligence",
    badge: "Early Warning System",
    description:
      "Detect depleting essential medicines weeks before shelves run empty using dynamic days-of-stock cover and regional velocity shifts.",
    bullets: [
      "Automatic Critical / High / Watchlist scoring",
      "Lead-time and safety-stock threshold tracking",
      "Instant drill-down to affected facilities",
    ],
    href: "/stockout-intelligence",
    linkLabel: "Inspect Risk Queue",
    icon: AlertTriangle,
    accent: "amber",
  },
  {
    title: "Expiry Prevention",
    badge: "FEFO Batch Triage",
    description:
      "Surface slow-moving lots approaching 30, 60, or 90-day expiration horizons so teams redeploy stock before financial or clinical loss.",
    bullets: [
      "Lot-level First-Expired-First-Out ranking",
      "At-risk ETB / unit valuation visibility",
      "Targeted outreach to high-turn clinics",
    ],
    href: "/expiry-prevention",
    linkLabel: "View Expiry Queue",
    icon: Clock,
    accent: "emerald",
  },
  {
    title: "Smart Redistribution",
    badge: "Surplus-to-Deficit",
    description:
      "Match overstocked depots with deficit hospitals using corridor distance, urgency score, and expiry window optimization.",
    bullets: [
      "Transparent rationale per transfer pair",
      "Pharmacist approval & audit trail enforcement",
      "Zero autonomous order dispatch",
    ],
    href: "/redistribution",
    linkLabel: "Review Transfers",
    icon: Truck,
    accent: "indigo",
  },
];

const WORKFLOW_STEPS = [
  {
    step: "01",
    title: "Ingest Facility & Hub Signals",
    description:
      "Consolidate daily dispensing logs, batch expiries, EPSS receipts, and facility catchment profiles with automated data quality checks.",
    icon: Database,
  },
  {
    step: "02",
    title: "Generate Ensemble Forecasts",
    description:
      "Run multi-horizon demand models to score expected consumption and quantify stockout or overstock probability per SKU.",
    icon: Sparkles,
  },
  {
    step: "03",
    title: "Inspect TreeSHAP Drivers",
    description:
      "Every prediction ships with plain-language drivers—seasonality, momentum, or buffer burn—so clinicians trust the reasoning.",
    icon: BarChart3,
  },
  {
    step: "04",
    title: "Approve Safe Actions",
    description:
      "Supply chain pharmacists review prioritized replenishment and FEFO transfer proposals before committing any movement.",
    icon: FileCheck2,
  },
];

const TRUST_PILLARS = [
  {
    title: "Explainable AI by Design",
    description:
      "No black-box allocations. Every demand spike or stockout alert surfaces exact TreeSHAP feature contributions and forecast intervals.",
    icon: Layers,
  },
  {
    title: "Ethiopian Healthcare Context",
    description:
      "Modeled around Ethiopia Essential Medicines List taxonomies, regional EPSS hub-and-spoke logistics, and realistic clinical tiers.",
    icon: MapPin,
  },
  {
    title: "Full Pharmacist Governance",
    description:
      "Strict Role-Based Access Control (RBAC) and immutable audit logs track every forecast override and redistribution approval.",
    icon: ShieldCheck,
  },
  {
    title: "Research & Testbed Transparency",
    description:
      "All public metrics shown on this landing showcase are labeled illustrative simulation datasets—built cleanly for real clinic data integration.",
    icon: PackageCheck,
  },
];

function BrandMark() {
  return (
    <Link href="/" className="brand-link" aria-label="PharmaIntelligence AI Home">
      <span className="brand-mark" aria-hidden="true">
        <Activity className="h-5 w-5 text-white" strokeWidth={2.3} />
      </span>
      <span className="brand-text-group">
        <span className="brand-name">PharmaIntelligence AI</span>
        <span className="brand-tagline">Supply Chain Decision Support</span>
      </span>
    </Link>
  );
}

function DashboardPreview() {
  const [horizon, setHorizon] = useState<HorizonKey>("30d");
  const [showMethod, setShowMethod] = useState(false);
  const current = HORIZON_DATA[horizon];

  return (
    <div className="hero-preview-wrap">
      <div className="dashboard-shell">
        <div className="dashboard-topbar">
          <div className="topbar-left">
            <div className="window-dots" aria-hidden="true">
              <span />
              <span />
              <span />
            </div>
            <span className="topbar-title">Addis Ababa • Multi-Facility Command</span>
            <span className="demo-pill">DEMO TELEMETRY</span>
          </div>

          <div className="topbar-controls">
            <div className="horizon-switch" role="group" aria-label="Forecast horizon">
              {(["30d", "90d", "180d"] as HorizonKey[]).map((key) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setHorizon(key)}
                  className={`horizon-btn ${horizon === key ? "is-active" : ""}`}
                >
                  {key}
                </button>
              ))}
            </div>
            <button
              type="button"
              className="info-icon-btn"
              onClick={() => setShowMethod((prev) => !prev)}
              aria-expanded={showMethod}
              aria-label="Toggle forecast methodology notes"
              title="Forecast methodology"
            >
              <HelpCircle className="h-4 w-4" />
            </button>
          </div>
        </div>

        {showMethod && (
          <div className="methodology-banner" role="note">
            <div>
              <strong>Illustrative Decision Support View ({current.label}):</strong> Ensemble
              combines LightGBM, Ridge Regression, and XGBoost on synthetic EPSS-style facility
              series. No live patient records are exposed here.
            </div>
            <button
              type="button"
              onClick={() => setShowMethod(false)}
              className="methodology-close"
              aria-label="Dismiss methodology note"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        <div className="dashboard-body">
          <div className="preview-subhead">
            <span>{current.subtitle}</span>
            <span className="sync-status">
              <span className="live-dot" aria-hidden="true" />
              Model Ensemble Ready
            </span>
          </div>

          <div className="preview-kpis">
            <div className="preview-kpi">
              <span className="kpi-label">Stockout Alerts</span>
              <strong className="kpi-value text-rose-600">{current.kpis.alerts}</strong>
              <span className="kpi-meta">{current.kpis.alertsDelta}</span>
            </div>
            <div className="preview-kpi">
              <span className="kpi-label">Expiry Exposure</span>
              <strong className="kpi-value text-amber-600">{current.kpis.expiryRisk}</strong>
              <span className="kpi-meta">{current.kpis.expiryNote}</span>
            </div>
            <div className="preview-kpi">
              <span className="kpi-label">Forecast WAPE</span>
              <strong className="kpi-value text-emerald-600">{current.kpis.wape}</strong>
              <span className="kpi-meta">{current.kpis.wapeNote}</span>
            </div>
            <div className="preview-kpi">
              <span className="kpi-label">Transfer Queue</span>
              <strong className="kpi-value text-blue-600">{current.kpis.transfers}</strong>
              <span className="kpi-meta">{current.kpis.transfersNote}</span>
            </div>
          </div>

          <div className="preview-panels">
            <div className="preview-card chart-card">
              <div className="preview-card-head">
                <div>
                  <div className="preview-card-title">Dispensing vs. AI Forecast</div>
                  <div className="preview-card-sub">Observed units (solid) &amp; predicted (dashed)</div>
                </div>
                <span className="horizon-tag">{current.label}</span>
              </div>

              <div className="mini-chart-box">
                <ResponsiveContainer width="100%" height={168}>
                  <AreaChart
                    data={current.series}
                    margin={{ top: 8, right: 8, left: -18, bottom: 0 }}
                  >
                    <defs>
                      <linearGradient id="heroForecastGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#2563eb" stopOpacity={0.22} />
                        <stop offset="95%" stopColor="#2563eb" stopOpacity={0.01} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                    <XAxis
                      dataKey="period"
                      tick={{ fontSize: 11, fill: "#475569", fontFamily: "JetBrains Mono" }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis
                      tick={{ fontSize: 11, fill: "#475569", fontFamily: "JetBrains Mono" }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "#0f172a",
                        border: "1px solid #334155",
                        borderRadius: "10px",
                        color: "#f8fafc",
                        fontSize: "12px",
                        fontFamily: "Inter, sans-serif",
                      }}
                      labelStyle={{ color: "#93c5fd", fontWeight: 700, marginBottom: 4 }}
                    />
                    <Area
                      type="monotone"
                      dataKey="forecast"
                      name="AI Forecast"
                      stroke="#2563eb"
                      strokeWidth={2.5}
                      strokeDasharray="5 4"
                      fill="url(#heroForecastGrad)"
                    />
                    <Line
                      type="monotone"
                      dataKey="actual"
                      name="Observed"
                      stroke="#0f172a"
                      strokeWidth={2.5}
                      dot={{ r: 3.5, fill: "#0f172a" }}
                      connectNulls={false}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="preview-card risk-card">
              <div className="preview-card-head">
                <div>
                  <div className="preview-card-title">Priority Facility Queue</div>
                  <div className="preview-card-sub">Click any row to open module</div>
                </div>
              </div>

              <div className="risk-list">
                {current.risks.map((row) => (
                  <Link key={row.medicine} href={row.href} className="risk-item">
                    <div className="risk-item-main">
                      <div className="risk-medicine">{row.medicine}</div>
                      <div className="risk-facility">
                        {row.facility} • {row.region}
                      </div>
                    </div>
                    <div className="risk-item-meta">
                      <span className={`severity-pill severity-${row.severity}`}>
                        {row.statusLabel}
                      </span>
                      <span className="cover-days">{row.coverDays}</span>
                    </div>
                  </Link>
                ))}
              </div>
            </div>
          </div>

          <div className="explain-bar">
            <Sparkles className="h-4 w-4 shrink-0 text-blue-600" />
            <span>{current.explainSummary}</span>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function HomePage() {
  const [scrolled, setScrolled] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [selectedMedicine, setSelectedMedicine] = useState<MedicineKey>("amoxicillin");

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 18);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const activeScenario = MEDICINE_SCENARIOS[selectedMedicine];

  return (
    <div className="landing-page">
      <header className={`site-header ${scrolled ? "is-scrolled" : ""}`}>
        <div className="container nav-wrap">
          <BrandMark />

          <nav className="main-nav" aria-label="Primary navigation">
            <a href="#platform">Platform</a>
            <a href="#workflow">Workflow</a>
            <a href="#intelligence">Live AI</a>
            <a href="#governance">Governance</a>
          </nav>

          <div className="header-actions">
            <Link href="/login" className="btn btn-ghost">
              Sign In
            </Link>
            <Link href="/dashboard" className="btn btn-primary">
              Open Workspace
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>

          <button
            type="button"
            className="mobile-menu-btn"
            onClick={() => setMobileMenuOpen((prev) => !prev)}
            aria-expanded={mobileMenuOpen}
            aria-label="Toggle navigation menu"
          >
            {mobileMenuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>

        {mobileMenuOpen && (
          <div className="mobile-drawer">
            <a href="#platform" onClick={() => setMobileMenuOpen(false)}>
              Platform Modules
            </a>
            <a href="#workflow" onClick={() => setMobileMenuOpen(false)}>
              Decision Workflow
            </a>
            <a href="#intelligence" onClick={() => setMobileMenuOpen(false)}>
              Explainable AI Showcase
            </a>
            <a href="#governance" onClick={() => setMobileMenuOpen(false)}>
              Clinical Governance
            </a>
            <div className="mobile-drawer-ctas">
              <Link
                href="/login"
                className="btn btn-secondary"
                onClick={() => setMobileMenuOpen(false)}
              >
                Sign In
              </Link>
              <Link
                href="/dashboard"
                className="btn btn-primary"
                onClick={() => setMobileMenuOpen(false)}
              >
                Open Workspace
              </Link>
            </div>
          </div>
        )}
      </header>

      <main>
        <section className="hero-section">
          <div className="hero-bg-grid" aria-hidden="true" />
          <div className="container hero-inner">
            <div className="hero-copy">
              <div className="hero-eyebrow">
                <span className="pulse-dot" aria-hidden="true" />
                <span>Ethiopian Health Supply DSS • Illustrative Demo Testbed</span>
              </div>

              <h1>
                Prevent Medicine Stockouts{" "}
                <span className="hero-gradient-text">Before Clinics Run Dry.</span>
              </h1>

              <p className="hero-description">
                PharmaIntelligence AI unifies multi-horizon demand forecasting, FEFO expiry
                prevention, and regional stock redistribution—empowering supply chain pharmacists
                with explainable, audit-ready decisions.
              </p>

              <div className="hero-ctas">
                <Link href="/dashboard" className="btn btn-primary btn-lg">
                  Launch Command Center
                  <ArrowRight className="h-4 w-4" />
                </Link>
                <Link href="/ai-laboratory" className="btn btn-secondary btn-lg">
                  Explore AI Laboratory
                </Link>
              </div>

              <div className="hero-trust-row">
                <span className="trust-chip">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  TreeSHAP Explainable Forecasts
                </span>
                <span className="trust-chip">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  FEFO Batch Optimization
                </span>
                <span className="trust-chip">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  Pharmacist Sign-Off Required
                </span>
              </div>
            </div>

            <DashboardPreview />
          </div>
        </section>

        <section className="capabilities-strip" aria-label="Core platform capabilities">
          <div className="container capabilities-grid">
            {CAPABILITIES.map((item) => (
              <div key={item.label} className="capability-item">
                <div className="capability-value">{item.value}</div>
                <div className="capability-label">{item.label}</div>
                <p className="capability-detail">{item.detail}</p>
              </div>
            ))}
          </div>
        </section>

        <section id="platform" className="features-section">
          <div className="container">
            <div className="section-header">
              <span className="section-overline">Modular Clinical Architecture</span>
              <h2>Four Integrated Engines Protecting Essential Supply</h2>
              <p>
                Built for hospital pharmacies, regional health bureaus, and hub-and-spoke
                distribution teams needing timely visibility without guesswork.
              </p>
            </div>

            <div className="features-grid">
              {PLATFORM_PILLARS.map((pillar) => {
                const Icon = pillar.icon;
                return (
                  <article key={pillar.title} className={`feature-card accent-${pillar.accent}`}>
                    <div className="feature-top">
                      <span className={`feature-icon icon-${pillar.accent}`}>
                        <Icon className="h-5 w-5" />
                      </span>
                      <span className="feature-badge">{pillar.badge}</span>
                    </div>

                    <h3>{pillar.title}</h3>
                    <p className="feature-desc">{pillar.description}</p>

                    <ul className="feature-bullets">
                      {pillar.bullets.map((bullet) => (
                        <li key={bullet}>
                          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                          <span>{bullet}</span>
                        </li>
                      ))}
                    </ul>

                    <Link href={pillar.href} className="feature-link">
                      {pillar.linkLabel}
                      <ArrowRight className="h-4 w-4" />
                    </Link>
                  </article>
                );
              })}
            </div>
          </div>
        </section>

        <section id="workflow" className="process-section">
          <div className="container">
            <div className="section-header">
              <span className="section-overline">Decision Support Loop</span>
              <h2>From Raw Dispensing Logs to Approved Transfers</h2>
              <p>
                Every recommendation travels through an auditable four-stage pipeline where machine
                learning informs—never bypasses—clinical judgment.
              </p>
            </div>

            <div className="process-grid">
              {WORKFLOW_STEPS.map((item) => {
                const Icon = item.icon;
                return (
                  <div key={item.step} className="process-card">
                    <div className="process-card-top">
                      <span className="process-step-num">{item.step}</span>
                      <span className="process-step-icon">
                        <Icon className="h-5 w-5" />
                      </span>
                    </div>
                    <h3>{item.title}</h3>
                    <p>{item.description}</p>
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        <section id="intelligence" className="intelligence-section">
          <div className="container">
            <div className="section-header">
              <span className="section-overline">Interactive AI Showcase</span>
              <h2>Inspect Demand Curves, TreeSHAP Drivers &amp; Transfer Logic</h2>
              <p>
                Switch essential medicine profiles below to preview how demand modeling pairs with
                FEFO redistribution recommendations.
              </p>
            </div>

            <div className="medicine-tabs" role="tablist" aria-label="Sample essential medicines">
              {(Object.keys(MEDICINE_SCENARIOS) as MedicineKey[]).map((key) => {
                const item = MEDICINE_SCENARIOS[key];
                const isActive = selectedMedicine === key;
                return (
                  <button
                    key={key}
                    type="button"
                    role="tab"
                    aria-selected={isActive}
                    onClick={() => setSelectedMedicine(key)}
                    className={`medicine-tab ${isActive ? "is-active" : ""}`}
                  >
                    <span className="medicine-tab-name">{item.name}</span>
                    <span className="medicine-tab-cat">{item.category}</span>
                  </button>
                );
              })}
            </div>

            <div className="intelligence-grid">
              <div className="intel-panel">
                <div className="intel-panel-head">
                  <div>
                    <div className="intel-eyebrow">{activeScenario.category}</div>
                    <h3>{activeScenario.name} — Demand Trajectory</h3>
                  </div>
                  <div className="intel-badges">
                    <span className="intel-badge">{activeScenario.horizonBadge}</span>
                    <span className="intel-badge badge-emerald">{activeScenario.accuracy}</span>
                  </div>
                </div>

                <div className="intel-chart-wrap">
                  <ResponsiveContainer width="100%" height={250}>
                    <LineChart
                      data={activeScenario.series}
                      margin={{ top: 12, right: 16, left: -8, bottom: 4 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                      <XAxis
                        dataKey="month"
                        tick={{ fontSize: 12, fill: "#334155", fontFamily: "JetBrains Mono" }}
                        axisLine={{ stroke: "#cbd5e1" }}
                        tickLine={false}
                      />
                      <YAxis
                        tick={{ fontSize: 12, fill: "#334155", fontFamily: "JetBrains Mono" }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#0f172a",
                          border: "1px solid #334155",
                          borderRadius: "10px",
                          color: "#f8fafc",
                          fontSize: "13px",
                        }}
                        labelStyle={{ color: "#93c5fd", fontWeight: 700 }}
                      />
                      <Line
                        type="monotone"
                        dataKey="actual"
                        name="Observed Dispensing"
                        stroke="#0f172a"
                        strokeWidth={3}
                        dot={{ r: 4, fill: "#0f172a" }}
                      />
                      <Line
                        type="monotone"
                        dataKey="forecast"
                        name="Ensemble Forecast"
                        stroke="#2563eb"
                        strokeWidth={3}
                        strokeDasharray="6 4"
                        dot={{ r: 4, fill: "#2563eb" }}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>

                <div className="drivers-box">
                  <div className="drivers-title">Top TreeSHAP Feature Attributions</div>
                  <div className="drivers-list">
                    {activeScenario.drivers.map((driver) => (
                      <div key={driver.label} className="driver-row">
                        <div className="driver-label-row">
                          <span>{driver.label}</span>
                          <span className="driver-impact">{driver.impact}</span>
                        </div>
                        <div className="driver-track">
                          <div
                            className="driver-fill"
                            style={{ width: `${driver.weight}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              <div className="intel-panel redistribution-panel">
                <div className="intel-panel-head">
                  <div>
                    <div className="intel-eyebrow">Recommended Intervention</div>
                    <h3>FEFO Redistribution Proposal</h3>
                  </div>
                  <span className="intel-badge badge-amber">Pharmacist Review</span>
                </div>

                <div className="corridor-card">
                  <div className="corridor-stop">
                    <span className="stop-label">Surplus Origin Hub</span>
                    <strong>{activeScenario.transfer.sourceHub}</strong>
                  </div>

                  <div className="corridor-divider">
                    <span className="corridor-pill">{activeScenario.transfer.distanceKm}</span>
                  </div>

                  <div className="corridor-stop">
                    <span className="stop-label">Priority Deficit Facility</span>
                    <strong>{activeScenario.transfer.targetFacility}</strong>
                  </div>
                </div>

                <div className="transfer-metrics">
                  <div className="transfer-metric">
                    <span>Suggested Quantity</span>
                    <strong>{activeScenario.transfer.quantity}</strong>
                  </div>
                  <div className="transfer-metric">
                    <span>Batch &amp; Shelf-Life</span>
                    <strong>{activeScenario.transfer.batchCode}</strong>
                    <small>{activeScenario.transfer.expiryWindow}</small>
                  </div>
                </div>

                <div className="outcome-banner">
                  <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" />
                  <span>{activeScenario.transfer.savingsLabel} (Illustrative demo plan)</span>
                </div>

                <div className="intel-actions">
                  <Link href="/redistribution" className="btn btn-primary w-full justify-center">
                    Open Redistribution Workbench
                    <ArrowRight className="h-4 w-4" />
                  </Link>
                  <Link href="/forecasting" className="btn btn-secondary w-full justify-center">
                    Run Custom Horizon Forecast
                  </Link>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section id="governance" className="trust-section">
          <div className="container">
            <div className="section-header section-header-dark">
              <span className="section-overline overline-dark">Clinical &amp; Engineering Rigor</span>
              <h2>Built for High-Stakes Public Health Accountability</h2>
              <p>
                Transparent modeling, clean Ethiopian health facility alignment, and strict
                auditability across every module.
              </p>
            </div>

            <div className="trust-grid">
              {TRUST_PILLARS.map((item) => {
                const Icon = item.icon;
                return (
                  <div key={item.title} className="trust-card">
                    <span className="trust-icon">
                      <Icon className="h-5 w-5" />
                    </span>
                    <h3>{item.title}</h3>
                    <p>{item.description}</p>
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        <section className="final-cta-section">
          <div className="container final-cta-card">
            <div className="final-cta-copy">
              <span className="section-overline">Ready to Explore</span>
              <h2>Experience Intelligent Supply Chain Visibility</h2>
              <p>
                Step into the live PharmaIntelligence AI workspace to inspect multi-horizon
                forecasts, regional inventory health, and audit-tracked redistribution queues.
              </p>
            </div>

            <div className="final-cta-actions">
              <Link href="/dashboard" className="btn btn-primary btn-lg">
                Open Live Workspace
                <ArrowRight className="h-4 w-4" />
              </Link>
              <Link href="/login" className="btn btn-secondary btn-lg">
                Sign In to Account
              </Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="site-footer">
        <div className="container footer-grid">
          <div className="footer-brand">
            <BrandMark />
            <p className="footer-summary">
              AI-Driven Medicine Demand Forecasting &amp; Supply Chain Decision Support System
              designed for resilient Ethiopian healthcare logistics and transparent public health
              stewardship.
            </p>
            <p className="footer-disclaimer">
              Research &amp; decision-support testbed. Public landing metrics use illustrative
              synthetic telemetry.
            </p>
          </div>

          <div className="footer-col">
            <h4>Core Modules</h4>
            <ul>
              <li>
                <Link href="/dashboard">Executive Dashboard</Link>
              </li>
              <li>
                <Link href="/forecasting">Demand Forecasting</Link>
              </li>
              <li>
                <Link href="/stockout-intelligence">Stockout Intelligence</Link>
              </li>
              <li>
                <Link href="/expiry-prevention">Expiry Prevention</Link>
              </li>
              <li>
                <Link href="/redistribution">Redistribution</Link>
              </li>
            </ul>
          </div>

          <div className="footer-col">
            <h4>Operations &amp; AI</h4>
            <ul>
              <li>
                <Link href="/inventory">Inventory Ledger</Link>
              </li>
              <li>
                <Link href="/facilities">Facility Network</Link>
              </li>
              <li>
                <Link href="/ai-laboratory">AI Laboratory</Link>
              </li>
              <li>
                <Link href="/data-quality">Data Quality</Link>
              </li>
              <li>
                <Link href="/reports">Reports &amp; Exports</Link>
              </li>
            </ul>
          </div>

          <div className="footer-col">
            <h4>Governance &amp; Access</h4>
            <ul>
              <li>
                <Link href="/audit-logs">Audit Logs</Link>
              </li>
              <li>
                <Link href="/notifications">Alert Center</Link>
              </li>
              <li>
                <Link href="/login">User Sign In</Link>
              </li>
              <li>
                <Link href="/forgot-password">Password Recovery</Link>
              </li>
            </ul>
          </div>
        </div>

        <div className="container footer-bottom">
          <span>© {new Date().getFullYear()} PharmaIntelligence AI • Decision Support Platform</span>
          <span>Human-in-the-Loop Clinical Governance</span>
        </div>
      </footer>
    </div>
  );
}
