import { useCallback, useEffect, useState } from "react";
import { Activity, RefreshCw, Siren } from "lucide-react";
import { Link } from "react-router-dom";
import { apiRequest } from "@frontend/api/client";
import { Badge, Button, DataProvenanceBadge, EmptyState, Skeleton, SourceStatusBadge } from "@frontend/components/ui";
import type { IncidentStatus, ReviewLabel } from "@frontend/components/ui";
import { RAGStatusBanner, PipelineBoundaryNotice, LiveDot, MetricWithDefinition } from "@monitoring/components/MonitoringTrust";

type MonitorOverview = {
  generated_at: string;
  rag_status: "green" | "amber" | "red";
  counts: {
    active_incidents: number;
    awaiting_verification: number;
    escalated: number;
    jobs_processing: number;
    jobs_queued: number;
    jobs_failed: number;
  };
  incident_queue: Array<{
    id: string;
    created_at: string;
    site_name: string;
    source_name: string;
    type: string;
    priority: "high" | "medium" | "low";
    status: IncidentStatus;
    review_label: ReviewLabel | null;
  }>;
  sources: Array<{
    id: string;
    label: string;
    site_name: string;
    integration_status: "planned" | "testing" | "supported" | "unsupported";
  }>;
  activity: Array<{
    id: string;
    timestamp: string;
    actor: string;
    action: string;
    object_label: string;
  }>;
  runtime_telemetry: { available: boolean; message: string };
};

const time = new Intl.DateTimeFormat("en", { hour: "2-digit", minute: "2-digit", hour12: false });
const fullTime = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });
const label = (value: string) => value.replace(/_/g, " ");

function QueueRows({ incidents }: { incidents: MonitorOverview["incident_queue"] }) {
  if (!incidents.length) return <EmptyState icon={<Siren size={20} />} title="No incidents need attention" description="There are no active incident records in your permitted sites." action={<Link className="button button--secondary button--sm" to="/incidents">View incidents</Link>} />;
  return <div className="monitor-queue-table-wrap"><table className="monitor-queue-table"><thead><tr><th scope="col">Time</th><th scope="col">Site</th><th scope="col">Type</th><th scope="col">Priority</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Action</span></th></tr></thead><tbody>{incidents.map((incident) => <tr key={incident.id}><td><time dateTime={incident.created_at} title={fullTime.format(new Date(incident.created_at))}>{time.format(new Date(incident.created_at))}</time></td><td>{incident.site_name}</td><td><span>{label(incident.type)}</span><small>{incident.id}</small></td><td><span className={`monitor-priority monitor-priority--${incident.priority}`}><i />{incident.priority[0].toUpperCase() + incident.priority.slice(1)}</span></td><td><Badge variant={incident.status} /></td><td><Link className="text-link" to={`/incidents/${encodeURIComponent(incident.id)}`}>Review</Link></td></tr>)}</tbody></table></div>;
}

