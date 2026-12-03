import { useMemo, useState } from "react";
import { Info } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge, DataProvenanceBadge, Select, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../components/ui";
import { initialMockIncidents, type IncidentSummary } from "../data/incidentsMock";
import { initialSites } from "../data/sourcesMock";

type LabelKey = "genuine" | "false-positive" | "duplicate" | "uncertain";
const labelNames: Record<LabelKey, string> = { genuine: "Genuine", "false-positive": "False positive", duplicate: "Duplicate", uncertain: "Uncertain" };
const labelKeys: LabelKey[] = ["genuine", "false-positive", "duplicate", "uncertain"];
const colors: Record<LabelKey, string> = { genuine: "#16a34a", "false-positive": "#dc2626", duplicate: "#64748b", uncertain: "#d97706" };
const dt = new Intl.DateTimeFormat("en", { dateStyle: "short", timeStyle: "short" });
const shortNumber = new Intl.NumberFormat("en", { maximumFractionDigits: 1 });
const sampleSeconds = (item: IncidentSummary, index: number) => item.review_label ? 25 + ((index * 47 + Number(item.id.slice(-2))) % 5100) : null;
const median = (values: number[]) => { if (!values.length) return null; const sorted = [...values].sort((a, b) => a - b); const middle = Math.floor(sorted.length / 2); return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2; };
const formatDuration = (seconds: number | null) => seconds === null ? "Not enough data" : seconds < 60 ? `${Math.round(seconds)}s` : `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`;
const buckets = [{ key: "under1", label: "<1 min", test: (s: number) => s < 60 }, { key: "1to5", label: "1–5 min", test: (s: number) => s >= 60 && s < 300 }, { key: "5to15", label: "5–15 min", test: (s: number) => s >= 300 && s < 900 }, { key: "15to60", label: "15–60 min", test: (s: number) => s >= 900 && s < 3600 }, { key: "over60", label: ">60 min", test: (s: number) => s >= 3600 }];
function Tip({ text }: { text: string }) { return <span className="quality-tip" title={text} aria-label={text} tabIndex={0}><Info size={13} /></span>; }
function Metric({ title, value, definition }: { title: string; value: string | number; definition: string }) { return <article className="quality-metric"><span>{title}<Tip text={definition} /></span><strong>{value}</strong></article>; }

