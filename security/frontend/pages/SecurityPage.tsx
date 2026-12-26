import { useCallback, useEffect, useMemo, useState } from "react";
import { RefreshCw, ShieldAlert } from "lucide-react";
import { Link } from "react-router-dom";
import {
  Button,
  SecurityStatusBadge,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@frontend/components/ui";
import { apiRequest } from "@frontend/api/client";
import type { SecurityStatus } from "@security/data/securityMock";

type PostureControl = {
  id: string;
  status: "CONFIGURED" | "REQUIRED";
  details: string;
};

type PostureResponse = {
  status: "CONFIGURED" | "REQUIRED";
  controls: PostureControl[];
};

type AuditResponse = {
  entries: { created_at: string }[];
};

const sections = [
  "Overview", "Access & Roles", "Authentication", "Encryption", "Footage & Retention",
  "Audit", "Tenancy", "Integrations", "Compliance", "Incidents",
];
const labels: Record<string, { name: string; section: string }> = {
  password_hashing: { name: "Password hashing", section: "authentication" },
  protected_routes: { name: "Protected routes", section: "access-roles" },
  rbac_site_scope: { name: "RBAC and site scope", section: "access-roles" },
  secret_management: { name: "Secret management", section: "integrations" },
  tls_termination: { name: "TLS termination", section: "encryption" },
  upload_and_media_access: { name: "Upload and private media access", section: "footage-retention" },
  application_tenant_scoping: { name: "Application tenant scoping", section: "tenancy" },
  organization_tenancy: { name: "Multi-organisation isolation", section: "tenancy" },
  postgres_rls: { name: "PostgreSQL row-level security", section: "tenancy" },
  postgresql_migrations: { name: "PostgreSQL migrations", section: "compliance" },
  database_app_role: { name: "Least-privilege database role", section: "access-roles" },
  retention_and_deletion: { name: "Retention and deletion workflow", section: "footage-retention" },
  audit_events: { name: "Audit events", section: "audit" },
  audit_db_privileges: { name: "Audit database privileges", section: "audit" },
  connection_pooling: { name: "Connection pooling", section: "compliance" },
  slow_query_monitoring: { name: "Slow-query monitoring", section: "compliance" },
  retention_schedule: { name: "Retention schedule", section: "footage-retention" },
  integrity_report_schedule: { name: "Integrity report schedule", section: "compliance" },
  encryption_at_rest: { name: "Encryption at rest", section: "encryption" },
  backup_restore: { name: "Backup and restore", section: "compliance" },
  monitoring_and_retries: { name: "Monitoring and job retries", section: "integrations" },
  human_review: { name: "Human review", section: "incidents" },
};
const fmt = new Intl.DateTimeFormat("en-GB", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
const relative = (iso: string | null) => {
  if (!iso) return "No audit events";
  const elapsed = Math.max(0, Date.now() - new Date(iso).getTime());
  const days = Math.floor(elapsed / 86400000);
  return days ? `${days}d ago` : `${Math.floor(elapsed / 3600000)}h ago`;
};
const hrefFor = (section: string) => `/security?section=${encodeURIComponent(section)}`;

export function SecurityPage() {
  const [posture, setPosture] = useState<PostureResponse | null>(null);
  const [lastEvent, setLastEvent] = useState<string | null>(null);
  const [observedAt, setObservedAt] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [current, audit] = await Promise.all([
        apiRequest<PostureResponse>("/api/security/posture"),
        apiRequest<AuditResponse>("/api/audit?limit=1"),
      ]);
      if (!Array.isArray(current.controls) || !Array.isArray(audit.entries)) {
        throw new Error("The security service returned an invalid posture response.");
      }
      setPosture(current);
      setLastEvent(audit.entries[0]?.created_at ?? null);
      setObservedAt(new Date().toISOString());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not load security posture.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const controls = useMemo(() => (posture?.controls ?? []).map((control) => {
    const meta = labels[control.id];
    return {
      ...control,
      name: meta?.name ?? control.id.replace(/_/g, " "),
      section: meta?.section ?? "overview",
      status: (control.status === "CONFIGURED" ? "configured" : "required") as SecurityStatus,
      openItems: control.status === "REQUIRED" ? 1 : 0,
    };
  }), [posture]);
  const configured = controls.filter((item) => item.status === "configured").length;
  const required = controls.filter((item) => item.status === "required").length;

  return <main className="security-page">
    <nav className="security-tabs" aria-label="Security module sections">
      {sections.map((section, index) => <Link key={section} to={
        section === "Encryption" ? "/security/encryption" :
          section === "Authentication" ? "/security/auth" :
            section === "Footage & Retention" ? "/security/footage" :
              section === "Integrations" || section === "Compliance" ? "/security/integrations" :
                section === "Tenancy" ? "/security/tenancy" :
                  section === "Audit" ? "/security/audit" :
                    section === "Incidents" ? "/security/recovery" :
                      index ? `#${section.toLowerCase().replace(/[^a-z]+/g, "-")}` : "#overview"
      }>{section}</Link>)}
    </nav>
    <header className="security-heading" id="overview">
      <div>
        <div className="security-title-row"><h1>Security posture</h1><span className="security-environment">Runtime API</span></div>
        <p>Current deployment control status. Required states remain visible until verified.</p>
        {observedAt && <span className="security-last-reviewed">Observed: <time dateTime={observedAt}>{fmt.format(new Date(observedAt))}</time></span>}
      </div>
      <Button variant="ghost" disabled={loading} onClick={() => void refresh()}><RefreshCw size={15} />Refresh</Button>
    </header>
    <div className="security-honesty"><ShieldAlert size={18} aria-hidden="true" /><p>This reflects runtime configuration and operator attestations. It does not certify production readiness or controls outside this application.</p></div>
    {error && <p className="evidence-inline-error" role="alert">{error}</p>}
    <section className="security-score-row" aria-label="Security posture summary">
      <article><span>Controls configured</span><strong>{loading && !posture ? "—" : `${configured} / ${controls.length}`}</strong></article>
      <article className={required > 0 ? "has-required" : ""}><span>Controls required</span><strong>{loading && !posture ? "—" : required}</strong></article>
      <article><span>Open security items</span><strong>{loading && !posture ? "—" : controls.reduce((sum, item) => sum + item.openItems, 0)}</strong></article>
      <article><span>Last audit event</span><strong>{relative(lastEvent)}</strong><small>{lastEvent ? fmt.format(new Date(lastEvent)) : "No recorded event"}</small></article>
    </section>
    <section className="security-domain-panel" aria-labelledby="security-domains-heading">
      <div className="security-panel-heading"><div><h2 id="security-domains-heading">Security controls</h2><p>Statuses are returned by the backend posture endpoint.</p></div></div>
      {loading && !posture ? <p role="status">Loading security posture…</p> : controls.length === 0 ? <p>No controls were returned.</p> : (
        <Table caption="Security controls and their current status">
          <TableHead><TableRow><TableHeader>Control</TableHeader><TableHeader>Status</TableHeader><TableHeader>Details</TableHeader><TableHeader>Observed</TableHeader><TableHeader>Action</TableHeader></TableRow></TableHead>
          <TableBody>{controls.map((control) => <TableRow key={control.id}>
            <TableCell><Link className="security-domain-link" to={hrefFor(control.section)}>{control.name}</Link></TableCell>
            <TableCell><SecurityStatusBadge status={control.status} evidence={control.details} checked={observedAt} /></TableCell>
            <TableCell>{control.details}</TableCell>
            <TableCell>{observedAt ? fmt.format(new Date(observedAt)) : "Not observed"}</TableCell>
            <TableCell><Link className="text-link" to={hrefFor(control.section)}>Review</Link></TableCell>
          </TableRow>)}</TableBody>
        </Table>
      )}
    </section>
    <footer className="security-policy-links"><span>Policy documents</span><a href="/settings#deletion-policy">Retention</a><a href="/settings#deletion-policy">Deletion</a><a href="/settings#deletion-policy">Incident response</a></footer>
  </main>;
}
