import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Globe, KeyRound, Loader2, MoreHorizontal, Network, Pencil, Plus, Trash2 } from "lucide-react"
import { type FormEvent, useState } from "react"
import { toast } from "sonner"

import { cleanSnmp, cleanWeb, SnmpFields, WebFields } from "@/components/credentials/access-fields"
import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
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
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { CustomerSelect, useDefaultCustomer } from "@/components/customer-select"
import { useMe } from "@/hooks/use-auth"
import { useSites } from "@/hooks/use-sites"
import { useSelectedCustomer } from "@/lib/customer"
import { isSuperadmin } from "@/lib/roles"
import { api } from "@/lib/api"
import { formatDateTime } from "@/lib/format"
import type { Credential, SnmpInput, WebInput } from "@/lib/types"
import { cn } from "@/lib/utils"

type Kind = "snmp" | "web"
const ALL = "__alle__"

interface Options {
  vendors: { id: string; name: string }[]
  models: { model: string; vendor: string | null }[]
}

function useCredentials() {
  return useQuery({ queryKey: ["credentials"], queryFn: () => api.get<Credential[]>("/credentials") })
}

function ScopeChips({ c }: { c: Credential }) {
  if (!c.customer_id && !c.site_label && !c.vendor && !c.model) return <Badge variant="secondary">global</Badge>
  return (
    <div className="flex flex-wrap gap-1">
      {c.customer_name ? (
        <Badge variant="outline">Kunde: {c.customer_name}</Badge>
      ) : (
        <Badge variant="secondary">alle Kunden</Badge>
      )}
      {c.site_label && <Badge variant="outline">Standort: {c.site_label}</Badge>}
      {c.vendor && <Badge variant="outline">Hersteller: {c.vendor}</Badge>}
      {c.model && <Badge variant="outline">Modell: {c.model}</Badge>}
    </div>
  )
}