export function MonitorQualityPage() {
  const endNow = new Date(); const startInitial = new Date(endNow.getTime() - 86400000);
  const [from, setFrom] = useState(startInitial.toISOString().slice(0, 10)); const [to, setTo] = useState(endNow.toISOString().slice(0, 10)); const [site, setSite] = useState("all");
  const records = useMemo(() => initialMockIncidents.filter((item) => { const created = new Date(item.created_at).getTime(); return created >= (from ? new Date(`${from}T00:00:00`).getTime() : -Infinity) && created <= (to ? new Date(`${to}T23:59:59.999`).getTime() : Infinity) && (site === "all" || item.site_name === site); }), [from, to, site]);
  const reviewed = records.filter((item) => item.review_label !== null);
  const labels = labelKeys.reduce((acc, key) => ({ ...acc, [key]: reviewed.filter((item) => item.review_label === key).length }), {} as Record<LabelKey, number>);
  const enriched = records.map((item, index) => ({ item, seconds: sampleSeconds(item, index) }));
  const verification = enriched.flatMap(({ seconds }) => seconds === null ? [] : [seconds]);
  const verifyMedian = median(verification);
  const backlog = records.filter((item) => item.review_label === null && Date.now() - new Date(item.created_at).getTime() > 15 * 60000).length;
  const genuineReviewed = reviewed.filter((item) => item.review_label === "genuine");
  const resolved = genuineReviewed.filter((item) => ["resolved", "closed"].includes(item.status));
  const closed = resolved.filter((item) => item.status === "closed");
  const funnel = [
    { label: "Created", count: records.length, time: null as number | null },
    { label: "Reviewed", count: reviewed.length, time: verifyMedian },
    { label: "Genuine", count: genuineReviewed.length, time: null },
    { label: "Resolved", count: Math.min(genuineReviewed.length, resolved.length), time: null },
    { label: "Closed", count: Math.min(resolved.length, closed.length), time: null },
  ];
  const previousRecords = initialMockIncidents.filter((item) => { const created = new Date(item.created_at).getTime(); const start = new Date(from || new Date(Date.now() - 86400000).toISOString().slice(0, 10) + "T00:00:00").getTime() - 86400000; const end = new Date(to ? `${to}T23:59:59.999` : Date.now()).getTime() - 86400000; return created >= start && created <= end && (site === "all" || item.site_name === site); });
  const previousCounts = labelKeys.reduce((acc, key) => ({ ...acc, [key]: previousRecords.filter((item) => item.review_label === key).length }), {} as Record<LabelKey, number>);
  const operators = useMemo(() => {
    const owners = new Map<string, IncidentSummary[]>();
    reviewed.forEach((item) => { if (item.owner_name) owners.set(item.owner_name, [...(owners.get(item.owner_name) || []), item]); });
    return [...owners].map(([name, items]) => ({ name, items, reviews: items.length, seconds: median(items.flatMap((item) => { const index = Number(item.id.slice(-2)); const value = sampleSeconds(item, index); return value === null ? [] : [value]; })), topLabel: labelKeys.map((key) => ({ key, n: items.filter((item) => item.review_label === key).length })).sort((a, b) => b.n - a.n)[0]?.key || "uncertain" as LabelKey })).sort((a, b) => b.reviews - a.reviews || a.name.localeCompare(b.name));
  }, [reviewed]);
  const maxBucket = Math.max(1, ...buckets.map((bucket) => verification.filter(bucket.test).length));
  const selectedFilter = `${from || "any date"} to ${to || "any date"}${site !== "all" ? ` · ${site}` : ""}`;
  return <main className="monitor-quality-page"><header className="monitor-source-heading"><div><div className="monitor-title-row"><h1>Alert quality (last 24h)</h1><DataProvenanceBadge kind="Mock" /></div><p>Review labels and verification timing · {selectedFilter}</p></div><Link className="text-link" to="/monitor">Live Operations</Link></header>
    <div className="quality-filters"><label>Site<Select aria-label="Filter by site" value={site} onChange={(e) => setSite(e.target.value)}><option value="all">All sites</option>{initialSites.map((s) => <option key={s.id}>{s.name}</option>)}<option>East Annex</option></Select></label><label>From<input aria-label="Start date" type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} /></label><label>To<input aria-label="End date" type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} /></label></div>
    {records.length > 0 && reviewed.length === 0 && <div className="quality-backlog-banner">{records.length} incidents awaiting verification. Review time not measured.</div>}{backlog > 10 && <div className="quality-backlog-banner">Backlog growing. {backlog} incidents are older than 15 minutes and unreviewed.</div>}
    <section className="quality-metrics"><Metric title="Verification time" value={formatDuration(verifyMedian)} definition="Median seconds from incident creation to first review label. Prototype timing values are synthetic." /><Metric title="Genuine rate" value={reviewed.length ? `${shortNumber.format(labels.genuine / reviewed.length * 100)}%` : "Not enough data"} definition="Genuine labels divided by all reviewed incidents. This is a review-label share, not model accuracy." /><Metric title="Duplicate rate" value={reviewed.length ? `${shortNumber.format(labels.duplicate / reviewed.length * 100)}%` : "Not enough data"} definition="Duplicate labels divided by all reviewed incidents." /><Metric title="Unreviewed backlog" value={backlog} definition="Incidents older than 15 minutes with no review label." /></section>
    <section className="quality-panel"><div className="quality-panel-heading"><div><h2>Review funnel</h2><p>Counts are nested and remain consistent through each stage.</p></div></div><div className="quality-funnel">{funnel.map((stage, index) => <div className="quality-funnel-stage" key={stage.label}><span>{stage.label}</span><div className="quality-funnel-bar"><i style={{ width: `${records.length ? stage.count / records.length * 100 : 0}%` }} /></div><strong>{stage.count}</strong><small>{index === 1 ? `Median ${formatDuration(stage.time)}` : index === 0 ? "—" : "—"}</small></div>)}</div>{records.length === 0 && <p className="quality-empty">No incidents in this period.</p>}</section>
    <div className="quality-grid"><section className="quality-panel"><div className="quality-panel-heading"><div><h2>Label distribution</h2><p>Review labels in the selected period.</p></div></div>{reviewed.length === 0 ? <p className="quality-empty">No incidents reviewed in this period.</p> : <><div className="quality-stacked-bar" role="img" aria-label="Stacked distribution of human review labels">{labelKeys.map((key) => labels[key] > 0 && <i key={key} style={{ width: `${labels[key] / reviewed.length * 100}%`, backgroundColor: colors[key] }} title={`${labelNames[key]}: ${labels[key]}`} />)}</div><div className="quality-label-list">{labelKeys.map((key) => { const previous = previousCounts[key]; const current = labels[key]; return <div key={key}><Badge variant={key} /><strong>{current}</strong><span>{shortNumber.format(current / reviewed.length * 100)}%</span><small>{previous ? `${current - previous > 0 ? "+" : ""}${current - previous} vs previous period` : "No previous-period labels"}</small></div>; })}</div></>}</section>
      <section className="quality-panel"><div className="quality-panel-heading"><div><h2>Verification time distribution</h2><p>Median bucket is highlighted.</p></div></div>{verification.length === 0 ? <p className="quality-empty">No review timings for this period.</p> : <div className="quality-bucket-list">{buckets.map((bucket) => { const count = verification.filter(bucket.test).length; const isMedian = verifyMedian !== null && bucket.test(verifyMedian); return <div className={isMedian ? "is-median" : ""} key={bucket.key}><span>{bucket.label}{isMedian && <small>Median</small>}</span><div><i style={{ width: `${count / maxBucket * 100}%` }} /></div><strong>{count}</strong></div>; })}</div>}</section></div>
    <section className="quality-panel quality-operators"><div className="quality-panel-heading"><div><h2>Operator activity</h2><p>Reviews and median verification time in the selected period.</p></div></div>{operators.length > 1 ? <div className="quality-table-wrap"><Table caption="Operator review activity"><TableHead><TableRow><TableHeader>Operator</TableHeader><TableHeader>Reviews today</TableHeader><TableHeader>Median verification time</TableHeader><TableHeader>Most common label</TableHeader></TableRow></TableHead><TableBody>{operators.map((operator) => <TableRow key={operator.name}><TableCell>{operator.name}</TableCell><TableCell>{operator.reviews}</TableCell><TableCell>{formatDuration(operator.seconds)}</TableCell><TableCell>{labelNames[operator.topLabel as LabelKey]}</TableCell></TableRow>)}</TableBody></Table></div> : <p className="quality-empty">{operators.length === 1 ? "Single operator this period." : "No operator reviews recorded."}</p>}</section>
    <aside className="quality-note"><strong>Review labels, not model accuracy</strong><p>These are review labels, not model accuracy. A false positive means an operator determined the incident was not genuine — it does not measure model error rate against ground truth.</p></aside>
  </main>;
}
