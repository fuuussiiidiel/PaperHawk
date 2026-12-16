export type Role = "superadmin" | "admin" | "viewer"

export interface CustomerRef {
  id: number
  name: string
}

export interface Customer extends CustomerRef {
  notes: string
  created_at: string
  security_policy_id: number | null
  sites: number
  printers: number
  users: number
  low_supply_percent: number | null
  allowed_networks: string[]
  require_2fa: boolean
  editable: boolean
}

export interface User {
  id: number
  username: string
  display_name: string
  email: string | null
  role: Role
  all_customers: boolean
  customers: CustomerRef[]
  auth_source: string
  is_active: boolean
  created_at: string
  last_login_at: string | null
  two_factor: boolean
  two_factor_required: boolean
}

export interface SetupStatus {
  needs_setup: boolean
  version: string
}

export interface SystemInfo {
  version: string
  ca_days_left: number | null
  ca_rotation: CaRotation["state"] | null
  profiles: number
  profile_errors: { source: string; message: string; profile_id: string | null }[]
  users: number
  poll_interval_seconds: number
  last_cycle_at: string | null
  database: string
}

export type PrinterState = "ok" | "warning" | "error" | "offline" | "sleeping" | "no_access" | "unknown" | "disabled"

export interface Supply {
  index: string
  description: string | null
  type: string | null
  kind: string | null
  color: string | null
  percent: number | null
  state: "ok" | "low" | "empty" | "some_remaining" | "unknown"
  level: number | null
  max_capacity: number | null
}

export interface SiteRef {
  id: number
  city: string
  building: string
  label: string
}

export interface PrinterSummary {
  id: number
  host: string
  name: string
  display_name: string
  location: string
  site: SiteRef | null
  customer: CustomerRef | null
  collector: CollectorRef | null
  floor: string
  room: string
  user_name: string
  enabled: boolean
  state: PrinterState
  reachable: boolean | null
  last_poll_at: string | null
  last_success_at: string | null
  profile_id: string | null
  profile_name: string | null
  model: string | null
  serial: string | null
  mac: string | null
  firmware: string | null
  sys_name: string | null
  sys_location: string | null
  page_count: number | null
  page_count_mono: number | null
  page_count_color: number | null
  supplies: Supply[]
  errors: string[]
  state_reasons: string[]
  web_ui_url: string | null
  firmware_target: string | null
  firmware_status: FirmwareStatus
}

export interface Metric {
  key: string
  label: string
  value: unknown
  unit: string | null
  error: string | null
}

export interface AccessInfo {
  source: "printer" | "rule" | "config" | "none"
  label: string
  summary: string
  version: "1" | "2c" | "3" | null
  user: string | null
  auth_protocol: string | null
  priv_protocol: string | null
  context: string | null
  username: string | null
}

export interface PrinterDetail extends PrinterSummary {
  notes: string
  snmp_access: AccessInfo
  web_access: AccessInfo
  snmp_port: number | null
  snmp_port_effective: number
  web_ui_address: string | null
  low_supply_percent: number | null
  low_supply_effective: number
  low_supply_source: "printer" | "customer" | "global"
  security_policy_id: number | null
  profile_override: string | null
  profile_chain: string[]
  sys_descr: string | null
  sys_object_id: string | null
  duration_ms: number | null
  poll_messages: string[]
  metrics: Metric[]
  created_at: string
}

export type FirmwareStatus = "current" | "outdated" | "newer" | "different" | "unknown" | "no_reference"

export interface FirmwareTarget {
  id: number
  model: string
  vendor: string
  version: string
  released_on: string | null
  compare: "natural" | "exact"
  notes: string
  file_name: string | null
  file_size: number | null
  file_sha256: string | null
  updated_at: string
  updated_by: string
}

export interface FirmwareModel {
  model: string
  vendor: string
  printers: number
  installed: { version: string | null; count: number; status: FirmwareStatus }[]
  target: FirmwareTarget | null
  counts: Partial<Record<FirmwareStatus, number>>
}

export interface ProfileListItem {
  id: string
  name: string
  description: string | null
  extends: string | null
  priority: number
  enabled: boolean
  origin: "builtin" | "custom"
  overrides_builtin: boolean
  detect: string[]
  fallback: boolean
  metrics: number
  tables: string[]
  plugins: string[]
  printers: number
}

export interface ProfileList {
  profiles: ProfileListItem[]
  errors: { source: string; message: string; profile_id: string | null }[]
  custom_dir: string
}

