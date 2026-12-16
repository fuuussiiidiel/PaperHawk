import { cn } from "@/lib/utils"
import type { Supply } from "@/lib/types"

// Farbe anhand prtMarkerColorantValue bzw. Bezeichnung. Werte als CSS-Variablen (hell/dunkel
// getrennt, mit dem Paletten-Validator geprüft) – siehe index.css.
export type TonerColor = "black" | "cyan" | "magenta" | "yellow"

const COLORS: [RegExp, TonerColor][] = [
  [/black|schwarz|\bbk\b|\bk\b/i, "black"],
  [/cyan/i, "cyan"],
  [/magenta/i, "magenta"],
  [/yellow|gelb/i, "yellow"],
]

export const TONER_LABEL: Record<TonerColor, string> = {
  black: "Schwarz",
  cyan: "Cyan",
  magenta: "Magenta",
  yellow: "Gelb",
}

export function tonerColor(supply: { color?: string | null; description?: string | null }): TonerColor | null {
  const text = `${supply.color ?? ""} ${supply.description ?? ""}`
  for (const [pattern, color] of COLORS) if (pattern.test(text)) return color
  return null
}

export function supplyColor(supply: { color?: string | null; description?: string | null }): string | null {
  const toner = tonerColor(supply)
  return toner ? `var(--toner-${toner})` : null
}

const STATE_TEXT: Record<Supply["state"], string> = {
  ok: "",
  low: "niedrig",
  empty: "leer",
  some_remaining: "vorhanden",
  unknown: "unbekannt",
}

// Auffangbehälter (Resttoner): der Drucker meldet den freien Platz, nicht einen Füllstand
const RECEPTACLE_TEXT: Record<Supply["state"], string> = {
  ok: "",
  low: "fast voll",
  empty: "voll",
  some_remaining: "Platz frei",
  unknown: "unbekannt",
}

export function SupplyBar({ supply, compact = false }: { supply: Supply; compact?: boolean }) {
  const color = supplyColor(supply)
  const percent = supply.percent
  const known = percent !== null
  const receptacle = supply.kind === "Auffangbehälter"
  const label = receptacle
    ? RECEPTACLE_TEXT[supply.state] || (known ? `${percent} % frei` : "")
    : known
      ? `${percent} %`
      : STATE_TEXT[supply.state]
  return (
    <div className={cn("grid gap-1", compact ? "text-xs" : "text-sm")}>
      <div className="flex items-baseline justify-between gap-2">
        <span className="truncate text-muted-foreground" title={supply.description ?? undefined}>
          {supply.description || supply.type || "Verbrauchsmaterial"}
        </span>
        <span
          className={cn(
            "shrink-0 tabular-nums font-medium",
            supply.state === "empty" && "text-destructive",
            supply.state === "low" && "text-amber-600 dark:text-warning",
            !known && supply.state !== "empty" && "font-normal text-muted-foreground",
            receptacle && supply.state === "some_remaining" && "text-success",
          )}
        >
          {label}
        </span>
      </div>
      <div className={cn("overflow-hidden rounded-full bg-muted", compact ? "h-1.5" : "h-2")}>
        {known ? (
          <div
            className={cn(
              "h-full rounded-full transition-all",
              !color && (supply.state === "empty" ? "bg-destructive" : supply.state === "low" ? "bg-warning" : "bg-primary"),
            )}
            style={{ width: `${Math.max(percent, 2)}%`, ...(color ? { backgroundColor: color } : {}) }}
          />
        ) : supply.state === "some_remaining" ? (
          <div
            className="h-full w-full opacity-40"
            style={{
              // Auffangbehälter mit Platz = alles in Ordnung -> grün; sonst Farbe des Materials
              backgroundImage: `repeating-linear-gradient(45deg, ${receptacle ? "var(--success)" : (color ?? "var(--primary)")} 0 6px, transparent 6px 12px)`,
            }}
          />
        ) : receptacle && (supply.state === "empty" || supply.state === "low") ? (
          <div className={cn("h-full w-full rounded-full", supply.state === "empty" ? "bg-destructive" : "bg-warning")} />
        ) : null}
      </div>
    </div>
  )
}
