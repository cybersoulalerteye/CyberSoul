import { useEffect, useMemo, useState } from "react";
import { Activity, RefreshCw, Siren } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge, Button, DataProvenanceBadge, EmptyState, Skeleton } from "../components/ui";
import { getMockIncidentStore } from "../data/incidentsMock";
import type { IncidentSummary } from "../data/incidentsMock";
import { initialMockEvidence } from "../data/evidenceMock";
import { initialSources, initialSites } from "../data/sourcesMock";
import { getMockDashboardSummary } from "../data/dashboardMock";

type PipelineState = "active" | "stale" | "offline" | "not-configured";
const statuses = ["new", "assigned", "acknowledged", "investigating", "escalated"] as const;
const priorityRank = { high: 3, medium: 2, low: 1 };
const priorityText = { high: "High", medium: "Medium", low: "Low" };
const stateLabel: Record<PipelineState, string> = { active: "Active", stale: "Stale", offline: "Offline", "not-configured": "Not configured" };
const time = new Intl.DateTimeFormat("en", { hour: "2-digit", minute: "2-digit", hour12: false });
const fullTime = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });
const ageSeconds = (iso: string) => Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
const ago = (seconds: number) => seconds < 60 ? `${seconds}s ago` : `${Math.floor(seconds / 60)}m ago`;

function PipelineQueue({ running, queued, failed }: { running: number; queued: number; failed: number }) {
  return <div className="monitor-job-counts"><span><i className="monitor-dot monitor-dot--running" />{running} running</span><span><i className="monitor-dot monitor-dot--queued" />{queued} queued</span><span><i className="monitor-dot monitor-dot--failed" />{failed} failed</span></div>;
}

function QueueRows({ incidents }: { incidents: IncidentSummary[] }) {
  if (!incidents.length) return <EmptyState icon={<Siren size={20} />} title="No incidents need attention" description="The active incident queue is clear." action={<Link className="button button--secondary button--sm" to="/incidents">View incidents</Link>} />;
  return <div className="monitor-queue-table-wrap"><table className="monitor-queue-table"><thead><tr><th scope="col">Time</th><th scope="col">Site</th><th scope="col">Type</th><th scope="col">Priority</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Action</span></th></tr></thead><tbody>{incidents.map((incident) => <tr key={incident.id}><td><time dateTime={incident.created_at}>{time.format(new Date(incident.created_at))}</time></td><td>{incident.site_name}</td><td><span>{incident.type}</span><small>{incident.id}</small></td><td><span className={`monitor-priority monitor-priority--${incident.priority}`}><i />{priorityText[incident.priority]}</span></td><td><Badge variant={incident.status} /></td><td><Link className="text-link" to={`/incidents/${encodeURIComponent(incident.id)}`}>Review</Link></td></tr>)}</tbody></table></div>;
}

