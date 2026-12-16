import { useQueryClient } from "@tanstack/react-query"
import { ChevronDown, KeyRound, Loader2, Plus } from "lucide-react"
import { type FormEvent, useState } from "react"
import { useNavigate } from "react-router"
import { toast } from "sonner"

import { cleanSnmp, cleanWeb, SnmpFields, WebFields } from "@/components/credentials/access-fields"
import { FormError } from "@/components/form-error"
import { CollectorSelect } from "@/components/collector-select"
import { FormField } from "@/components/form-field"
import { assignPolicy, PolicySelect } from "@/components/security/policy-select"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { useSavePrinter } from "@/hooks/use-printers"
import { useCustomers } from "@/hooks/use-customers"
import { useSites } from "@/hooks/use-sites"
import type { PrinterDetail, Site, SnmpInput, WebInput } from "@/lib/types"
import { cn } from "@/lib/utils"
import { SiteForm } from "@/pages/admin-sites"

export function PrinterDialog({
  open,
  onOpenChange,
  printer,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  printer?: PrinterDetail
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92svh] overflow-y-auto sm:max-w-xl">
        {open && <PrinterForm printer={printer} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}

function PrinterForm({ printer, onDone }: { printer?: PrinterDetail; onDone: () => void }) {
  const save = useSavePrinter()
  const client = useQueryClient()
  const sites = useSites()
  const navigate = useNavigate()
  const [creatingSite, setCreatingSite] = useState(false)
  // Standorte nach Kunde gruppiert (nur Kunden, die der Angemeldete verwalten darf)
  const customers = useCustomers()
  const editableCustomers = new Set((customers.data ?? []).filter((c) => c.editable).map((c) => c.id))
  const siteGroups = [
    ...(sites.data ?? [])
      .filter((s) => editableCustomers.has(s.customer_id))
      .reduce((map, s) => map.set(s.customer_name, [...(map.get(s.customer_name) ?? []), s]), new Map<string, Site[]>())
      .entries(),
  ].sort((a, b) => a[0].localeCompare(b[0], "de"))
  const [form, setForm] = useState({
    host: printer?.host ?? "",
    name: printer?.name ?? "",
    site_id: printer?.site ? String(printer.site.id) : "",
    floor: printer?.floor ?? "",
    room: printer?.room ?? "",
    user_name: printer?.user_name ?? "",
    notes: printer?.notes ?? "",
    enabled: printer?.enabled ?? true,
    snmp_port: printer?.snmp_port ? String(printer.snmp_port) : "",
    low_supply_percent: printer?.low_supply_percent ? String(printer.low_supply_percent) : "",
  })
  const savedWeb = printer?.web_ui_address ?? null
  const [webMode, setWebMode] = useState<string>(
    savedWeb === null ? "auto" : savedWeb === "http" || savedWeb === "https" ? savedWeb : "custom",
  )
  const [webAddress, setWebAddress] = useState(savedWeb && savedWeb.includes("://") ? savedWeb : "")
  const snmpOwn = printer?.snmp_access.source === "printer"
  const webOwn = printer?.web_access.source === "printer"
  const [showAccess, setShowAccess] = useState(snmpOwn || webOwn || !!printer?.snmp_port || savedWeb !== null)
  const [useSnmp, setUseSnmp] = useState(snmpOwn)
  const [useWeb, setUseWeb] = useState(webOwn)
  const [snmp, setSnmp] = useState<SnmpInput>({
    version: (snmpOwn && printer?.snmp_access.version) || "2c",
    user: printer?.snmp_access.user ?? "",
    auth_protocol: printer?.snmp_access.auth_protocol ?? "SHA256",
    priv_protocol: printer?.snmp_access.priv_protocol ?? "AES",
    context: printer?.snmp_access.context ?? "",
  })
  const [web, setWeb] = useState<WebInput>({ username: printer?.web_access.username ?? "" })
  const [siteError, setSiteError] = useState<string | null>(null)
  const [policyId, setPolicyId] = useState<number | null>(printer?.security_policy_id ?? null)
  const selectedSite = sites.data?.find((s) => String(s.id) === form.site_id)
  const [collectorId, setCollectorId] = useState<number | null>(printer?.collector?.id ?? null)

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!form.site_id) {
      setSiteError("Bitte einen Standort (Ort und Gebäude) auswählen.")
      return
    }
    setSiteError(null)
    const body: Record<string, unknown> = {
      ...form,
      site_id: Number(form.site_id),
      snmp_port: form.snmp_port.trim() ? Number(form.snmp_port) : null,
      low_supply_percent: form.low_supply_percent.trim() ? Number(form.low_supply_percent) : null,
      collector_id: collectorId,
      web_ui_address: webMode === "auto" ? null : webMode === "custom" ? webAddress.trim() || null : webMode,
    }
    if (useSnmp) body.snmp_override = cleanSnmp(snmp)
    else if (snmpOwn) body.snmp_override = null
    if (useWeb) body.web_override = cleanWeb(web)
    else if (webOwn) body.web_override = null
    if (!printer) delete body.enabled
    save.mutate(
      { id: printer?.id, body },
      {
        onSuccess: async (saved) => {
          try {
            await assignPolicy("printer", saved.id, printer?.security_policy_id ?? null, policyId)
            client.invalidateQueries({ queryKey: ["printers", saved.id] })
            client.invalidateQueries({ queryKey: ["security"] })
          } catch {
            toast.error("Die Sicherheitsrichtlinie konnte nicht zugeordnet werden.")
          }
          if (printer) {
            toast.success("Änderungen gespeichert.")
          } else if (saved.reachable) {
            toast.success(`${saved.display_name} hinzugefügt`, {
              description: saved.profile_name ? `Erkannt als ${saved.profile_name}` : undefined,
            })
          } else {
            toast.warning(`${saved.host} hinzugefügt, antwortet aber nicht`, {
              description: "Adresse, SNMP-Zugangsdaten und Firewall (UDP 161) prüfen.",
            })
          }
          onDone()
          if (!printer) navigate(`/drucker/${saved.id}`)
        },
      },
    )
  }

  const set = (key: "host" | "name" | "floor" | "room" | "user_name" | "notes" | "low_supply_percent") =>
    (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [key]: e.target.value })

  if (creatingSite) {
    return (
      <SiteForm
        customerId={selectedSite?.customer_id ?? null}
        onDone={(saved) => {
          setCreatingSite(false)
          if (saved) setForm((f) => ({ ...f, site_id: String(saved.id) }))
        }}
      />
    )
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{printer ? "Drucker bearbeiten" : "Drucker hinzufügen"}</DialogTitle>
        <DialogDescription>
          {printer ? printer.host : "PaperHawk fragt den Drucker sofort ab und erkennt Hersteller und Modell automatisch."}
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField
          id="p-host"
          label="IP-Adresse oder Hostname *"
          placeholder="z. B. 192.168.10.20"
          required
          autoFocus={!printer}
          autoComplete="off"
          value={form.host}
          onChange={set("host")}
        />
        <FormField
          id="p-name"
          label="Anzeigename"
          placeholder="leer = Name aus dem Drucker"
          value={form.name}
          onChange={set("name")}
        />
      </div>

      <div className="grid gap-2">
        <Label>Standort (Ort, Gebäude) *</Label>
        <div className="flex gap-2">
          <Select
            value={form.site_id}
            onValueChange={(v) => {
              const next = sites.data?.find((s) => String(s.id) === v)
              if (next?.customer_id !== selectedSite?.customer_id) setCollectorId(null)
              setForm({ ...form, site_id: v })
            }}
          >
            <SelectTrigger className={cn("w-full min-w-0 flex-1", siteError && "border-destructive")}>
              <SelectValue placeholder="Standort wählen …" />
            </SelectTrigger>
            <SelectContent>
              {siteGroups.map(([customer, list]) => (
                <SelectGroup key={customer}>
                  {siteGroups.length > 1 && <SelectLabel>{customer}</SelectLabel>}
                  {list.map((s) => (
                    <SelectItem key={s.id} value={String(s.id)}>
                      {s.label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              ))}
            </SelectContent>
          </Select>
          <Button type="button" variant="outline" onClick={() => setCreatingSite(true)}>
            <Plus /> Neu
          </Button>
        </div>
        {siteError && <p className="text-xs text-destructive">{siteError}</p>}
        {sites.isSuccess && sites.data.length === 0 && (
          <p className="text-xs text-muted-foreground">Noch keine Standorte – mit „Neu“ den ersten anlegen.</p>
        )}
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        <FormField id="p-floor" label="Etage" placeholder="z. B. 1. OG" value={form.floor} onChange={set("floor")} />
        <FormField id="p-room" label="Raum" placeholder="z. B. 104" value={form.room} onChange={set("room")} />
        <FormField id="p-user" label="Nutzer" placeholder="z. B. Bürgerbüro" value={form.user_name} onChange={set("user_name")} />
      </div>
      <FormField id="p-notes" label="Notiz" value={form.notes} onChange={set("notes")} />
      <FormField
        id="p-low"
        label="Warnschwelle Verbrauchsmaterial (%)"
        type="number"
        min={1}
        max={50}
        placeholder={
          printer && printer.low_supply_source !== "printer"
            ? `leer = ${printer.low_supply_effective} % (${printer.low_supply_source === "customer" ? "Vorgabe des Kunden" : "Vorgabe für alle"})`
            : "leer = Vorgabe des Kunden bzw. für alle"
        }
        hint="Nur für diesen Drucker abweichend, z. B. bei großen Tonern oder langen Lieferzeiten."
        value={form.low_supply_percent}
        onChange={set("low_supply_percent")}
      />

      {printer && (
        <div className="flex items-center justify-between rounded-md border px-3 py-2.5">
          <div>
            <Label htmlFor="p-enabled">Überwachung aktiv</Label>
            <p className="text-xs text-muted-foreground">Pausierte Drucker werden nicht abgefragt.</p>
          </div>
          <Switch id="p-enabled" checked={form.enabled} onCheckedChange={(v) => setForm({ ...form, enabled: v })} />
        </div>
      )}

      <div className="rounded-md border">
        <button
          type="button"
          className="flex w-full items-center justify-between px-3 py-2.5 text-left text-sm font-medium"
          onClick={() => setShowAccess(!showAccess)}
          aria-expanded={showAccess}
        >
          <span className="inline-flex items-center gap-2">
            <KeyRound className="size-4 text-muted-foreground" /> Zugang und Weboberfläche nur für diesen Drucker
          </span>
          <ChevronDown className={cn("size-4 transition-transform", showAccess && "rotate-180")} />
        </button>
        {showAccess && (
          <div className="grid gap-4 border-t px-3 py-3">
            <p className="text-xs text-muted-foreground">
              Normalerweise gelten die Zugangsdaten aus Verwaltung → Zugangsdaten (nach Standort, Hersteller, Modell).
              Hier eingetragene Werte überschreiben sie für diesen einen Drucker.
            </p>
            <FormField
              id="p-port"
              label="SNMP-Port"
              type="number"
              min={1}
              max={65535}
              placeholder={`leer = Standard${printer ? ` (${printer.snmp_port_effective})` : ""}`}
              hint="Nur nötig, wenn der Drucker nicht auf dem Standard-Port antwortet (z. B. hinter NAT/Weiterleitung)."
              value={form.snmp_port}
              onChange={(e) => setForm({ ...form, snmp_port: e.target.value })}
            />
            <div className="grid gap-2">
              <Label htmlFor="p-web-mode">Weboberfläche öffnen über</Label>
              <Select value={webMode} onValueChange={setWebMode}>
                <SelectTrigger id="p-web-mode" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="auto">Automatisch (Vorgabe aus System → Einstellungen)</SelectItem>
                  <SelectItem value="https">HTTPS</SelectItem>
                  <SelectItem value="http">HTTP</SelectItem>
                  <SelectItem value="custom">Eigene Adresse (z. B. anderer Port)</SelectItem>
                </SelectContent>
              </Select>
              {webMode === "custom" && (
                <FormField
                  id="p-web-address"
                  label="Adresse"
                  placeholder="https://{host}:8443/"
                  hint="{host} wird durch die Adresse des Druckers ersetzt. Ohne http:// bzw. https:// gilt HTTPS."
                  value={webAddress}
                  onChange={(e) => setWebAddress(e.target.value)}
                />
              )}
            </div>
            <div className="grid gap-3 border-t pt-3">
              <div className="flex items-center justify-between">
                <div>
                  <Label htmlFor="p-own-snmp">Eigener SNMP-Zugang</Label>
                  {printer && !useSnmp && (
                    <p className="text-xs text-muted-foreground">
                      sonst: {printer.snmp_access.summary} ({printer.snmp_access.label})
                    </p>
                  )}
                </div>
                <Switch id="p-own-snmp" checked={useSnmp} onCheckedChange={setUseSnmp} />
              </div>
              {useSnmp && <SnmpFields value={snmp} onChange={setSnmp} hasSecret={snmpOwn} idPrefix="p-snmp" />}
            </div>
            <div className="grid gap-3 border-t pt-3">
              <div className="flex items-center justify-between">
                <div>
                  <Label htmlFor="p-own-web">Eigene Anmeldung für die Drucker-Weboberfläche</Label>
                  {printer && !useWeb && (
                    <p className="text-xs text-muted-foreground">
                      sonst: {printer.web_access.summary} ({printer.web_access.label})
                    </p>
                  )}
                </div>
                <Switch id="p-own-web" checked={useWeb} onCheckedChange={setUseWeb} />
              </div>
              {useWeb && <WebFields value={web} onChange={setWeb} hasSecret={webOwn} idPrefix="p-web" />}
            </div>
          </div>
        )}
      </div>

      <CollectorSelect
        id="p-collector"
        customerId={selectedSite?.customer_id ?? null}
        value={collectorId}
        onChange={setCollectorId}
      />
      <PolicySelect
        id="p-policy"
        value={policyId}
        onChange={setPolicyId}
        customerId={selectedSite?.customer_id ?? null}
        inheritLabel="vom Standort, Kunden bzw. global übernehmen"
      />
      <FormError error={save.error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          Abbrechen
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" />}
          {save.isPending && !printer ? "Wird abgefragt …" : printer ? "Speichern" : "Hinzufügen"}
        </Button>
      </DialogFooter>
    </form>
  )
}
