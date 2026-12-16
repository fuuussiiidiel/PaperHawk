import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { useCustomers } from "@/hooks/use-customers"

const NONE = "gemeinsam"

/** Auswahl eines Kunden, den der Angemeldete verwalten darf. Mit `sharedLabel` auch „gemeinsam“ (null). */
export function CustomerSelect({
  id,
  value,
  onChange,
  label = "Kunde *",
  sharedLabel,
  disabled,
}: {
  id: string
  value: number | null
  onChange: (value: number | null) => void
  label?: string
  sharedLabel?: string
  disabled?: boolean
}) {
  const customers = useCustomers()
  const editable = (customers.data ?? []).filter((c) => c.editable)
  return (
    <div className="grid gap-2">
      <Label htmlFor={id}>{label}</Label>
      <Select
        value={value === null ? (sharedLabel ? NONE : "") : String(value)}
        onValueChange={(v) => onChange(v === NONE ? null : Number(v))}
        disabled={disabled}
      >
        <SelectTrigger id={id} className="w-full">
          <SelectValue placeholder="Kunde wählen …" />
        </SelectTrigger>
        <SelectContent>
          {sharedLabel && <SelectItem value={NONE}>{sharedLabel}</SelectItem>}
          {editable.map((c) => (
            <SelectItem key={c.id} value={String(c.id)}>
              {c.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
}

/** Mehrere Kunden sichtbar und keiner gewählt -> Kundenspalten/-gruppen anzeigen. */
export function useShowCustomer(selected: number | null): boolean {
  const customers = useCustomers()
  return selected === null && (customers.data?.length ?? 0) > 1
}

/** Vorbelegung für neue Einträge: gewählter Kunde, sonst der einzige verwaltbare. */
export function useDefaultCustomer(selected: number | null): number | null {
  const customers = useCustomers()
  if (selected !== null) return selected
  const editable = (customers.data ?? []).filter((c) => c.editable)
  return editable.length === 1 ? editable[0].id : null
}
