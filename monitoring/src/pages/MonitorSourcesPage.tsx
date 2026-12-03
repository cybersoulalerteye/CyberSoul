import { useEffect, useMemo, useState } from "react";
import { ArrowLeft, RefreshCw } from "lucide-react";
import { Link } from "react-router-dom";
import { Button, DataProvenanceBadge, EmptyState, Select } from "@frontend/components/ui";
import { initialMockEvidence } from "@frontend/data/evidenceMock";
import { getMockIncidentStore } from "@frontend/data/incidentsMock";
import { initialSites, initialSources } from "@frontend/data/sourcesMock";
import { PipelineBoundaryNotice, SourceHealthBadge } from "@monitoring/components/MonitoringTrust";

type Health = "active" | "stale" | "offline" | "not-configured";
type SourceHealth = (typeof initialSources)[number] & { site: string; health: Health; lastFrame: string | null; age: number | null; fps: string; queue: number; logs: string[] };
const stateOrder: Record<Health, number> = { stale: 0, offline: 1, active: 2, "not-configured": 3 };
const timeFmt = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });
function formatAge(seconds: number | null) { if (seconds === null) return "—"; if (seconds < 60) return `${seconds}s`; return `${Math.floor(seconds / 60)}m ${seconds % 60}s`; }

function createHealth(now: number): SourceHealth[] {
  return initialSources.map((source, index) => {
    const testPassed = source.test_record?.passed === true;
    const health: Health = testPassed ? (index === 0 ? "active" : "stale") : source.status === "unsupported" ? "offline" : source.status === "testing" ? "stale" : "not-configured";
    const age = health === "active" ? 18 : health === "stale" ? 95 + index * 14 : health === "offline" ? 12 * 60 : null;
    const lastFrame = age === null ? null : new Date(now - age * 1000).toISOString();
    const related = initialMockEvidence.filter((record) => record.source_name === source.label);
    const queue = related.filter((record) => record.status === "queued" || record.status === "processing").length;
    const logs = related.flatMap((record) => record.processing_log.map((message) => `${record.id}: ${message}`)).slice(-20);
    return { ...source, site: initialSites.find((site) => site.id === source.site_id)?.name || "Unknown site", health, lastFrame, age, fps: health === "active" ? "12.3" : "—", queue, logs };
  });
}

function DetailDrawer({ source, onClose }: { source: SourceHealth | null; onClose: () => void }) {
  if (!source) return null;
  const incidentLinks = getMockIncidentStore().filter((incident) => incident.source_name === source.label);
  const bars = Array.from({ length: 12 }, (_, index) => source.health === "active" ? 3 + ((index * 5 + source.id.length) % 9) : source.health === "stale" ? (index % 4 === 0 ? 2 : 0) : 0);
  return <div className="monitor-source-overlay" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}><aside className="monitor-source-drawer" role="dialog" aria-modal="true" aria-labelledby="source-drawer-title"><header><div><h2 id="source-drawer-title">{source.label}</h2><p>{source.site} · {source.kind} · {source.make} {source.model}</p></div><Button variant="ghost" aria-label="Close source details" onClick={onClose}>×</Button></header><div className="monitor-source-drawer__body"><div className="monitor-frame-heading"><h3>Recent frames</h3><span>Not live video</span></div><p className="monitor-frame-boundary">Recent frames, not live video. Thumbnails are unavailable until authorization-checked frame delivery is implemented.</p><div className="monitor-frame-strip">{Array.from({ length: 5 }, (_, index) => <div className="monitor-frame-placeholder" key={index}><span>Frame {index + 1}</span><small>{source.lastFrame ? timeFmt.format(new Date(new Date(source.lastFrame).getTime() - index * 15_000)) : "No frame"}</small></div>)}</div><section><h3>Processing log</h3>{source.logs.length ? <ol className="monitor-processing-log">{source.logs.map((line, index) => <li key={`${index}-${line}`}>{line}</li>)}</ol> : <p className="monitor-drawer-muted">No processing events recorded for this source.</p>}</section><section><h3>Queue depth · last hour</h3><div className="monitor-queue-chart" role="img" aria-label="Mock queue depth for the last hour, sampled at five minute intervals">{bars.map((value, index) => <span key={index} title={`${60 - index * 5} minutes ago: ${value} jobs`} style={{ height: `${Math.max(3, value * 8)}px` }} />)}</div><div className="monitor-chart-axis"><span>60m ago</span><span>Now</span></div></section><Link className="button button--secondary" to={`/incidents?site=${encodeURIComponent(source.site)}`} onClick={onClose}>View linked incidents ({incidentLinks.length})</Link></div></aside></div>;
}

