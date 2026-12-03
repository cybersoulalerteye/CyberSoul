import { useState } from "react";
import { Link } from "react-router-dom";
import { DataProvenanceBadge, EmptyState } from "@frontend/components/ui";
import { initialMockEvidence } from "@frontend/data/evidenceMock";

type ComponentHealth = { key: string; name: string; status: "unknown" | "healthy" | "degraded" | "down"; values: { label: string; value: string }[]; definition: string };
const recentCutoff = Date.now() - 24 * 60 * 60_000;
const timestamp = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });

function SparklineTable({ queue, throughput }: { queue: number[]; throughput: number[] }) {
  const rows = [{ name: "CPU", values: [] as number[] }, { name: "Memory", values: [] as number[] }, { name: "Queue depth", values: queue }, { name: "Processing throughput (jobs/min)", values: throughput }];
  return <div className="system-trend-table"><table><thead><tr><th scope="col">Metric · last 6h</th><th scope="col">Trend</th><th scope="col">Samples</th></tr></thead><tbody>{rows.map((row) => <tr key={row.name}><td>{row.name}</td><td>{row.values.length ? <span className="system-spark" aria-label={`Trend samples for ${row.name}`}>{row.values.map((value, index) => <i key={index} style={{ height: `${Math.max(3, value * 8)}px` }} />)}</span> : "Unknown"}</td><td>{row.values.length ? row.values.length : "Metrics not collected"}</td></tr>)}</tbody></table></div>;
}

export function MonitorSystemPage() {
  const [selectedError, setSelectedError] = useState<{ component: string; code: string; message: string; time: string } | null>(null);
  // The prototype profile shown throughout the app is Admin; production authorization must be backend-enforced.
  const currentRole = "Admin";
  const queued = initialMockEvidence.filter((item) => item.status === "queued" || item.status === "processing");
  const failedLastDay = initialMockEvidence.filter((item) => item.status === "failed" && new Date(item.uploaded_at).getTime() >= recentCutoff).map((item) => ({ component: "Evidence processing", code: "MEDIA_DECODE_FAILED", message: "Recorded evidence could not be decoded.", time: item.uploaded_at }));
  const components: ComponentHealth[] = [
    { key: "web", name: "Web application", status: "unknown", values: [{ label: "Response time", value: "Unknown" }], definition: "Requires a server-side health check; browser timing is not used as an infrastructure metric." },
    { key: "workers", name: "Processing workers", status: "unknown", values: [{ label: "Active / total", value: "Unknown" }, { label: "Worker queue depth", value: "Unknown" }], definition: "Worker heartbeat and per-worker queue depth are not collected in this prototype." },
    { key: "database", name: "Database", status: "unknown", values: [{ label: "Connection", value: "Unknown" }, { label: "Query latency p50 / p95", value: "Unknown" }, { label: "Storage used", value: "Unknown" }], definition: "Database connection, query latency, and storage metrics are not connected to this UI." },
    { key: "media", name: "Media storage", status: "unknown", values: [{ label: "Disk used / capacity", value: "Unknown" }, { label: "Write latency", value: "Unknown" }], definition: "Media storage capacity and write latency are not reported by a storage metrics service." },
    { key: "queue", name: "Processing queue", status: "unknown", values: [{ label: "Mock evidence jobs queued / processing", value: String(queued.length) }, { label: "Oldest mock job age", value: queued.length ? `${Math.floor((Date.now() - Math.min(...queued.map((job) => new Date(job.uploaded_at).getTime()))) / 60000)} min` : "Not enough data" }], definition: "Counts are derived from local prototype evidence records. They are not the actual worker queue depth." },
  ];
  const queueTrend: number[] = [];
  const throughput: number[] = [];
  if (currentRole !== "Admin") return <main className="system-page"><div className="system-forbidden"><h1>System health</h1><p>You don’t have access to infrastructure monitoring.</p></div></main>;
  return <main className="system-page"><header className="monitor-source-heading"><div><div className="monitor-title-row"><h1>System health</h1><DataProvenanceBadge kind="Mock" /><span className="security-environment">Prototype</span></div><p>Infrastructure diagnostics for technical administrators.</p></div><Link className="text-link" to="/monitor">Live Operations</Link></header><div className="system-prototype-note">Metrics not available. Check monitoring configuration. Infrastructure health APIs are not connected; Unknown means no measurement is available.</div>
    <section className="system-components"><h2>Component status</h2><div className="system-component-grid">{components.map((component) => <article className="system-component-card" key={component.key}><div className="system-component-heading"><h3>{component.name}</h3><span className="system-health-status" title={component.definition}><i />Unknown</span></div><dl>{component.values.map((value) => <div key={value.label}><dt>{value.label}</dt><dd>{value.value}</dd></div>)}</dl><p>{component.definition}</p></article>)}</div></section>
    <section className="system-panel"><div className="system-panel-heading"><div><h2>Recent errors</h2><p>Sanitized errors from the last 24 hours. No internal paths or secrets are shown.</p></div></div>{failedLastDay.length ? <div className="system-errors-table-wrap"><table><thead><tr><th scope="col">Time</th><th scope="col">Component</th><th scope="col">Error code</th><th scope="col">Count</th><th scope="col">Last seen</th></tr></thead><tbody>{failedLastDay.map((error, i) => <tr key={`${error.code}-${i}`} tabIndex={0} onClick={() => setSelectedError(error)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelectedError(error); } }}><td><time dateTime={error.time}>{timestamp.format(new Date(error.time))}</time></td><td>{error.component}</td><td>{error.code}</td><td>1</td><td><time dateTime={error.time}>{timestamp.format(new Date(error.time))}</time></td></tr>)}</tbody></table></div> : <EmptyState title="No recent errors" description="No failed evidence processing jobs were recorded in the last 24 hours." />}</section>
    <section className="system-panel"><div className="system-panel-heading"><div><h2>Resource trends · last 6h</h2><p>Host CPU, memory, and infrastructure samples are not collected.</p></div></div><SparklineTable queue={queueTrend} throughput={throughput} /></section>
    {selectedError && <div className="system-error-overlay" role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) setSelectedError(null); }}><aside className="system-error-drawer" role="dialog" aria-modal="true" aria-labelledby="system-error-title"><header><h2 id="system-error-title">Error details</h2><button type="button" aria-label="Close error details" onClick={() => setSelectedError(null)}>×</button></header><dl><div><dt>Component</dt><dd>{selectedError.component}</dd></div><div><dt>Error code</dt><dd>{selectedError.code}</dd></div><div><dt>Message</dt><dd>{selectedError.message}</dd></div><div><dt>Occurred</dt><dd>{timestamp.format(new Date(selectedError.time))}</dd></div></dl></aside></div>}
  </main>;
}
