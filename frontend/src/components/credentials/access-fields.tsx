import { FormField } from "@/components/form-field"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import type { SnmpInput, WebInput } from "@/lib/types"

// Wert für die API -> Anzeige (so heißen die Verfahren in den Drucker-Oberflächen)
const AUTH: [string, string][] = [
  ["SHA", "SHA-1 (SHA1)"],
  ["SHA256", "SHA-256"],
  ["SHA512", "SHA-512"],
  ["SHA384", "SHA-384"],
  ["SHA224", "SHA-224"],
  ["MD5", "MD5 (veraltet)"],
]
const PRIV: [string, string][] = [
  ["AES", "AES-128"],
  ["AES256", "AES-256"],
  ["AES192", "AES-192"],
  ["3DES", "3DES (veraltet)"],
  ["DES", "DES (veraltet)"],
]

/** Eingabe für SNMP-Zugangsdaten. `hasSecret`: es ist bereits etwas gespeichert -> leer lassen = behalten. */
export function SnmpFields({
  value,
  onChange,
  hasSecret,
  idPrefix,
}: {
  value: SnmpInput
  onChange: (v: SnmpInput) => void
  hasSecret: boolean
  idPrefix: string
}) {
  const keep = hasSecret ? "leer lassen = unverändert" : undefined
  const set = (patch: Partial<SnmpInput>) => onChange({ ...value, ...patch })
  return (
    <div className="grid gap-3">
      <div className="grid gap-2">
        <Label>SNMP-Version</Label>
        <Select value={value.version} onValueChange={(v) => set({ version: v as SnmpInput["version"] })}>
          <SelectTrigger className="w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="2c">v2c – Community (üblich)</SelectItem>
            <SelectItem value="1">v1 – Community (ältere Geräte)</SelectItem>
            <SelectItem value="3">v3 – Benutzer + Kennwörter (sicher)</SelectItem>
          </SelectContent>
        </Select>
      </div>
      {value.version !== "3" ? (
        <FormField
          id={`${idPrefix}-community`}
          label="Community"
          type="password"
          autoComplete="off"
          placeholder={keep ?? "z. B. public"}
          value={value.community ?? ""}
          onChange={(e) => set({ community: e.target.value })}
        />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            <FormField
              id={`${idPrefix}-user`}
              label="Benutzer"
              autoComplete="off"
              value={value.user ?? ""}
              onChange={(e) => set({ user: e.target.value })}
            />
            <FormField
              id={`${idPrefix}-context`}
              label="Kontext (optional)"
              autoComplete="off"
              placeholder="HP Jetdirect: Jetdirect"
              value={value.context ?? ""}
              onChange={(e) => set({ context: e.target.value })}
            />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label>Authentifizierung</Label>
              <Select value={value.auth_protocol ?? "SHA256"} onValueChange={(v) => set({ auth_protocol: v })}>
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {AUTH.map(([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <FormField
              id={`${idPrefix}-auth`}
              label="Auth-Kennwort"
              type="password"
              autoComplete="new-password"
              placeholder={keep ?? "mind. 8 Zeichen"}
              value={value.auth_password ?? ""}
              onChange={(e) => set({ auth_password: e.target.value })}
            />
            <div className="grid gap-2">
              <Label>Verschlüsselung</Label>
              <Select value={value.priv_protocol ?? "AES"} onValueChange={(v) => set({ priv_protocol: v })}>
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {PRIV.map(([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <FormField
              id={`${idPrefix}-priv`}
              label="Priv-Kennwort"
              type="password"
              autoComplete="new-password"
              placeholder={keep ?? "leer = ohne Verschlüsselung"}
              value={value.priv_password ?? ""}
              onChange={(e) => set({ priv_password: e.target.value })}
            />
          </div>
        </>
      )}
    </div>
  )
}

export function WebFields({
  value,
  onChange,
  hasSecret,
  idPrefix,
}: {
  value: WebInput
  onChange: (v: WebInput) => void
  hasSecret: boolean
  idPrefix: string
}) {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <FormField
        id={`${idPrefix}-username`}
        label="Benutzer"
        autoComplete="off"
        placeholder="z. B. admin"
        value={value.username}
        onChange={(e) => onChange({ ...value, username: e.target.value })}
      />
      <FormField
        id={`${idPrefix}-password`}
        label="Kennwort"
        type="password"
        autoComplete="new-password"
        placeholder={hasSecret ? "leer lassen = unverändert" : undefined}
        value={value.password ?? ""}
        onChange={(e) => onChange({ ...value, password: e.target.value })}
      />
    </div>
  )
}

/** Für die API: leere Felder weglassen (Backend behält dann bisherige Geheimnisse). */
export function cleanSnmp(v: SnmpInput): SnmpInput {
  const out: SnmpInput = { version: v.version }
  if (v.version === "3") {
    out.user = v.user
    out.context = v.context?.trim() || undefined
    out.auth_protocol = v.auth_protocol ?? "SHA256"
    out.priv_protocol = v.priv_protocol ?? "AES"
    if (v.auth_password) out.auth_password = v.auth_password
    if (v.priv_password) out.priv_password = v.priv_password
  } else if (v.community) {
    out.community = v.community
  }
  return out
}

export function cleanWeb(v: WebInput): WebInput {
  return v.password ? v : { username: v.username }
}