export interface ProfileDetail {
  id: string
  origin: "builtin" | "custom"
  editable: boolean
  overrides_builtin: boolean
  yaml: string
  builtin_yaml: string | null
  resolved: Record<string, unknown>
}

export interface ProfileMatch {
  id: number
  display_name: string
  host: string
  model: string | null
  current_profile: string | null
}

export interface ProfileCheck {
  ok: boolean
  errors: string[]
  id: string | null
  name: string | null
  chain: string[]
  matches: ProfileMatch[]
  loses: ProfileMatch[]
}

export interface Site extends SiteRef {
  customer_id: number
  customer_name: string
  notes: string
  printers: number
  credentials: number
  security_policy_id: number | null
}

export interface SnmpInput {
  version: "1" | "2c" | "3"
  community?: string
  user?: string
  auth_protocol?: string | null
  auth_password?: string
  priv_protocol?: string | null
  priv_password?: string
  context?: string
}

export interface WebInput {
  username: string
  password?: string
}

export interface Credential {
  id: number
  kind: "snmp" | "web"
  customer_id: number | null
  customer_name: string | null
  editable: boolean
  site_id: number | null
  site_label: string | null
  vendor: string | null
  model: string | null
  scope: string
  summary: string
  notes: string
  updated_at: string
  snmp_version: "1" | "2c" | "3" | null
  snmp_user: string | null
  snmp_auth_protocol: string | null
  snmp_priv_protocol: string | null
  snmp_context: string | null
  web_username: string | null
  printers: number
}

export interface SupplyRow {
  printer_id: number
  customer_id: number
  customer_name: string
  printer_name: string
  host: string
  location: string
  user_name: string
  model: string | null
  printer_state: PrinterState
  index: string
  description: string | null
  type: string | null
  kind: string | null
  color: string | null
  percent: number | null
  state: "ok" | "low" | "empty" | "some_remaining" | "unknown"
  part_number: string | null
  part_source: "customer" | "shared" | "auto" | null
  part_notes: string
  days_left: number | null
  order: { ordered_at: string; ordered_by: string; note: string } | null
}

export interface GroupUsage {
  key: string
  label: string
  printers: number
  total: number
  mono: number
  color: number
  unknown: number
  per_day: number
  color_share: number | null
}

export interface PrinterUsage {
  printer_id: number
  customer: string
  name: string
  host: string
  location: string
  user_name: string
  model: string | null
  group: string
  total: number
  mono: number | null
  color: number | null
  split: "known" | "partial" | "mono_device" | "unknown"
  unknown: number
  counter: number | null
  per_day: number
  covered_days: number
}

export interface PagesReport {
  start: string
  end: string
  days: number
  group: "printer" | "customer" | "site" | "model" | "user" | "vendor"
  groups: GroupUsage[]
  printers: PrinterUsage[]
  total: GroupUsage
}

export type Severity = "high" | "medium" | "low"
export type CheckStatus = "pass" | "fail" | "unknown" | "pending"

export interface SecurityRule {
  id: string
  check: string
  params: Record<string, unknown>
  severity: Severity
  title: string
}

export interface SecurityPolicy {
  id: number
  customer_id: number | null
  customer_name: string | null
  editable: boolean
  name: string
  description: string
  rules: SecurityRule[]
  is_default: boolean
  customers: number
  sites: number
  printers: number
  effective: number
  updated_at: string
  updated_by: string
}

export interface SecurityCheckType {
  id: string
  label: string
  description: string
  params: Record<string, { type?: string; default?: unknown; title?: string }>
}

export interface RuleResult {
  rule_id: string
  title: string
  check: string
  severity: Severity
  status: CheckStatus
  detail: string
}

export interface PrinterSecurity {
  printer_id: number
  name: string
  host: string
  location: string
  customer_id: number
  customer_name: string
  site_id: number | null
  policy_id: number | null
  policy_name: string | null
  source: "printer" | "site" | "customer" | "global" | "none"
  checked_at: string | null
  results: RuleResult[]
  passed: number
  failed: number
  unknown: number
  via_collector: boolean
  requested: boolean
}

export interface SecurityOverview {
  printers: PrinterSecurity[]
  rules: {
    policy_id: number
    policy_name: string
    rule_id: string
    title: string
    check: string
    severity: Severity
    passed: number
    failed: number
    unknown: number
    failing: number[]
  }[]
  compliant: number
  violating: number
  unchecked: number
  without_policy: number
  score: number | null
  last_run_at: string | null
}

