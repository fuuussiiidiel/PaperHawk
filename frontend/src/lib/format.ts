const dateTime = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium", timeStyle: "short" })

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "–"
  // Backend liefert UTC; ohne Zeitzonenangabe als UTC interpretieren
  const iso = /[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`
  return dateTime.format(new Date(iso))
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return "?"
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase()
}

const number = new Intl.NumberFormat("de-DE")

export function formatNumber(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : number.format(value)
}

const relative = new Intl.RelativeTimeFormat("de-DE", { numeric: "auto" })

export function formatRelative(value: string | null | undefined): string {
  if (!value) return "nie"
  const iso = /[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`
  const seconds = Math.round((new Date(iso).getTime() - Date.now()) / 1000)
  const abs = Math.abs(seconds)
  if (abs < 45) return "gerade eben"
  if (abs < 3600) return relative.format(Math.round(seconds / 60), "minute")
  if (abs < 86400) return relative.format(Math.round(seconds / 3600), "hour")
  return relative.format(Math.round(seconds / 86400), "day")
}

export function formatValue(value: unknown, unit?: string | null): string {
  if (value === null || value === undefined || value === "") return "–"
  if (Array.isArray(value)) return value.length ? value.join(", ") : "keine"
  if (typeof value === "object") return JSON.stringify(value)
  if (unit === "s" && typeof value === "number") {
    const days = Math.floor(value / 86400)
    const hours = Math.floor((value % 86400) / 3600)
    const minutes = Math.floor((value % 3600) / 60)
    return days ? `${days} T ${hours} h` : `${hours} h ${minutes} min`
  }
  if (typeof value === "number") return `${formatNumber(value)}${unit ? ` ${unit}` : ""}`
  return `${value}${unit ? ` ${unit}` : ""}`
}

export function formatBytes(bytes: number | null | undefined): string {
  if (!bytes) return "–"
  const units = ["B", "KB", "MB", "GB"]
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit++
  }
  return `${value.toLocaleString("de-DE", { maximumFractionDigits: unit ? 1 : 0 })} ${units[unit]}`
}

const dateOnly = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium" })

export function formatDate(value: string | null | undefined): string {
  return value ? dateOnly.format(new Date(`${value.slice(0, 10)}T12:00:00`)) : "–"
}

/** "2.090 S/W · 2.909 Farbe" – leer, wenn der Drucker nicht getrennt zählt (S/W-Drucker). */
export function formatPageSplit(mono: number | null | undefined, color: number | null | undefined): string {
  if (color === null || color === undefined) return ""
  return `${formatNumber(mono ?? null)} S/W · ${formatNumber(color)} Farbe`
}
