export type SecurityAuditAction = "view" | "export" | "status_change" | "assign" | "resolve" | "delete_request" | "footage_view" | "footage_export" | "retention_change" | "permission_change" | "handover_note" | "handover_acknowledged" | "notification_retry";
export type SecurityAuditRecord = { id: string; timestamp: string; user: string; role: string; action: SecurityAuditAction; object_type: "incident" | "evidence" | "policy" | "permission"; object_id: string; site: string; details: string; deleted?: boolean; object_exists: boolean };

const now = Date.now();
const ago = (minutes: number) => new Date(now - minutes * 60000).toISOString();
export const securityAuditRecords: SecurityAuditRecord[] = [
  { id: "audit-01", timestamp: ago(5), user: "Jordan Lee", role: "Manager", action: "footage_view", object_type: "evidence", object_id: "EVD-3008", site: "North Campus", details: "Viewed recorded evidence linked to INC-2048.", object_exists: true },
  { id: "audit-02", timestamp: ago(19), user: "Alex Morgan", role: "Admin", action: "retention_change", object_type: "policy", object_id: "POL-RETENTION", site: "All sites", details: "Retention period updated to 30 days.", object_exists: true },
  { id: "audit-03", timestamp: ago(37), user: "Sam Rivera", role: "Operator", action: "status_change", object_type: "incident", object_id: "INC-2047", site: "Harbor Site", details: "Status changed from New to Acknowledged.", object_exists: true },
  { id: "audit-04", timestamp: ago(58), user: "Alex Morgan", role: "Admin", action: "export", object_type: "incident", object_id: "INC-2045", site: "West Yard", details: "Exported incident report CSV.", object_exists: true },
  { id: "audit-05", timestamp: ago(82), user: "Jordan Lee", role: "Manager", action: "assign", object_type: "incident", object_id: "INC-2044", site: "Harbor Site", details: "Assigned incident to Sam Rivera.", object_exists: true },
  { id: "audit-06", timestamp: ago(110), user: "Sam Rivera", role: "Operator", action: "resolve", object_type: "incident", object_id: "INC-2043", site: "North Campus", details: "Incident resolved after review.", object_exists: true },
  { id: "audit-07", timestamp: ago(143), user: "Alex Morgan", role: "Admin", action: "delete_request", object_type: "evidence", object_id: "EVD-2991", site: "West Yard", details: "Deletion request recorded; object metadata retained.", deleted: true, object_exists: false },
  { id: "audit-08", timestamp: ago(182), user: "Taylor Kim", role: "Viewer", action: "footage_export", object_type: "evidence", object_id: "EVD-2988", site: "North Campus", details: "Requested evidence export.", object_exists: true },
  { id: "audit-09", timestamp: ago(226), user: "Alex Morgan", role: "Admin", action: "permission_change", object_type: "permission", object_id: "USER-004", site: "North Campus", details: "Role changed to Viewer.", object_exists: true },
  { id: "audit-10", timestamp: ago(275), user: "Jordan Lee", role: "Manager", action: "view", object_type: "incident", object_id: "INC-2041", site: "Harbor Site", details: "Viewed incident record.", object_exists: true },
  { id: "audit-11", timestamp: ago(330), user: "Sam Rivera", role: "Operator", action: "footage_view", object_type: "evidence", object_id: "EVD-2982", site: "West Yard", details: "Viewed recorded evidence linked to INC-2039.", object_exists: true },
  { id: "audit-12", timestamp: ago(398), user: "Alex Morgan", role: "Admin", action: "delete_request", object_type: "incident", object_id: "INC-1900", site: "East Annex", details: "Deleted object reference; audit metadata preserved.", deleted: true, object_exists: false },
];

export const securityAuditActionLabels: Record<SecurityAuditAction, string> = {
  view: "Viewed", export: "Exported", status_change: "Changed status", assign: "Assigned", resolve: "Resolved", delete_request: "Deletion request", footage_view: "Viewed footage", footage_export: "Exported footage", retention_change: "Changed retention", permission_change: "Changed permission", handover_note: "Saved handover note", handover_acknowledged: "Acknowledged handover", notification_retry: "Retried notification",
};

const handoverAuditStorageKey = "cybersoul.security.audit.handover";
export function getSecurityAuditRecords(): SecurityAuditRecord[] {
  if (typeof window === "undefined") return securityAuditRecords;
  try {
    const saved = JSON.parse(window.localStorage.getItem(handoverAuditStorageKey) || "[]") as SecurityAuditRecord[];
    return [...saved, ...securityAuditRecords].sort((a, b) => b.timestamp.localeCompare(a.timestamp));
  } catch { return securityAuditRecords; }
}

export function appendSecurityAuditRecord(record: Omit<SecurityAuditRecord, "id">) {
  if (typeof window === "undefined") return;
  const entry: SecurityAuditRecord = { ...record, id: `handover-audit-${Date.now()}` };
  try {
    const saved = JSON.parse(window.localStorage.getItem(handoverAuditStorageKey) || "[]") as SecurityAuditRecord[];
    window.localStorage.setItem(handoverAuditStorageKey, JSON.stringify([entry, ...saved]));
    window.dispatchEvent(new CustomEvent("security-audit-updated"));
  } catch { /* Storage may be disabled; the action remains visible in the handover session. */ }
}
