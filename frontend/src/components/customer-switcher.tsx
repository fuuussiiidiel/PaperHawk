import { useQueryClient } from "@tanstack/react-query"
import { Building, Check, ChevronsUpDown, Layers } from "lucide-react"
import { useEffect } from "react"

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { SidebarMenu, SidebarMenuButton, SidebarMenuItem } from "@/components/ui/sidebar"
import { useCustomers } from "@/hooks/use-customers"
import { setSelectedCustomer, useSelectedCustomer } from "@/lib/customer"

/** Kundenauswahl oben in der Seitenleiste – gilt für alle Seiten. */
export function CustomerSwitcher() {
  const customers = useCustomers()
  const selected = useSelectedCustomer()
  const client = useQueryClient()
  const list = customers.data ?? []

  function choose(id: number | null) {
    if (id === selected) return
    setSelectedCustomer(id)
    // alle Daten für die neue Auswahl neu laden (Benutzer und Kundenliste bleiben)
    client.invalidateQueries({ predicate: (q) => !["me", "customers", "setup"].includes(String(q.queryKey[0])) })
  }

  // Auswahl, die es nicht (mehr) gibt oder bei nur einem Kunden: zurücksetzen
  useEffect(() => {
    if (!customers.isSuccess) return
    if (selected !== null && (list.length <= 1 || !list.some((c) => c.id === selected))) choose(null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [customers.isSuccess, list, selected])

  if (list.length <= 1) return null
  const current = list.find((c) => c.id === selected)

  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <SidebarMenuButton size="lg" className="border bg-background data-[state=open]:bg-sidebar-accent" tooltip="Kunde">
              <div className="flex size-8 shrink-0 items-center justify-center rounded-md bg-primary/15 text-primary">
                {current ? <Building className="size-4" /> : <Layers className="size-4" />}
              </div>
              <div className="grid min-w-0 flex-1 text-left leading-tight">
                <span className="text-xs text-muted-foreground">Kunde</span>
                <span className="truncate text-sm font-medium">{current?.name ?? "Alle Kunden"}</span>
              </div>
              <ChevronsUpDown className="ml-auto size-4 text-muted-foreground" />
            </SidebarMenuButton>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-(--radix-dropdown-menu-trigger-width) min-w-60">
            <DropdownMenuItem onClick={() => choose(null)}>
              <Layers /> Alle Kunden
              <span className="ml-auto text-xs text-muted-foreground tabular-nums">
                {list.reduce((sum, c) => sum + c.printers, 0)}
              </span>
              {selected === null && <Check className="size-4" />}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuLabel className="text-xs text-muted-foreground">Kunden</DropdownMenuLabel>
            {list.map((c) => (
              <DropdownMenuItem key={c.id} onClick={() => choose(c.id)}>
                <Building />
                <span className="truncate">{c.name}</span>
                <span className="ml-auto text-xs text-muted-foreground tabular-nums">{c.printers}</span>
                {selected === c.id && <Check className="size-4" />}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      </SidebarMenuItem>
    </SidebarMenu>
  )
}
