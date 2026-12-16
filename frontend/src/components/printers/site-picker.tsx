import { MapPin } from "lucide-react"
import { useMemo, useState } from "react"

import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { useSites } from "@/hooks/use-sites"
import type { PrinterSummary } from "@/lib/types"

/** Auswahl: "alle", "ort:<Kunde>:<Ort>" (alle Gebäude eines Orts), "<Standort-ID>" oder "ohne". */
export type SiteSelection = string

const STORAGE_KEY = "paperhawk.dashboard.standort"

export function useSiteSelection(): [SiteSelection, (value: SiteSelection) => void] {
  const [value, setValue] = useState<SiteSelection>(() => {
    try {
      return localStorage.getItem(STORAGE_KEY) || "alle"
    } catch {
      return "alle"
    }
  })
  function set(next: SiteSelection) {
    setValue(next)
    try {
      localStorage.setItem(STORAGE_KEY, next)
    } catch {
      /* ohne Speicher geht es auch */
    }
  }
  return [value, set]
}

export function matchesSite(printer: PrinterSummary, selection: SiteSelection): boolean {
  if (selection === "alle") return true
  if (selection === "ohne") return !printer.site
  if (selection.startsWith("ort:")) {
    const [, customer, ...city] = selection.split(":")
    return String(printer.customer?.id) === customer && printer.site?.city === city.join(":")
  }
  return String(printer.site?.id) === selection
}

export function SitePicker({
  printers,
  value,
  onChange,
}: {
  printers: PrinterSummary[]
  value: SiteSelection
  onChange: (value: SiteSelection) => void
}) {
  const sites = useSites()
  const groups = useMemo(() => {
    const count = new Map<string, number>()
    for (const p of printers) {
      const key = p.site ? String(p.site.id) : "ohne"
      count.set(key, (count.get(key) ?? 0) + 1)
    }
    // Gruppen: Kunde + Ort (bei nur einem Kunden nur Ort)
    const multi = new Set((sites.data ?? []).map((s) => s.customer_id)).size > 1
    const byCity = new Map<string, { key: string; label: string; city: string; buildings: { id: number; building: string; n: number }[] }>()
    for (const s of sites.data ?? []) {
      const key = `${s.customer_id}:${s.city}`
      const group = byCity.get(key) ?? { key, label: multi ? `${s.customer_name} · ${s.city}` : s.city, city: s.city, buildings: [] }
      group.buildings.push({ id: s.id, building: s.building, n: count.get(String(s.id)) ?? 0 })
      byCity.set(key, group)
    }
    return {
      cities: [...byCity.values()]
        .sort((a, b) => a.label.localeCompare(b.label, "de"))
        .map((g) => ({
          ...g,
          total: g.buildings.reduce((sum, b) => sum + b.n, 0),
          buildings: g.buildings.sort((a, b) => a.building.localeCompare(b.building, "de")),
        })),
      without: count.get("ohne") ?? 0,
    }
  }, [printers, sites.data])

  // gespeicherte Auswahl gibt es nicht mehr (Standort gelöscht) -> alle
  const known =
    value === "alle" ||
    (value === "ohne" && groups.without > 0) ||
    groups.cities.some((c) => `ort:${c.key}` === value || c.buildings.some((b) => String(b.id) === value))
  const current = sites.isSuccess && !known ? "alle" : value
  const label =
    current === "alle"
      ? "Alle Standorte"
      : current === "ohne"
        ? "ohne Standort"
        : current.startsWith("ort:")
          ? `${groups.cities.find((c) => `ort:${c.key}` === current)?.label ?? ""} – alle Gebäude`
          : (sites.data?.find((s) => String(s.id) === current)?.label ?? "Standort")

  return (
    <Select value={current} onValueChange={onChange}>
      <SelectTrigger className="w-full sm:w-72 *:data-[slot=select-value]:min-w-0 *:data-[slot=select-value]:flex-1 *:data-[slot=select-value]:justify-start" aria-label="Standort">
        <MapPin className="text-muted-foreground" />
        <SelectValue>{label}</SelectValue>
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="alle">
          Alle Standorte <Count n={printers.length} />
        </SelectItem>
        {groups.cities.map((c) => (
          <SelectGroup key={c.key}>
            <SelectSeparator />
            <SelectLabel>{c.label}</SelectLabel>
            {c.buildings.length > 1 && (
              <SelectItem value={`ort:${c.key}`}>
                {c.city} – alle Gebäude <Count n={c.total} />
              </SelectItem>
            )}
            {c.buildings.map((b) => (
              <SelectItem key={b.id} value={String(b.id)}>
                {c.buildings.length > 1 ? b.building : `${c.city}, ${b.building}`} <Count n={b.n} />
              </SelectItem>
            ))}
          </SelectGroup>
        ))}
        {groups.without > 0 && (
          <>
            <SelectSeparator />
            <SelectItem value="ohne">
              ohne Standort <Count n={groups.without} />
            </SelectItem>
          </>
        )}
      </SelectContent>
    </Select>
  )
}

function Count({ n }: { n: number }) {
  return <span className="text-xs text-muted-foreground tabular-nums">({n})</span>
}