export function CredentialsPage() {
  const [kind, setKind] = useState<Kind>("snmp")
  const credentials = useCredentials()
  const client = useQueryClient()
  const [editing, setEditing] = useState<{ credential?: Credential } | null>(null)
  const { data: me } = useMe()
  const rows = (credentials.data ?? []).filter((c) => c.kind === kind)

  const remove = useMutation({
    mutationFn: (c: Credential) => api.delete<void>(`/credentials/${c.id}`),
    onSuccess: () => {
      toast.success("Zugangsdaten gelöscht.")
      client.invalidateQueries({ queryKey: ["credentials"] })
      client.invalidateQueries({ queryKey: ["printers"] })
    },
    onError: (e) => toast.error(e.message),
  })

  return (
    <>
      <PageHeader
        title="Zugangsdaten"
        description="SNMP-Zugänge und Anmeldungen für die Weboberflächen der Drucker – verschlüsselt gespeichert."
        actions={
          <Button onClick={() => setEditing({})}>
            <Plus /> Zugangsdaten hinzufügen
          </Button>
        }
      />

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-md border p-0.5" role="tablist">
          {(
            [
              ["snmp", "SNMP", Network],
              ["web", "Drucker-Weboberfläche", Globe],
            ] as const
          ).map(([key, label, Icon]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={kind === key}
              onClick={() => setKind(key)}
              className={cn(
                "inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-sm font-medium transition-colors",
                kind === key ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent",
              )}
            >
              <Icon className="size-4" /> {label}
            </button>
          ))}
        </div>
        <p className="text-xs text-muted-foreground">
          Rangfolge: am Drucker › Standort › Kunde (jeweils mit Modell › Hersteller › allgemein) › Modell › Hersteller ›
          global
        </p>
      </div>

      {kind === "snmp" &&
        isSuperadmin(me) &&
        credentials.isSuccess &&
        !rows.some((c) => !c.customer_id && !c.site_id && !c.vendor && !c.model) && (
        <div className="mb-4 rounded-md border border-warning/40 bg-warning/12 px-3 py-2 text-sm text-amber-800 dark:text-warning">
          Es gibt keinen <span className="font-medium">globalen</span> SNMP-Eintrag. Für Drucker ohne passenden Eintrag
          gilt dann der Wert aus config.yaml (meist v2c „public“). Empfehlung: einen Eintrag ohne Standort, Hersteller
          und Modell anlegen.
        </div>
      )}

      <Card className="py-0">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="pl-4">Gilt für</TableHead>
              <TableHead>Zugang</TableHead>
              <TableHead className="text-right">Drucker</TableHead>
              <TableHead className="hidden lg:table-cell">Notiz</TableHead>
              <TableHead className="hidden md:table-cell">Geändert</TableHead>
              <TableHead className="w-12" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {credentials.isPending && (
              <TableRow>
                <TableCell colSpan={6} className="pl-4">
                  <Skeleton className="h-8 w-full" />
                </TableCell>
              </TableRow>
            )}
            {rows.map((c) => (
              <TableRow key={c.id}>
                <TableCell className="pl-4">
                  <ScopeChips c={c} />
                </TableCell>
                <TableCell>
                  <span className="inline-flex items-center gap-1.5 text-sm">
                    <KeyRound className="size-3.5 text-muted-foreground" />
                    {c.summary}
                  </span>
                </TableCell>
                <TableCell className="text-right tabular-nums" title="Drucker, für die diese Angabe gerade gilt">
                  {c.printers}
                </TableCell>
                <TableCell className="hidden max-w-xs truncate text-sm text-muted-foreground lg:table-cell">
                  {c.notes || "–"}
                </TableCell>
                <TableCell className="hidden text-xs text-muted-foreground md:table-cell">
                  {formatDateTime(c.updated_at)}
                </TableCell>
                <TableCell className="pr-4 text-right">
                  {!c.editable ? (
                    <span className="text-xs text-muted-foreground" title="Gemeinsame Zugangsdaten pflegt der Oberadmin">
                      gemeinsam
                    </span>
                  ) : (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="ghost" size="icon" aria-label="Aktionen">
                        <MoreHorizontal />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem onClick={() => setEditing({ credential: c })}>
                        <Pencil /> Bearbeiten
                      </DropdownMenuItem>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem variant="destructive" onClick={() => remove.mutate(c)}>
                        <Trash2 /> Löschen
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                  )}
                </TableCell>
              </TableRow>
            ))}
            {credentials.isSuccess && rows.length === 0 && (
              <TableRow>
                <TableCell colSpan={6} className="py-10 text-center text-muted-foreground">
                  {kind === "snmp"
                    ? "Keine SNMP-Zugänge hinterlegt."
                    : "Noch keine Anmeldedaten für Drucker-Weboberflächen hinterlegt."}
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </Card>

      <Dialog open={!!editing} onOpenChange={(open) => !open && setEditing(null)}>
        <DialogContent className="sm:max-w-lg">
          {editing && (
            <CredentialForm kind={editing.credential?.kind ?? kind} credential={editing.credential} onDone={() => setEditing(null)} />
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}

function CredentialForm({ kind, credential, onDone }: { kind: Kind; credential?: Credential; onDone: () => void }) {
  const client = useQueryClient()
  const sites = useSites()
  const { data: me } = useMe()
  const superadmin = isSuperadmin(me)
  const selected = useSelectedCustomer()
  const defaultCustomer = useDefaultCustomer(selected)
  const options = useQuery({ queryKey: ["credentials", "options"], queryFn: () => api.get<Options>("/credentials/options") })
  const [customerId, setCustomerId] = useState<number | null>(
    credential ? credential.customer_id : superadmin && selected === null ? null : defaultCustomer,
  )
  const [scope, setScope] = useState({
    site_id: credential?.site_id ? String(credential.site_id) : ALL,
    vendor: credential?.vendor ?? ALL,
    model: credential?.model ?? "",
  })
  const [snmp, setSnmp] = useState<SnmpInput>({
    version: credential?.snmp_version ?? "2c",
    user: credential?.snmp_user ?? "",
    auth_protocol: credential?.snmp_auth_protocol ?? "SHA256",
    priv_protocol: credential?.snmp_priv_protocol ?? "AES",
    context: credential?.snmp_context ?? "",
  })
  const [web, setWeb] = useState<WebInput>({ username: credential?.web_username ?? "" })
  const [notes, setNotes] = useState(credential?.notes ?? "")

  const save = useMutation({
    mutationFn: () => {
      const body = {
        kind,
        customer_id: customerId,
        site_id: scope.site_id === ALL ? null : Number(scope.site_id),
        vendor: scope.vendor === ALL ? null : scope.vendor,
        model: scope.model.trim() || null,
        notes,
        ...(kind === "snmp" ? { snmp: cleanSnmp(snmp) } : { web: cleanWeb(web) }),
      }
      return credential
        ? api.put<Credential>(`/credentials/${credential.id}`, body)
        : api.post<Credential>("/credentials", body)
    },
    onSuccess: () => {
      toast.success("Zugangsdaten gespeichert.")
      client.invalidateQueries({ queryKey: ["credentials"] })
      client.invalidateQueries({ queryKey: ["printers"] })
      onDone()
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate()
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>
          {credential ? "Zugangsdaten bearbeiten" : kind === "snmp" ? "SNMP-Zugang hinzufügen" : "Anmeldung für Drucker-Weboberfläche"}
        </DialogTitle>
        <DialogDescription>
          Felder leer lassen = gilt für alle. Die genaueste passende Angabe gewinnt; am Drucker selbst eingetragene
          Zugangsdaten haben immer Vorrang.
        </DialogDescription>
      </DialogHeader>

      <div className="grid gap-3 rounded-md border p-3">
        <div className="text-xs font-medium text-muted-foreground uppercase">Gilt für</div>
        <CustomerSelect
          id="cred-customer"
          label="Kunde"
          value={customerId}
          onChange={(v) => {
            setCustomerId(v)
            setScope({ ...scope, site_id: ALL })
          }}
          sharedLabel={superadmin ? "alle Kunden (gemeinsam)" : undefined}
        />
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="grid gap-2">
            <Label>Standort</Label>
            <Select
              value={scope.site_id}
              onValueChange={(v) => setScope({ ...scope, site_id: v })}
              disabled={customerId === null}
            >
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL}>alle Standorte</SelectItem>
                {(sites.data ?? []).filter((s) => s.customer_id === customerId).map((s) => (
                  <SelectItem key={s.id} value={String(s.id)}>
                    {s.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-2">
            <Label>Hersteller</Label>
            <Select value={scope.vendor} onValueChange={(v) => setScope({ ...scope, vendor: v })}>
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL}>alle Hersteller</SelectItem>
                {(options.data?.vendors ?? []).map((v) => (
                  <SelectItem key={v.id} value={v.id}>
                    {v.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
        <FormField
          id="cred-model"
          label="Modell"
          placeholder="alle Modelle"
          list="cred-models"
          value={scope.model}
          onChange={(e) => setScope({ ...scope, model: e.target.value })}
        />
        <datalist id="cred-models">
          {(options.data?.models ?? [])
            .filter((m) => scope.vendor === ALL || m.vendor === scope.vendor)
            .map((m) => (
              <option key={m.model} value={m.model} />
            ))}
        </datalist>
      </div>

      {kind === "snmp" ? (
        <SnmpFields value={snmp} onChange={setSnmp} hasSecret={!!credential} idPrefix="cred-snmp" />
      ) : (
        <WebFields value={web} onChange={setWeb} hasSecret={!!credential} idPrefix="cred-web" />
      )}
      <FormField id="cred-notes" label="Notiz (optional)" value={notes} onChange={(e) => setNotes(e.target.value)} />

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
