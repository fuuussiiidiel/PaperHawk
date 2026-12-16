import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { useCollectors } from "@/hooks/use-collectors"

const DIRECT = "direkt"

/** Abfrageweg: direkt vom Server oder über einen Sammler dieses Kunden. Ohne Sammler nicht sichtbar. */
export function CollectorSelect({
  id,
  customerId,
  value,
  onChange,
  label = "Abfrage über",
}: {
  id: string
  customerId: number | null
  value: number | null
  onChange: (value: number | null) => void
  label?: string
}) {
  const collectors = useCollectors()
  const options = (collectors.data ?? []).filter((c) => c.customer_id === customerId && (c.status !== "revoked" || c.id === value))
  if (!options.length && value === null) return null
  return (
    <div className="grid gap-2">
      <Label htmlFor={id}>{label}</Label>
      <Select value={value === null ? DIRECT : String(value)} onValueChange={(v) => onChange(v === DIRECT ? null : Number(v))}>
        <SelectTrigger id={id} className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={DIRECT}>PaperHawk-Server (direkt)</SelectItem>
          {options.map((c) => (
            <SelectItem key={c.id} value={String(c.id)}>
              Sammler „{c.name}“{c.online ? "" : c.status === "pending" ? " (noch nicht gekoppelt)" : " (offline)"}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <p className="text-xs text-muted-foreground">
        Über einen Sammler, wenn das Kundennetz vom Server nicht direkt erreichbar ist (z. B. gleiche Fritzbox-Netze).
      </p>
    </div>
  )
}
