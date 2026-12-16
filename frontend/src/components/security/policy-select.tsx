import { useQuery } from "@tanstack/react-query"

import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api } from "@/lib/api"
import type { SecurityPolicy } from "@/lib/types"

const INHERIT = "inherit"

/** Auswahl der Sicherheitsrichtlinie für Standort oder Drucker ("übernehmen" = null). */
export function PolicySelect({
  id,
  value,
  onChange,
  inheritLabel,
  customerId,
}: {
  id: string
  value: number | null
  onChange: (value: number | null) => void
  inheritLabel: string
  customerId: number | null // nur gemeinsame Richtlinien und die dieses Kunden
}) {
  const policies = useQuery({
    queryKey: ["security", "policies"],
    queryFn: () => api.get<SecurityPolicy[]>("/security/policies"),
  })
  return (
    <div className="grid gap-2">
      <Label htmlFor={id}>Sicherheitsrichtlinie</Label>
      <Select value={value ? String(value) : INHERIT} onValueChange={(v) => onChange(v === INHERIT ? null : Number(v))}>
        <SelectTrigger id={id} className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={INHERIT}>{inheritLabel}</SelectItem>
          {policies.data
            ?.filter((p) => p.customer_id === null || p.customer_id === customerId)
            .map((p) => (
              <SelectItem key={p.id} value={String(p.id)}>
                {p.name}
                {p.is_default ? " (global)" : p.customer_id === null ? " (gemeinsam)" : ""}
              </SelectItem>
            ))}
        </SelectContent>
      </Select>
    </div>
  )
}

/** Zuordnung speichern, falls geändert. */
export async function assignPolicy(target: "customer" | "site" | "printer", id: number, before: number | null, after: number | null) {
  if (before === after) return
  await api.put<void>("/security/assign", { target, id, policy_id: after })
}