export function MonitorSourcesPage() {
  const [status, setStatus] = useState("all"); const [sortAge, setSortAge] = useState<"desc" | "asc">("desc"); const [selected, setSelected] = useState<SourceHealth | null>(null); const [lastUpdated, setLastUpdated] = useState(Date.now()); const [now, setNow] = useState(Date.now()); const [paused, setPaused] = useState(false); const [hidden, setHidden] = useState(document.hidden);
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(timer); }, []);
  useEffect(() => { const onVisibility = () => setHidden(document.hidden); document.addEventListener("visibilitychange", onVisibility); return () => document.removeEventListener("visibilitychange", onVisibility); }, []);
  useEffect(() => { if (paused || hidden) return; const timer = window.setInterval(() => setLastUpdated(Date.now()), 15_000); return () => window.clearInterval(timer); }, [paused, hidden]);
  const all = useMemo(() => createHealth(lastUpdated), [lastUpdated]);
  const filtered = useMemo(() => all.filter((source) => status === "all" || source.health === status).sort((a, b) => {
    const rank = stateOrder[a.health] - stateOrder[b.health];
    if (rank) return rank;
    return sortAge === "desc" ? (b.age ?? 0) - (a.age ?? 0) : (a.age ?? 0) - (b.age ?? 0);
  }), [all, status, sortAge]);
  const counts = { active: all.filter((s) => s.health === "active").length, stale: all.filter((s) => s.health === "stale").length, offline: all.filter((s) => s.health === "offline").length, "not-configured": all.filter((s) => s.health === "not-configured").length };
  const refresh = () => setLastUpdated(Date.now());
  return <main className="monitor-sources-page"><header className="monitor-source-heading"><div><div className="monitor-title-row"><h1>Source health</h1><DataProvenanceBadge kind="Mock" /></div><p>Recorded and processed video health. Live camera connectivity is not established here.</p><div className="monitor-source-boundary">Source health reflects recorded/processed video. Live camera connectivity (RTSP/ONVIF) is not established and is tracked separately in <Link to="/security/integrations">Security → Integrations</Link>.</div></div><div className="monitor-source-actions"><span>Last updated: {Math.floor((now - lastUpdated) / 1000)}s ago</span>{now - lastUpdated > 30_000 && <span className="monitor-stale-data" role="status"><i />Data may be stale</span>}<Button variant="ghost" onClick={() => setPaused((value) => !value)}>{paused ? "Resume updates" : "Pause updates"}</Button><Button variant="ghost" onClick={refresh}><RefreshCw size={15} />Refresh</Button></div></header>
    <PipelineBoundaryNotice />
    {counts.offline > 0 && <div className="monitor-source-warning" role="status">{counts.offline} source{counts.offline === 1 ? "" : "s"} offline. Check processing logs.</div>}
    {counts.active === all.length && all.length > 0 && <p className="monitor-all-active">All sources healthy.</p>}
    <section className="monitor-source-card"><div className="monitor-source-toolbar"><div className="monitor-source-summary"><span><i className="monitor-source-dot--active" />{counts.active} Active</span><span><i className="monitor-source-dot--stale" />{counts.stale} Stale</span><span><i className="monitor-source-dot--offline" />{counts.offline} Offline</span><span><i className="monitor-source-dot--not-configured" />{counts["not-configured"]} Not configured</span></div><label className="monitor-source-filter">Filter status<Select aria-label="Filter source status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="all">All</option><option value="active">Active</option><option value="stale">Stale</option><option value="offline">Offline</option><option value="not-configured">Not configured</option></Select></label></div>
      {all.length === 0 ? <EmptyState title="No sources configured" description="Add sources in Sources & Sites." action={<Link className="button button--primary button--sm" to="/sources">Add sources</Link>} /> : <div className="monitor-source-table-wrap"><table className="monitor-source-table"><thead><tr><th scope="col">Source</th><th scope="col">Site</th><th scope="col">Type</th><th scope="col">Last frame</th><th scope="col"><button type="button" className="monitor-sort-button" onClick={() => setSortAge((value) => value === "desc" ? "asc" : "desc")}>Age {sortAge === "desc" ? "↓" : "↑"}</button></th><th scope="col">Inference FPS</th><th scope="col">Queue</th><th scope="col">Status</th></tr></thead><tbody>{filtered.map((source) => <tr key={source.id} tabIndex={0} onClick={() => setSelected(source)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelected(source); } }}><td><strong>{source.label}</strong><small>{source.make} {source.model}</small></td><td>{source.site}</td><td>{source.kind}</td><td>{source.lastFrame ? <time dateTime={source.lastFrame}>{timeFmt.format(new Date(source.lastFrame))}</time> : "—"}</td><td>{formatAge(source.age)}</td><td>{source.fps}</td><td>{source.queue}</td><td><SourceHealthBadge status={source.health.replace("-", "_") as "active" | "stale" | "offline" | "not_configured"} /></td></tr>)}</tbody></table></div>}
      <p className="monitor-source-thresholds">Active: frame ≤60s and processing succeeds · Stale: 60s–10m · Offline: &gt;10m or repeated failures · Not configured: no processing pipeline</p>
    </section><DetailDrawer source={selected} onClose={() => setSelected(null)} /></main>;
}
