import { AlertTriangle, Info, ShieldCheck } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { Button } from "./Button";
import type { SourceStatus } from "../../data/sourcesMock";
import type { SecurityStatus } from "@security/data/securityMock";
import { Modal } from "./Modal";
import { Field, Input, Textarea } from "./FormControls";

export function EvidenceBoundaryNotice() {
  return <div className="trust-notice trust-notice--info"><Info size={17} aria-hidden="true" /><p>Recorded evidence only. Live camera integration not yet available.</p></div>;
}

export function HumanInLoopBanner() {
  return <div className="trust-notice trust-notice--human"><ShieldCheck size={17} aria-hidden="true" /><p>A human operator confirms consequential actions. No autonomous decisions.</p></div>;
}

export function PriorityExplanation({ reason, factors = [] }: { reason: string; factors?: string[] }) {
  return <div className="priority-explanation"><strong>Rule-based priority</strong><p>{reason}</p>{factors.length > 0 && <ul>{factors.map((factor) => <li key={factor}>{factor}</li>)}</ul>}</div>;
}

export function DataProvenanceBadge({ kind = "Mock" }: { kind?: "Mock" | "Sample" | "Live-tested" | "Live data" }) {
  return <span className={`data-provenance data-provenance--${kind.toLowerCase().replace(/-/g, "")}`} title={`Data provenance: ${kind}`}>{kind}</span>;
}

export function MetricDefinition({ name, value, definition }: { name: string; value: ReactNode; definition: string }) {
  return <div className="metric-definition"><span>{name}<span className="metric-definition__tip" tabIndex={0} title={definition} aria-label={definition}><Info size={14} aria-hidden="true" /></span></span><strong>{value}</strong></div>;
}

const statusText: Record<SourceStatus, string> = { planned: "Planned", testing: "Testing", supported: "Supported", unsupported: "Unsupported" };
export function SourceStatusBadge({ status, hasPassingTest = false }: { status: SourceStatus; hasPassingTest?: boolean }) {
  const supported = status === "supported" && hasPassingTest;
  const label = status === "supported" && !hasPassingTest ? "Testing" : statusText[status];
  return <span className={`trust-source-status trust-source-status--${supported ? "supported" : status}`} title={supported ? "Supported with a passing test record." : status === "supported" ? "A passing test record is required before this source can be shown as supported." : `${label} configuration status.`} aria-label={`${label}${supported ? ", passing test recorded" : ""}`}><i aria-hidden="true" />{label}</span>;
}

export function InlineError({ onRetry }: { onRetry: () => void }) {
  return <div className="trust-error" role="alert"><AlertTriangle size={17} aria-hidden="true" /><span>Something went wrong.</span><Button size="sm" variant="secondary" onClick={onRetry}>Retry</Button></div>;
}

export function ForbiddenState({ message = "You don’t have access to this information." }: { message?: string }) {
  return <div className="trust-forbidden" role="status"><ShieldCheck size={18} aria-hidden="true" /><p>{message}</p></div>;
}

const securityStatusText: Record<SecurityStatus, string> = { configured: "Configured", "in-progress": "In progress", required: "Required", "not-applicable": "N/A", unknown: "Unknown" };
export function SecurityStatusBadge({ status, evidence, checked }: { status: SecurityStatus; evidence?: string; checked?: string | null }) {
  const validConfigured = status === "configured" && Boolean(evidence && checked);
  const shownStatus: SecurityStatus = status === "configured" && !validConfigured ? "unknown" : status;
  return <span className={`security-status security-status--${shownStatus}`} title={validConfigured ? `${evidence} Checked ${checked}.` : undefined}><i aria-hidden="true" />{securityStatusText[shownStatus]}</span>;
}

export function PostureBanner({ environment = "Prototype" }: { environment?: string }) {
  return <div className="security-honesty" role="note"><ShieldCheck size={17} aria-hidden="true" /><p>This reflects the current {environment.toLowerCase()} implementation. Items marked Required are not yet in place. Production-grade security is required before real customer footage or enterprise deployment.</p></div>;
}

export function ControlRow({ domain, status, owner, lastChecked, link, evidence }: { domain: string; status: SecurityStatus; owner?: string; lastChecked?: string | null; link?: string; evidence?: string }) {
  return <div className="shared-control-row"><strong>{link ? <a href={link}>{domain}</a> : domain}{evidence && <small>{evidence}</small>}</strong><SecurityStatusBadge status={status} evidence={evidence} checked={lastChecked} /><span>{owner || "Unassigned"}</span><span>{lastChecked || "Not verified"}</span></div>;
}

export function AuditImmutableNote() {
  return <div className="security-honesty" role="note">Append-only. UI cannot edit or delete entries.</div>;
}

export function NotClaimedNote({ text }: { text: string }) {
  return <aside className="not-claimed-note"><strong>What we do not claim</strong><p>{text}</p></aside>;
}

export function DeletionConfirmModal({ open, onClose, onConfirm, scope }: { open: boolean; onClose: () => void; onConfirm: (details: { reason: string; approver: string }) => void; scope: string }) {
  const [typed, setTyped] = useState(""); const [reason, setReason] = useState(""); const [approver, setApprover] = useState("");
  const submit = (event: FormEvent) => { event.preventDefault(); if (typed !== "DELETE" || !reason.trim() || !approver.trim()) return; onConfirm({ reason: reason.trim(), approver: approver.trim() }); setTyped(""); setReason(""); setApprover(""); };
  return <Modal open={open} title="Confirm deletion request" onClose={onClose} footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button variant="danger" type="submit" form="shared-delete-confirm" disabled={typed !== "DELETE" || !reason.trim() || !approver.trim()}>Confirm request</Button></>}><form id="shared-delete-confirm" className="shared-delete-form" onSubmit={submit}><p className="shared-delete-warning">This action is irreversible after authorized deletion is carried out.</p><p><strong>Affected scope:</strong> {scope}</p><Field id="shared-delete-reason" label="Reason"><Textarea id="shared-delete-reason" required value={reason} onChange={(e) => setReason(e.target.value)} rows={3} /></Field><Field id="shared-delete-approver" label="Approver"><Input id="shared-delete-approver" required value={approver} onChange={(e) => setApprover(e.target.value)} /></Field><Field id="shared-delete-typed" label="Type DELETE to confirm"><Input id="shared-delete-typed" required value={typed} onChange={(e) => setTyped(e.target.value)} /></Field></form></Modal>;
}
