import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Gauge, Loader2 } from "lucide-react"
import { useEffect, useState } from "react"
import { Link } from "react-router"
import { toast } from "sonner"

import { PageHeader } from "@/components/page-header"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useMe } from "@/hooks/use-auth"
import { useCustomers } from "@/hooks/use-customers"
import { api } from "@/lib/api"
import { useSelectedCustomer } from "@/lib/customer"
import { isSuperadmin } from "@/lib/roles"
import type { Customer } from "@/lib/types"

/** Einstellungen je Kunde – von Administratoren des Kunden selbst gepflegt. */
export function CustomerSettingsPage() {
  const { data: me } = useMe()
  const customers = useCustomers()
  const selected = useSelectedCustomer()
  const defaults = useQuery({
    queryKey: ["customers", "defaults"],
    queryFn: () => api.get<{ low_supply_percent: number }>("/customers/settings/defaults"),
  })
  const rows = (customers.data ?? []).filter((c) => selected === null || c.id === selected)
  const global = defaults.data?.low_supply_percent

  return (
    <>
      <PageHeader
        title="Kundeneinstellungen"
        description="Vorgaben, die für alle Drucker eines Kunden gelten – einzelne Drucker können abweichen (Drucker bearbeiten)."
      />
      <Card className="gap-0 pb-0">
        <CardHeader className="pb-4">
          <CardTitle className="flex items-center gap-2 text-base">
            <Gauge className="size-4" /> Warnschwelle Verbrauchsmaterial
          </CardTitle>
          <CardDescription>
            Ab diesem Füllstand gilt Toner, Tinte usw. als „niedrig“ (Warnung, Bestellliste, Benachrichtigung). Reihenfolge:
            am Drucker › beim Kunden › Vorgabe für alle{global !== undefined ? ` (${global} %)` : ""}.
            {isSuperadmin(me) && (
              <>
                {" "}
                Die Vorgabe für alle steht unter{" "}
                <Link to="/admin/einstellungen" className="underline underline-offset-2">
                  System → Einstellungen
                </Link>
                .
              </>
            )}
          </CardDescription>
        </CardHeader>
        <CardContent className="px-0">
          {customers.isPending ? (
            <Skeleton className="mx-6 mb-6 h-16" />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-6">Kunde</TableHead>
                  <TableHead>Warnschwelle</TableHead>
                  <TableHead className="pr-6">Gilt</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((c) => (
                  <ThresholdRow key={c.id} customer={c} global={global} />
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </>
  )
}

function ThresholdRow({ customer, global }: { customer: Customer; global: number | undefined }) {
  const client = useQueryClient()
  const [value, setValue] = useState(customer.low_supply_percent ? String(customer.low_supply_percent) : "")
  useEffect(() => setValue(customer.low_supply_percent ? String(customer.low_supply_percent) : ""), [customer.low_supply_percent])
  const save = useMutation({
    mutationFn: () =>
      api.put<Customer>(`/customers/${customer.id}/settings`, {
        low_supply_percent: value.trim() ? Number(value) : null,
      }),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["customers"] })
      client.invalidateQueries({ queryKey: ["printers"] })
      toast.success(`Gespeichert – die Drucker von „${customer.name}“ werden neu bewertet.`)
    },
    onError: (e) => toast.error(e.message),
  })
  const dirty = (value.trim() ? Number(value) : null) !== customer.low_supply_percent
  const effective = customer.low_supply_percent ?? global
  return (
    <TableRow>
      <TableCell className="pl-6 font-medium">{customer.name}</TableCell>
      <TableCell>
        <form
          className="flex items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <Input
            type="number"
            min={1}
            max={50}
            className="w-28"
            disabled={!customer.editable}
            placeholder={global !== undefined ? `leer = ${global}` : "leer"}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            aria-label={`Warnschwelle für ${customer.name}`}
          />
          <span className="text-sm text-muted-foreground">%</span>
          {customer.editable && (
            <Button type="submit" size="sm" variant="outline" disabled={!dirty || save.isPending}>
              {save.isPending && <Loader2 className="animate-spin" />} Speichern
            </Button>
          )}
        </form>
      </TableCell>
      <TableCell className="pr-6 text-sm text-muted-foreground">
        {effective !== undefined ? `${effective} %` : "–"} {customer.low_supply_percent ? "(eigene)" : "(Vorgabe für alle)"}
      </TableCell>
    </TableRow>
  )
}