export function MonitorPage() {
  const [lastPoll, setLastPoll] = useState(Date.now());
  const [countdown, setCountdown] = useState(10);
  const [paused, setPaused] = useState(false);
  const [hidden, setHidden] = useState(document.hidden);
  const [loading, setLoading] = useState(true);
  const [, forceRefresh] = useState(0);
  useEffect(() => { const timer = window.setTimeout(() => setLoading(false), 300); return () => window.clearTimeout(timer); }, []);
  useEffect(() => {
    const visibility = () => setHidden(document.hidden);
    document.addEventListener("visibilitychange", visibility);
    return () => document.removeEventListener("visibilitychange", visibility);
  }, []);
  useEffect(() => {
    if (paused || hidden) return;
    const timer = window.setInterval(() => setCountdown((value) => {
      if (value <= 1) { setLastPoll(Date.now()); forceRefresh((n) => n + 1); return 10; }
      return value - 1;
    }), 1000);
    return () => window.clearInterval(timer);
  }, [paused, hidden]);
  const incidents = getMockIncidentStore();
  const active = useMemo(() => incidents.filter((item) => statuses.includes(item.status as (typeof statuses)[number])), [incidents, lastPoll]);
  const queue = useMemo(() => active.filter((item) => item.review_label === null || item.priority === "high" || item.status === "escalated").sort((a, b) => priorityRank[b.priority] - priorityRank[a.priority] || a.created_at.localeCompare(b.created_at)).slice(0, 10), [active]);
  const awaiting = incidents.filter((item) => item.review_label === null && item.status !== "closed").length;
  const jobs = { running: initialMockEvidence.filter((item) => item.status === "processing").length, queued: initialMockEvidence.filter((item) => item.status === "queued").length, failed: initialMockEvidence.filter((item) => item.status === "failed").length };
  const pipelines = initialSources.map((source, index) => {
    const site = initialSites.find((item) => item.id === source.site_id);
    const testedActive = source.status === "supported" && source.test_record?.passed === true;
    const state: PipelineState = testedActive ? (index === 0 ? "active" : "stale") : source.status === "unsupported" ? "offline" : source.status === "testing" ? "stale" : "not-configured";
    const frame = new Date(Date.now() - (state === "active" ? 18 : state === "stale" ? 95 : 3600) * 1000).toISOString();
    return { ...source, site: site?.name || "Unknown site", state, frame, fps: state === "active" ? "12.3" : "—" };
  });
  const inferenceTimes = pipelines.filter((source) => source.state === "active").map((source) => source.frame).sort();
  const latestInference = inferenceTimes.length ? inferenceTimes[inferenceTimes.length - 1] : null;
  const pipelineDown = !latestInference || ageSeconds(latestInference) > 60;
  const rag = active.some((item) => item.priority === "high" && item.status === "escalated") ? "red" : active.length > 0 || awaiting > 0 || pipelineDown ? "amber" : "green";
  const ragLine = active.length === 0 ? "No active incidents. Queue is clear." : `${awaiting} incidents awaiting verification · ${active.filter((item) => item.status === "escalated").length} escalated.`;
  const activity = getMockDashboardSummary("today", "all").activity.slice(0, 15);
  const staleData = Date.now() - lastPoll > 30000;
  const refresh = () => { setLoading(false); setLastPoll(Date.now()); setCountdown(10); forceRefresh((n) => n + 1); };
  return <main className="monitor-page" onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}>
    <header className="monitor-header"><div><div className="monitor-title-row"><h1>Live Operations</h1><DataProvenanceBadge kind="Mock" /></div><p>Operational queue and pipeline status.</p></div><div className="monitor-refresh">{staleData && <span className="monitor-stale-data"><i />Data may be stale</span>}<span className="monitor-countdown">Refresh in {countdown}s</span><Button variant="ghost" onClick={refresh}><RefreshCw size={15} />Refresh now</Button></div></header>
    <section className={`monitor-priority-banner monitor-priority-banner--${rag}`} aria-live="polite"><span className="monitor-rag"><i />{rag.toUpperCase()} · {rag === "red" ? "Critical" : rag === "amber" ? "Elevated" : "Normal"}</span><div><strong>Shift lead: Priya M. · 06:00–14:00</strong><p>{ragLine}</p></div><span className="monitor-as-of">Updated {ago(Math.max(0, Math.floor((Date.now() - lastPoll) / 1000)))}</span></section>
    {pipelineDown && <div className="monitor-pipeline-down" role="status"><strong>Pipeline offline</strong><span>No verified successful inference is available.</span><Link to="/sources">Review sources</Link></div>}
    <section className="monitor-signals" aria-label="Golden signals">{loading ? Array.from({ length: 4 }, (_, i) => <article className="monitor-signal" key={i}><Skeleton width="60%" height="14px" /><Skeleton width="35%" height="30px" /><Skeleton width="75%" height="12px" /></article>) : <><Link className="monitor-signal" to="/incidents?status=open"><span>Active incidents <i title="Incidents in New, Assigned, Acknowledged, Investigating, or Escalated.">ⓘ</i></span><strong className={active.some((item) => item.priority === "high") ? "is-critical" : ""}>{active.length}</strong><small>Open operational incidents</small></Link><Link className="monitor-signal" to="/incidents?review=unreviewed"><span>Awaiting verification <i title="Incidents with no review label and status other than Closed.">ⓘ</i></span><strong>{awaiting}</strong><small>No reviewed label yet</small></Link><Link className="monitor-signal" to="/monitor/jobs"><span>Detection jobs <i title="Counts of processing jobs in Processing, Queued, and Failed states.">ⓘ</i></span><strong>{jobs.running} / {jobs.queued} / {jobs.failed}</strong><small>Running / queued / failed</small></Link><Link className="monitor-signal" to="/sources"><span>Pipeline health <i title="Time since the last successful inference on any verified source.">ⓘ</i></span><strong className={pipelineDown ? "is-critical" : ""}>{latestInference ? ago(ageSeconds(latestInference)) : "Offline"}</strong><small>{latestInference ? fullTime.format(new Date(latestInference)) : "No successful inference recorded"}</small></Link></>}</section>
    <div className="monitor-main-grid"><section className="monitor-panel"><div className="monitor-panel-heading"><div><h2>Live incident queue</h2><p>Latest incidents needing attention, prioritized by severity and age.</p></div><Link className="text-link" to="/incidents">All incidents</Link></div>{loading ? <div className="monitor-skeleton-rows">{Array.from({ length: 5 }, (_, i) => <div key={i}><Skeleton width="12%" /><Skeleton width="20%" /><Skeleton width="24%" /><Skeleton width="15%" /><Skeleton width="14%" /></div>)}</div> : <QueueRows incidents={queue} />}</section>
      <section className="monitor-panel"><div className="monitor-panel-heading"><div><h2>Pipeline status</h2><p>Source frame freshness and inference availability.</p></div><Link className="text-link" to="/sources">Sources</Link></div>{pipelines.length ? <div className="monitor-pipeline-list">{pipelines.map((source) => <article key={source.id}><div><strong>{source.label}</strong><small>{source.site}</small></div><span title={fullTime.format(new Date(source.frame))}>{source.state === "not-configured" ? "—" : ago(ageSeconds(source.frame))}</span><span>{source.fps}</span><span className={`monitor-source-state monitor-source-state--${source.state}`}><i />{stateLabel[source.state]}</span></article>)}</div> : <EmptyState icon={<Activity size={20} />} title="No sources configured" description="Add a source to begin monitoring." action={<Link className="button button--primary button--sm" to="/sources">Add a source</Link>} />}<div className="monitor-pipeline-legend"><span>Last frame</span><span>Inference FPS</span><span>Status</span></div></section></div>
    <section className="monitor-panel monitor-activity"><div className="monitor-panel-heading"><div><h2>Recent activity</h2><p>Latest activity events from the prototype audit feed.</p></div><Link className="text-link" to="/security/audit">Open audit log</Link></div>{activity.length ? <ol>{activity.map((event) => <li key={event.id}><time dateTime={event.timestamp} title={fullTime.format(new Date(event.timestamp))}>{time.format(new Date(event.timestamp))}</time><span><strong>{event.actor}</strong> {event.action} <b>{event.target}</b></span><span className="monitor-activity-site">{event.site}</span></li>)}</ol> : <p>No recent activity.</p>}</section>
  </main>;
}
