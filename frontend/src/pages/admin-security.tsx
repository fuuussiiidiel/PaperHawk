import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Globe, Loader2, MoreHorizontal, Pencil, Plus, ShieldPlus, Trash2, X } from "lucide-react"
import { type FormEvent, useState } from "react"
import { toast } from "sonner"

import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { PageHeader } from "@/components/page-header"
import { CustomerSelect, useDefaultCustomer } from "@/components/customer-select"
import { SeverityBadge } from "@/components/security/badges"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { useMe } from "@/hooks/use-auth"
import { api } from "@/lib/api"
import { useSelectedCustomer } from "@/lib/customer"
import { isSuperadmin } from "@/lib/roles"
import type { SecurityCheckType, SecurityPolicy, Severity } from "@/lib/types"

export function usePolicies() {
  return useQuery({ queryKey: ["security", "policies"], queryFn: () => api.get<SecurityPolicy[]>("/security/policies") })
}

function useChecks() {
  return useQuery({ queryKey: ["security", "checks"], queryFn: () => api.get<SecurityCheckType[]>("/security/checks"), staleTime: Infinity })
}

export function SecurityPoliciesPage() {
  const client = useQueryClient()
  const policies = usePolicies()
  const { data: me } = useMe()
  const superadmin = isSuperadmin(me)
  const selected = useSelectedCustomer()
  const defaultCustomer = useDefaultCustomer(selected)
  // Vorlage: Oberadmin ohne Kundenauswahl -> gemeinsame Richtlinie, sonst für den (gewählten) Kunden
  const templateCustomer = superadmin && selected === null ? null : defaultCustomer
  const [editing, setEditing] = useState<{ policy?: SecurityPolicy } | null>(null)
  const invalidate = () => client.invalidateQueries({ queryKey: ["security"] })

  const template = useMutation({
    mutationFn: () =>
      api.post<SecurityPolicy>(
        `/security/policies/template${templateCustomer !== null ? `?customer_id=${templateCustomer}` : ""}`,
      ),
    onSuccess: (p) => {
      toast.success(`Richtlinie „${p.name}“ aus der Vorlage angelegt.`)
      invalidate()
    },
  })
  const setDefault = useMutation({
    mutationFn: (id: number | null) => api.put<void>("/security/default", { policy_id: id }),
    onSuccess: (_, id) => {
      toast.success(id ? "Globale Richtlinie festgelegt." : "Keine globale Richtlinie mehr.")
      invalidate()
    },
  })
  const remove = useMutation({
    mutationFn: (id: number) => api.delete<void>(`/security/policies/${id}`),
    onSuccess: () => {
      toast.success("Richtlinie gelöscht.")
      invalidate()
    },
  })

  return (
    <>
      <PageHeader
        title="Sicherheitsrichtlinien"
        description="Regeln für die Absicherung der Drucker. Es gilt: Richtlinie am Drucker › am Standort › beim Kunden › globale Richtlinie."
        actions={
          <>
            <Button
              variant="outline"
              onClick={() => template.mutate()}
              disabled={template.isPending || (!superadmin && templateCustomer === null)}
            >
              <ShieldPlus /> Vorlage „Basisschutz“
            </Button>
            <Button onClick={() => setEditing({})}>
              <Plus /> Neue Richtlinie
            </Button>
          </>
        }
      />
      {policies.isPending && <Skeleton className="h-48" />}
      {policies.isSuccess && policies.data.length === 0 && (
        <Card>
          <div className="px-6 py-12 text-center text-sm text-muted-foreground">
            Noch keine Richtlinie. Am einfachsten mit der Vorlage „Basisschutz“ beginnen und sie dann anpassen.
          </div>
        </Card>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        {policies.data?.map((p) => (
          <Card key={p.id} className={p.is_default ? "border-primary/50" : ""}>
            <CardHeader className="flex flex-row items-start justify-between gap-3">
              <div className="min-w-0 space-y-1">
                <CardTitle className="flex flex-wrap items-center gap-2 text-base">
                  {p.name}
                  {p.is_default && (
                    <Badge className="gap-1">
                      <Globe className="size-3" /> global
                    </Badge>
                  )}
                  {p.customer_name ? (
                    <Badge variant="outline">{p.customer_name}</Badge>
                  ) : (
                    <Badge variant="secondary">gemeinsam</Badge>
                  )}
                </CardTitle>
                {p.description && <CardDescription>{p.description}</CardDescription>}
              </div>
              {p.editable && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="icon" aria-label="Aktionen">
                    <MoreHorizontal />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onClick={() => setEditing({ policy: p })}>
                    <Pencil /> Bearbeiten
                  </DropdownMenuItem>
                  {superadmin && p.customer_id === null && (p.is_default ? (
                    <DropdownMenuItem onClick={() => setDefault.mutate(null)}>
                      <Globe /> Nicht mehr global
                    </DropdownMenuItem>
                  ) : (
                    <DropdownMenuItem onClick={() => setDefault.mutate(p.id)}>
                      <Globe /> Als globale Richtlinie festlegen
                    </DropdownMenuItem>
                  ))}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem variant="destructive" onClick={() => {
                      if (window.confirm(`Richtlinie „${p.name}“ löschen? Zuordnungen an Standorten und Druckern werden entfernt.`))
                        remove.mutate(p.id)
                    }}>
                    <Trash2 /> Löschen
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              )}
            </CardHeader>
            <CardContent className="grid gap-3">
              <div className="grid gap-1">
                {p.rules.map((r) => (
                  <div key={r.id} className="flex items-center justify-between gap-2 text-sm">
                    <span className="truncate">{r.title}</span>
                    <SeverityBadge severity={r.severity} />
                  </div>
                ))}
                {p.rules.length === 0 && <span className="text-sm text-muted-foreground">Keine Regeln.</span>}
              </div>
              <div className="border-t pt-2 text-xs text-muted-foreground">
                Gilt für <span className="font-medium text-foreground">{p.effective}</span> Drucker · zugeordnet an{" "}
                {p.customers} Kunde(n), {p.sites} Standort(en) und {p.printers} Drucker(n){p.is_default ? " · global" : ""}
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent className="max-h-[92svh] overflow-y-auto sm:max-w-2xl">
          {editing && <PolicyForm policy={editing.policy} onDone={() => setEditing(null)} />}
        </DialogContent>
      </Dialog>
    </>
  )
}

interface DraftRule {
  id?: string
  check: string
  params: Record<string, string>
  severity: Severity
}

function PolicyForm({ policy, onDone }: { policy?: SecurityPolicy; onDone: () => void }) {
  const client = useQueryClient()
  const checks = useChecks()
  const { data: me } = useMe()
  const superadmin = isSuperadmin(me)
  const selected = useSelectedCustomer()
  const defaultCustomer = useDefaultCustomer(selected)
  const [owner, setOwner] = useState<number | null>(
    policy ? policy.customer_id : superadmin && selected === null ? null : defaultCustomer,
  )
  const [name, setName] = useState(policy?.name ?? "")
  const [description, setDescription] = useState(policy?.description ?? "")
  const [rules, setRules] = useState<DraftRule[]>(
    (policy?.rules ?? []).map((r) => ({
      id: r.id,
      check: r.check,
      severity: r.severity,
      params: Object.fromEntries(Object.entries(r.params).map(([k, v]) => [k, String(v ?? "")])),
    })),
  )

  const save = useMutation({
    mutationFn: () => {
      const body = {
        customer_id: owner,
        name,
        description,
        rules: rules.map((r) => ({
          id: r.id,
          check: r.check,
          severity: r.severity,
          params: Object.fromEntries(
            Object.entries(r.params)
              .filter(([, v]) => v !== "")
              .map(([k, v]) => [k, k === "port" ? Number(v) : v]),
          ),
        })),
      }
      return policy ? api.put<SecurityPolicy>(`/security/policies/${policy.id}`, body) : api.post<SecurityPolicy>("/security/policies", body)
    },
    onSuccess: () => {
      toast.success("Richtlinie gespeichert. Neue Ergebnisse nach der nächsten Prüfung.")
      client.invalidateQueries({ queryKey: ["security"] })
      onDone()
    },
  })

  const checkById = Object.fromEntries((checks.data ?? []).map((c) => [c.id, c]))
  const update = (i: number, patch: Partial<DraftRule>) => setRules(rules.map((r, j) => (j === i ? { ...r, ...patch } : r)))

  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate()
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{policy ? "Richtlinie bearbeiten" : "Neue Richtlinie"}</DialogTitle>
        <DialogDescription>Alle Prüfungen sind nur lesend – am Drucker wird nichts verändert.</DialogDescription>
      </DialogHeader>
      {!policy && (
        <CustomerSelect
          id="pol-owner"
          label="Gehört zu"
          value={owner}
          onChange={setOwner}
          sharedLabel={superadmin ? "gemeinsam – für alle Kunden nutzbar" : undefined}
        />
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField id="pol-name" label="Name *" required value={name} onChange={(e) => setName(e.target.value)} />
        <FormField id="pol-desc" label="Beschreibung" value={description} onChange={(e) => setDescription(e.target.value)} />
      </div>

      <div className="grid gap-2">
        <Label>Regeln</Label>
        {rules.map((rule, i) => {
          const type = checkById[rule.check]
          const paramKeys = Object.keys(type?.params ?? {})
          return (
            <div key={rule.id ?? `neu-${i}`} className="grid gap-2 rounded-md border p-3">
              <div className="flex gap-2">
                <Select
                  value={rule.check}
                  onValueChange={(v) => {
                    const defaults = Object.fromEntries(
                      Object.entries(checkById[v]?.params ?? {}).map(([k, p]) => [k, p.default !== undefined ? String(p.default) : ""]),
                    )
                    update(i, { check: v, params: defaults })
                  }}
                >
                  <SelectTrigger className="min-w-0 flex-1">
                    <SelectValue placeholder="Prüfart wählen …" />
                  </SelectTrigger>
                  <SelectContent>
                    {(checks.data ?? []).map((c) => (
                      <SelectItem key={c.id} value={c.id}>
                        {c.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Select value={rule.severity} onValueChange={(v) => update(i, { severity: v as Severity })}>
                  <SelectTrigger className="w-28">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="high">hoch</SelectItem>
                    <SelectItem value="medium">mittel</SelectItem>
                    <SelectItem value="low">niedrig</SelectItem>
                  </SelectContent>
                </Select>
                <Button type="button" variant="ghost" size="icon" aria-label="Regel entfernen" onClick={() => setRules(rules.filter((_, j) => j !== i))}>
                  <X />
                </Button>
              </div>
              {type && <p className="text-xs text-muted-foreground">{type.description}</p>}
              {paramKeys.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {paramKeys.map((key) => (
                    <div key={key} className="grid gap-1">
                      <span className="text-xs text-muted-foreground">
                        {{ port: "Port", service: "Dienst (Anzeige)", community: "Community" }[key] ?? key}
                      </span>
                      <Input
                        className={key === "port" ? "h-8 w-24" : "h-8 w-40"}
                        type={key === "port" ? "number" : "text"}
                        value={rule.params[key] ?? ""}
                        onChange={(e) => update(i, { params: { ...rule.params, [key]: e.target.value } })}
                      />
                    </div>
                  ))}
                </div>
              )}
            </div>
          )
        })}
        <Button
          type="button"
          variant="outline"
          className="justify-self-start"
          onClick={() => setRules([...rules, { check: "port_closed", severity: "medium", params: { port: "", service: "" } }])}
        >
          <Plus /> Regel hinzufügen
        </Button>
      </div>

      <FormError error={save.error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          Abbrechen
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" />}
          Speichern
        </Button>
      </DialogFooter>
    </form>
  )
}