// ---------------------------------------------------------------- Benachrichtigungen
export type RecipientScope = "global" | "customer" | "printer"

export interface NotificationKinds {
  kinds: { id: string; label: string; printer: boolean }[]
  defaults: Record<RecipientScope, string[]>
}

export interface Recipient {
  id: number
  scope: RecipientScope
  customer_id: number | null
  customer_name: string | null
  printer_id: number | null
  printer_name: string | null
  email: string
  name: string
  events: string[]
  enabled: boolean
  editable: boolean
}

export interface NotificationEvent {
  id: number
  created_at: string
  kind: string
  title: string
  detail: string
  customer_id: number | null
  customer_name: string | null
  printer_id: number | null
  printer_label: string
  deliveries: { email: string; status: "pending" | "sent" | "failed" | "skipped"; attempts: number; sent_at: string | null; error: string }[]
}

export interface MailSettings {
  enabled: boolean
  host: string
  port: number
  security: "starttls" | "ssl" | "none"
  username: string
  has_password: boolean
  from_address: string
  from_name: string
  verify_tls: boolean
  base_url: string
  ready: boolean
}

// ---------------------------------------------------------------- Netzsuche
export interface DiscoveryRange {
  id: number
  customer_id: number
  customer_name: string
  site_id: number | null
  site_label: string | null
  collector_id: number | null
  collector_name: string | null
  name: string
  network: string
  exclude: string
  addresses: number
  interval_hours: number
  enabled: boolean
  last_run_at: string | null
  last_result: {
    scanned?: number
    responded?: number
    printers?: number
    new?: number
    known?: number
    moved?: number
    duration_s?: number
    error?: string
  } | null
  running: { total: number; done: number; responded: number; printers: number } | null
  findings_new: number
}

export interface DiscoveryFinding {
  id: number
  customer_id: number
  customer_name: string
  range_id: number | null
  range_name: string | null
  default_site_id: number | null
  host: string
  status: "new" | "known" | "ignored" | "adopted"
  printer_id: number | null
  vendor: string | null
  model: string | null
  serial: string | null
  mac: string | null
  firmware: string | null
  sys_name: string | null
  sys_location: string | null
  snmp_summary: string
  first_seen: string
  last_seen: string
}

// ---------------------------------------------------------------- Sammler
export interface CollectorRef {
  id: number
  name: string
  status: "pending" | "active" | "revoked"
  online: boolean
}

export interface Collector extends CollectorRef {
  customer_id: number
  customer_name: string
  site_id: number | null
  site_label: string | null
  notes: string
  pairing_open: boolean
  pairing_expires_at: string | null
  enrolled_at: string | null
  last_seen_at: string | null
  last_ip: string | null
  hostname: string | null
  version: string | null
  last_error: string
  server_url: string | null
  cert_expires_at: string | null
  commit: string | null
  updater: boolean
  outdated: boolean | null
  update_pending: boolean
  update_result: { ok: boolean; target: string; message: string; time: string } | null
  printers: number
  ranges: number
}

export interface CollectorPairing {
  collector: Collector
  code: string
  expires_at: string
  ca_fingerprint: string
  https_url: string | null
}

// ---------------------------------------------------------------- Zertifikate (eigene CA)
export interface CertificateInfo {
  id: number
  kind: "ca" | "server" | "custom" | "collector"
  status: "active" | "superseded" | "revoked" | "pending" | "previous" | "retired" | "discarded"
  common_name: string
  sans: string[]
  serial: string
  fingerprint: string
  not_before: string
  not_after: string
  days_left: number
  notes: string
  created_at: string
  created_by: string
}

export interface CaRotation {
  state: "none" | "prepared" | "switched"
  pending: CertificateInfo | null
  previous: CertificateInfo | null
  collectors: { id: number; name: string; customer: string; online: boolean; ready: boolean | null }[]
}

export interface PkiState {
  ca: CertificateInfo
  rotation: CaRotation
  tls: {
    enabled: boolean
    hostnames: string[]
    redirect_http: boolean
    hsts: boolean
    port: number
    browser_port: number
    running: boolean
    available: boolean
    error: string | null
    certificate: CertificateInfo | null
  }
  certificates: CertificateInfo[]
}

export interface CollectorSettings {
  server_url: string | null
  suggestion: string | null
  effective: string | null
  require_mtls: boolean
  with_cert: number
  active: number
  auto_update: boolean
  server_commit: string | null
  server_version: string
  outdated: number
  with_updater: number
}
