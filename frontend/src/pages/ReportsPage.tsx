import { useEffect, useMemo, useState } from "react";
import { Download, Info } from "lucide-react";
import { Badge, Button, EmptyState, Select, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../components/ui";
import { apiRequest } from "../api/client";
import { useAuth } from "../auth/AuthContext";

const labels = ["genuine", "false_positive", "duplicate", "uncertain"] as const;
const labelNames: Record<(typeof labels)[number], string> = {
  genuine: "Genuine",
  false_positive: "False positive",
  duplicate: "Duplicate",
  uncertain: "Uncertain",
};
const statuses = ["new", "assigned", "acknowledged", "investigating", "escalated", "resolved", "closed"] as const;
const statusNames: Record<(typeof statuses)[number], string> = {
  new: "New",
  assigned: "Assigned",
  acknowledged: "Acknowledged",
  investigating: "Investigating",
  escalated: "Escalated",
  resolved: "Resolved",
  closed: "Closed",
};
const isoInput = (date: Date) => [
  date.getFullYear(),
  String(date.getMonth() + 1).padStart(2, "0"),
  String(date.getDate()).padStart(2, "0"),
].join("-");
const initialTo = new Date();
const initialFrom = new Date(initialTo.getTime() - 30 * 86400000);
const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });
const minutes = (value: number | null) => value === null ? null : `${number.format(value / 60)} min`;
const fullDate = (iso: string) => new Intl.DateTimeFormat("en", { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(iso));

type MetricValue = { value: number | null; definition: string; insufficient_data: boolean };
type MetricsResponse = {
  problem_frequency: MetricValue;
  alert_burden: { total: MetricValue; duplicates: MetricValue; dismissed: MetricValue };
  verification_time_median_s: MetricValue;
  response_ownership_pct: MetricValue;
  closure_time_median_s: MetricValue;
  evidence_retrieval_median_s: MetricValue;
};
type QualityResponse = {
  labels: Record<(typeof labels)[number], { count: number | null; percentage: number | null }>;
  note: string;
};
type FunnelResponse = {
  stages: Record<(typeof statuses)[number], { count: number | null; median_time_s: number | null }>;
};
type IncidentRow = {
  id: string;
  created_at: string;
  site_id: string;
  type: string;
  priority: string;
  status: (typeof statuses)[number];
  review_label: (typeof labels)[number] | null;
  owner_user_id: string | null;
};
type ReportData = {
  metrics: MetricsResponse;
  quality: QualityResponse;
  funnel: FunnelResponse;
  incidents: IncidentRow[];
};
type Metric = { label: string; value: string | null; note: string; definition: string };

function requestParams(from: string, to: string, site: string) {
  const params = new URLSearchParams();
  if (from) params.set("from", new Date(`${from}T00:00:00.000Z`).toISOString());
  if (to) {
    const [year, month, day] = to.split("-").map(Number);
    params.set("to", new Date(Date.UTC(year, month - 1, day + 1)).toISOString());
  }
  if (site && site !== "all") params.set("site", site);
  return params;
}

function metricValue(metric: MetricValue, format: (value: number) => string): string | null {
  return metric.value === null ? null : format(metric.value);
}

function MetricCard({ metric }: { metric: Metric }) {
  return <article className="report-metric">
    <div className="report-metric__label">{metric.label}<span className="report-tooltip" tabIndex={0} aria-label={metric.definition} title={metric.definition}><Info size={14} /></span></div>
    <strong>{metric.value ?? "Not enough data"}</strong>
    <span className="report-metric__trend">{metric.value ? metric.note : "Required records are missing for this range."}</span>
  </article>;
}

function Quality({ data }: { data: QualityResponse }) {
  return <>
    <div className="report-mobile-table"><Table>
      <TableHead><TableRow><TableHeader>Review label</TableHeader><TableHeader>Count</TableHeader><TableHeader>Share</TableHeader></TableRow></TableHead>
      <TableBody>{labels.map((label) => {
        const row = data.labels[label];
        return <TableRow key={label}><TableCell>{labelNames[label]}</TableCell><TableCell>{row.count ?? "—"}</TableCell><TableCell>{row.percentage === null ? "—" : `${number.format(row.percentage)}%`}</TableCell></TableRow>;
      })}</TableBody>
    </Table></div>
    <p className="report-note">{data.note}</p>
  </>;
}

function Funnel({ data }: { data: FunnelResponse }) {
  const max = Math.max(1, ...statuses.map((status) => data.stages[status].count ?? 0));
  return <>
    <div className="report-funnel">{statuses.map((status) => {
      const stage = data.stages[status];
      return <div className="report-funnel__row" key={status}>
        <span>{statusNames[status]}</span>
        <div><i style={{ width: `${(stage.count ?? 0) / max * 100}%` }} /></div>
        <strong>{stage.count ?? "—"}</strong>
        <small>{minutes(stage.median_time_s) || "Not enough data"}</small>
      </div>;
    })}</div>
    <p className="report-note">Times are derived from recorded incident actions; missing stages are not inferred.</p>
  </>;
}

function reportMetrics(data: MetricsResponse): Metric[] {
  const total = data.alert_burden.total.value;
  const duplicates = data.alert_burden.duplicates.value;
  const dismissed = data.alert_burden.dismissed.value;
  return [
    {
      label: "Problem frequency",
      value: metricValue(data.problem_frequency, (value) => `${number.format(value)} / site / week`),
      note: "Incidents per selected site per week.",
      definition: data.problem_frequency.definition,
    },
    {
      label: "Alert burden",
      value: total === null ? null : `${total} total · ${duplicates ?? 0} duplicates · ${dismissed ?? 0} dismissed`,
      note: "Dismissed means operator-labeled false positive.",
      definition: "Total incidents, duplicates, and false-positive labels in the selected UTC period.",
    },
    {
      label: "Verification time",
      value: metricValue(data.verification_time_median_s, (value) => minutes(value) ?? "—"),
      note: "Median creation to first review label.",
      definition: data.verification_time_median_s.definition,
    },
    {
      label: "Response ownership",
      value: metricValue(data.response_ownership_pct, (value) => `${number.format(value)}%`),
      note: "Owned incidents with a documented action.",
      definition: data.response_ownership_pct.definition,
    },
    {
      label: "Closure time",
      value: metricValue(data.closure_time_median_s, (value) => minutes(value) ?? "—"),
      note: "Median creation to closure.",
      definition: data.closure_time_median_s.definition,
    },
    {
      label: "Evidence retrieval time",
      value: metricValue(data.evidence_retrieval_median_s, (value) => minutes(value) ?? "—"),
      note: "Not recorded by the current data model.",
      definition: data.evidence_retrieval_median_s.definition,
    },
  ];
}

export function ReportsPage() {
  const { user } = useAuth();
  const [from, setFrom] = useState(isoInput(initialFrom));
  const [to, setTo] = useState(isoInput(initialTo));
  const [site, setSite] = useState("all");
  const [data, setData] = useState<ReportData | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const siteNames = useMemo(() => new Map((user?.sites ?? []).map((item) => [item.id, item.name])), [user?.sites]);
  const filters = useMemo(() => requestParams(from, to, site), [from, to, site]);

  useEffect(() => {
    let active = true;
    const query = filters.toString();
    const suffix = query ? `?${query}` : "";
    const incidentParams = new URLSearchParams(filters);
    incidentParams.set("limit", "100");
    setLoading(true);
    setError("");
    void Promise.all([
      apiRequest<MetricsResponse>(`/api/reports/metrics${suffix}`),
      apiRequest<QualityResponse>(`/api/reports/quality${suffix}`),
      apiRequest<FunnelResponse>(`/api/reports/funnel${suffix}`),
      apiRequest<{ incidents: IncidentRow[] }>(`/api/incidents?${incidentParams.toString()}`),
    ]).then(([metrics, quality, funnel, incidentResponse]) => {
      if (!Array.isArray(incidentResponse.incidents)) throw new Error("The incident service returned invalid report data.");
      if (active) setData({ metrics, quality, funnel, incidents: incidentResponse.incidents });
    }).catch((reason: unknown) => {
      if (active) setError(reason instanceof Error ? reason.message : "Could not load reports.");
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [filters]);

  const metrics = data ? reportMetrics(data.metrics) : [];
  const records = data?.incidents ?? [];
  const exportCsv = async () => {
    setExporting(true);
    setError("");
    try {
      const query = filters.toString();
      const response = await fetch(`/api/reports/export.csv${query ? `?${query}` : ""}`, { credentials: "same-origin" });
      if (!response.ok) throw new Error(`Could not export reports (HTTP ${response.status}).`);
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `cybersoul-reports-${from || "all"}-to-${to || "all"}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not export reports.");
    } finally {
      setExporting(false);
    }
  };

  return <main className="reports-page">
    <header className="reports-heading page-heading"><div><h1>Reports</h1><p>Operational metrics from recorded incidents and actions.</p><span className="prototype-badge"><span aria-hidden="true" />Backend data</span></div><div className="reports-filters">
      <label><span>From</span><input type="date" aria-label="Start date" value={from} max={to || undefined} onChange={(event) => setFrom(event.target.value)} /></label>
      <label><span>To</span><input type="date" aria-label="End date" value={to} min={from || undefined} onChange={(event) => setTo(event.target.value)} /></label>
      <label><span>Site</span><Select aria-label="Site" value={site} onChange={(event) => setSite(event.currentTarget.value)}><option value="all">All sites</option>{(user?.sites ?? []).map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</Select></label>
      <Button variant="primary" disabled={exporting} onClick={() => void exportCsv()}><Download size={15} />{exporting ? "Exporting…" : "Export CSV"}</Button>
    </div></header>
    {error && <p className="evidence-inline-error" role="alert">{error}</p>}
    {loading && !data && <p role="status">Loading report data…</p>}
    {data && <>
      <section className="reports-section" aria-labelledby="operational-heading"><div className="reports-section__heading"><div><h2 id="operational-heading">Operational metrics</h2><p>Calculated from backend incident and action records.</p></div></div><div className="report-metrics">{metrics.map((metric) => <MetricCard key={metric.label} metric={metric} />)}</div></section>
      <div className="reports-grid">
        <section className="reports-section report-panel" aria-labelledby="quality-heading"><div className="reports-section__heading"><div><h2 id="quality-heading">Alert quality</h2><p>Operator review labels—not model accuracy.</p></div></div><div className="report-quality-summary">{labels.map((label) => <span key={label}><Badge variant={label === "false_positive" ? "false-positive" : label} /> <strong>{data.quality.labels[label].count ?? "—"}</strong></span>)}</div><Quality data={data.quality} /></section>
        <section className="reports-section report-panel" aria-labelledby="funnel-heading"><div className="reports-section__heading"><div><h2 id="funnel-heading">Response funnel</h2><p>Current stage counts and recorded median stage time.</p></div></div><Funnel data={data.funnel} /></section>
      </div>
      <section className="reports-section report-panel report-export" aria-labelledby="export-heading"><div className="reports-section__heading"><div><h2 id="export-heading">Export preview</h2><p>Latest {records.length} incidents in this range; export includes the full filtered result.</p></div><Button variant="secondary" size="sm" disabled={exporting} onClick={() => void exportCsv()}><Download size={14} />Download CSV</Button></div>
        {records.length === 0 ? <EmptyState title="No data for this period" description="Change the date range or site filter to view incidents." /> : <div className="report-table-scroll"><Table className="report-table"><TableHead><TableRow><TableHeader>Incident</TableHeader><TableHeader>Created</TableHeader><TableHeader>Site</TableHeader><TableHeader>Type</TableHeader><TableHeader>Status</TableHeader><TableHeader>Review label</TableHeader><TableHeader>Owner</TableHeader></TableRow></TableHead><TableBody>{records.map((item) => <TableRow key={item.id}><TableCell><span className="mono-text">{item.id}</span></TableCell><TableCell><time dateTime={item.created_at}>{fullDate(item.created_at)}</time></TableCell><TableCell>{siteNames.get(item.site_id) ?? "Unknown site"}</TableCell><TableCell>{item.type}</TableCell><TableCell>{item.status}</TableCell><TableCell>{item.review_label ? labelNames[item.review_label] : "Unlabeled"}</TableCell><TableCell>{item.owner_user_id ?? "Unassigned"}</TableCell></TableRow>)}</TableBody></Table></div>}
      </section>
    </>}
  </main>;
}