export function MonitorPage() {
  const [overview, setOverview] = useState<MonitorOverview | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [lastPoll, setLastPoll] = useState(0);
  const [countdown, setCountdown] = useState(10);
  const [paused, setPaused] = useState(false);
  const [hidden, setHidden] = useState(document.hidden);

  const refresh = useCallback(async () => {
    try {
      setError("");
      const next = await apiRequest<MonitorOverview>("/api/monitor/overview");
      setOverview(next);
      setLastPoll(Date.now());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The monitoring data could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    const visibility = () => setHidden(document.hidden);
    document.addEventListener("visibilitychange", visibility);
    return () => document.removeEventListener("visibilitychange", visibility);
  }, []);
  useEffect(() => {
    if (paused || hidden) return;
    const timer = window.setInterval(() => {
      setCountdown((value) => {
        if (value <= 1) { void refresh(); return 10; }
        return value - 1;
      });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [paused, hidden, refresh]);

  const counts = overview?.counts;
  const staleData = lastPoll > 0 && Date.now() - lastPoll > 30000;
  const retry = () => { setCountdown(10); void refresh(); };

  return <main className="monitor-page">
    <header className="monitor-header"><div><div className="monitor-title-row"><h1>Live Operations</h1>{overview && <DataProvenanceBadge kind="Live data" />}</div><p>Operational records from the backend database.</p></div><div className="monitor-refresh">{overview && <span className="monitor-updated">Updated {fullTime.format(new Date(overview.generated_at))}</span>}{staleData && <span className="monitor-stale-data"><i />Data may be stale</span>}{paused ? <span className="monitor-updates-paused">Updates paused</span> : <LiveDot status="polling" />}<span className="monitor-countdown">Refresh in {countdown}s</span><Button variant="ghost" onClick={() => setPaused((value) => !value)}>{paused ? "Resume updates" : "Pause updates"}</Button><Button variant="ghost" onClick={retry}><RefreshCw size={15} />Refresh now</Button></div></header>
    {error && <div className="monitor-load-error" role="alert"><span>{overview ? "Refresh failed; showing the last successful database response." : error}</span><Button size="sm" variant="secondary" onClick={retry}>Retry</Button></div>}
    {overview && <>
      <RAGStatusBanner status={overview.rag_status} text={`${counts?.active_incidents} active · ${counts?.awaiting_verification} awaiting verification · ${counts?.escalated} escalated.`} />
      <PipelineBoundaryNotice />
      <div className="monitor-telemetry-note" role="note">{overview.runtime_telemetry.message} Source integration status below is not camera or processing health.</div>
    </>}
    <section className="monitor-signals" aria-label="Operational counts">{loading && !overview ? Array.from({ length: 4 }, (_, i) => <article className="monitor-signal" key={i}><Skeleton width="60%" height="14px" /><Skeleton width="35%" height="30px" /><Skeleton width="75%" height="12px" /></article>) : overview && counts ? <><div className="monitor-signal"><MetricWithDefinition label="Active incidents" value={counts.active_incidents} definition="Database incidents in New, Assigned, Acknowledged, Investigating, or Escalated status." href="/incidents?status=open" /><small>Current records in your permitted sites</small></div><div className="monitor-signal"><MetricWithDefinition label="Awaiting verification" value={counts.awaiting_verification} definition="Database incidents with no review label and status other than Closed." href="/incidents?review=unreviewed" /><small>Records with no review label</small></div><div className="monitor-signal"><MetricWithDefinition label="Detection jobs" value={`${counts.jobs_processing} / ${counts.jobs_queued} / ${counts.jobs_failed}`} definition="Database processing jobs in Processing, Queued, and Failed states, scoped to your permitted sites." href="/monitor/jobs" /><small>Processing / queued / failed</small></div><div className="monitor-signal"><MetricWithDefinition label="Runtime telemetry" value="Not collected" definition="The current backend does not store worker heartbeats, last-frame timestamps, or inference FPS." /><small>Frame and inference health unavailable</small></div></> : <article className="monitor-signal"><strong>Operational data unavailable</strong><small>Retry to reconnect to the backend.</small></article>}</section>
    <div className="monitor-main-grid"><section className="monitor-panel"><div className="monitor-panel-heading"><div><h2>Live incident queue</h2><p>Current database incidents needing attention, prioritized by severity and age.</p></div><Link className="text-link" to="/incidents">All incidents</Link></div>{loading && !overview ? <div className="monitor-skeleton-rows">{Array.from({ length: 5 }, (_, i) => <div key={i}><Skeleton width="12%" /><Skeleton width="20%" /><Skeleton width="24%" /><Skeleton width="15%" /><Skeleton width="14%" /></div>)}</div> : overview ? <QueueRows incidents={overview.incident_queue} /> : <p className="monitor-empty-message">Incident records are unavailable until the backend responds.</p>}</section>
      <section className="monitor-panel"><div className="monitor-panel-heading"><div><h2>Configured sources</h2><p>Source records from the database; runtime health is not available.</p></div><Link className="text-link" to="/sources">Sources</Link></div>{overview?.sources.length ? <div className="monitor-source-list">{overview.sources.map((source) => <article key={source.id}><div><strong>{source.label}</strong><small>{source.site_name}</small></div><SourceStatusBadge status={source.integration_status} /></article>)}</div> : overview ? <EmptyState icon={<Activity size={20} />} title="No source records" description="There are no configured source records in your permitted sites." action={<Link className="button button--primary button--sm" to="/sources">Open sources</Link>} /> : <p className="monitor-empty-message">Source records are unavailable until the backend responds.</p>}</section></div>
    <section className="monitor-panel monitor-activity"><div className="monitor-panel-heading"><div><h2>Recent activity</h2><p>Recent operational events from the append-only audit log.</p></div><Link className="text-link" to="/security/audit">Open audit log</Link></div>{overview?.activity.length ? <ol>{overview.activity.map((event) => <li key={event.id}><time dateTime={event.timestamp} title={fullTime.format(new Date(event.timestamp))}>{time.format(new Date(event.timestamp))}</time><span><strong>{event.actor}</strong> {event.action} <b>{event.object_label}</b></span></li>)}</ol> : overview ? <p className="monitor-empty-message">No recorded operational activity yet.</p> : <p className="monitor-empty-message">Activity records are unavailable until the backend responds.</p>}</section>
  </main>;
}
