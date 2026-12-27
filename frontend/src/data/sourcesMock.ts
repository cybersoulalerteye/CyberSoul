export type SourceStatus = "planned" | "testing" | "supported" | "unsupported";
export type SourceKind = "IP camera" | "NVR" | "VMS";
export type SourceProtocol = "RTSP" | "ONVIF" | "Vendor API";

export type SiteRecord = {
  id: string;
  name: string;
  location: string;
  timezone: string;
  notes: string;
  active_rules: number;
  active: boolean;
};

export type IntegrationTestRecord = {
  configuration: string;
  tested_by: string;
  tested_at: string;
  passed: boolean;
};

export type SourceRecord = {
  id: string;
  label: string;
  site_id: string;
  kind: SourceKind;
  make: string;
  model: string;
  protocol: SourceProtocol;
  status: SourceStatus;
  notes: string;
  test_record: IntegrationTestRecord | null;
};

export const initialSites: SiteRecord[] = [];

export const initialSources: SourceRecord[] = [];
