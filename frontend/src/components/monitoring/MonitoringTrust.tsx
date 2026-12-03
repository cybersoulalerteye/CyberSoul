import { AlertTriangle, CheckCircle2, CircleDot, Info, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

export type RAGStatus = "green" | "amber" | "red";
export type LiveStatus = "live" | "reconnecting" | "disconnected" | "polling";
export type SourceHealthStatus = "active" | "stale" | "offline" | "not_configured";
export type JobStatus = "queued" | "processing" | "completed" | "failed";

export function RAGStatusBanner({ status, text }: { status: RAGStatus; text: string }) {
  return <div className={`monitoring-rag-banner monitoring-rag-banner--${status}`} role="status"><span className="monitoring-rag-mark" aria-hidden="true" /><strong>{status.toUpperCase()}</strong><span>{text}</span></div>;
}

const liveLabels: Record<LiveStatus, string> = { live: "Live", reconnecting: "Reconnecting...", disconnected: "Disconnected", polling: "Polling" };
export function LiveDot({ status }: { status: LiveStatus }) {
  return <span className={`monitoring-live-dot monitoring-live-dot--${status}`} role="status"><i aria-hidden="true" />{liveLabels[status]}</span>;
}

const sourceLabels: Record<SourceHealthStatus, string> = { active: "Active", stale: "Stale", offline: "Offline", not_configured: "Not configured" };
const sourceTips: Record<SourceHealthStatus, string> = { active: "Frame received within 60 seconds and processing is succeeding.", stale: "Last frame is 60 seconds to 10 minutes old.", offline: "Last frame is older than 10 minutes or repeated processing failures occurred.", not_configured: "Source exists but no processing pipeline is assigned." };
export function SourceHealthBadge({ status }: { status: SourceHealthStatus }) {
  return <span className={`monitoring-source-health monitoring-source-health--${status}`} title={sourceTips[status]} aria-label={`${sourceLabels[status]}. ${sourceTips[status]}`} tabIndex={0}><i aria-hidden="true" />{sourceLabels[status]}</span>;
}

const jobLabels: Record<JobStatus, string> = { queued: "Queued", processing: "Processing", completed: "Completed", failed: "Failed" };
const jobTips: Record<JobStatus, string> = { queued: "Waiting for a worker.", processing: "Actively running frame extraction, detection, and rule evaluation.", completed: "Pipeline finished; incidents may have been created.", failed: "Pipeline error; no incidents were created from this job." };
export function JobStatusBadge({ status }: { status: JobStatus }) {
  const Icon = status === "failed" ? XCircle : status === "completed" ? CheckCircle2 : status === "processing" ? CircleDot : Info;
  return <span className={`monitoring-job-badge monitoring-job-badge--${status}`} title={jobTips[status]} aria-label={`${jobLabels[status]}. ${jobTips[status]}`} tabIndex={0}><Icon size={13} aria-hidden="true" />{jobLabels[status]}</span>;
}

export function MetricWithDefinition({ label, value, definition, detail, href }: { label: string; value: ReactNode; definition: string; detail?: ReactNode; href?: string }) {
  const content = <><span className="monitoring-metric-label">{label}<span title={definition} aria-label={definition} tabIndex={0}><Info size={13} aria-hidden="true" /></span></span><strong>{value}</strong>{detail && <small>{detail}</small>}</>;
  return href ? <Link className="monitoring-metric" to={href}>{content}</Link> : <div className="monitoring-metric">{content}</div>;
}

export function PipelineBoundaryNotice() {
  return <div className="monitoring-boundary" role="note">Recorded/processed video only. Live camera integration is not established.</div>;
}

export function QualityNotAccuracyNote() {
  return <aside className="monitoring-quality-note"><strong>Review labels, not model accuracy</strong><p>These are review labels, not model accuracy. A false positive means an operator determined the incident was not genuine — it does not measure model error rate against ground truth.</p></aside>;
}

export function BacklogWarning({ count, threshold = 10 }: { count: number; threshold?: number }) {
  if (count <= threshold) return null;
  return <div className="monitoring-backlog-warning" role="status"><AlertTriangle size={15} aria-hidden="true" />Backlog growing. {count} incidents awaiting verification. Review time is not being measured.</div>;
}
