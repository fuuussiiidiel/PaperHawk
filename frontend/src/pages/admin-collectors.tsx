import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Ban, Check, ChevronDown, Copy, Globe, KeyRound, Loader2, MoreHorizontal, Pencil, Plus, RefreshCw, Router, Trash2 } from "lucide-react"
import { type FormEvent, type ReactNode, useEffect, useState } from "react"
import { toast } from "sonner"

import { CustomerSelect, useDefaultCustomer, useShowCustomer } from "@/components/customer-select"
import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useCollectors } from "@/hooks/use-collectors"
import { useSites } from "@/hooks/use-sites"
import { api } from "@/lib/api"
import { useSelectedCustomer } from "@/lib/customer"
import { formatDateTime, formatRelative } from "@/lib/format"
import type { Collector, CollectorPairing, CollectorSettings } from "@/lib/types"
import { cn } from "@/lib/utils"

export function CollectorStatus({ c }: { c: Pick<Collector, "status" | "online" | "pairing_open" | "last_seen_at"> }) {
  const [dot, text] =
    c.status === "revoked"
      ? ["bg-muted-foreground/50", "gesperrt"]
      : c.status === "pending"
        ? ["bg-warning", c.pairing_open ? "wartet auf Kopplung" : "Kopplungscode abgelaufen"]
        : c.online
          ? ["bg-success", "online"]
          : ["bg-destructive", `offline${c.last_seen_at ? ` seit ${formatRelative(c.last_seen_at).replace(/^vor /, "")}` : ""}`]
  return (
    <span className="inline-flex items-center gap-1.5 text-sm">
      <span className={cn("size-2 rounded-full", dot)} /> {text}
    </span>
  )
}

export function CollectorsPage() {
  const client = useQueryClient()
  const collectors = useCollectors()
  const settings = useQuery({
    queryKey: ["collector-settings"],
    queryFn: () => api.get<CollectorSettings>("/collectors/settings"),
  })
  const selected = useSelectedCustomer()
  const showCustomer = useShowCustomer(selected)
  const [editing, setEditing] = useState<{ collector?: Collector } | null>(null)
  const [pairing, setPairing] = useState<CollectorPairing | null>(null)
  const invalidate = () => client.invalidateQueries({ queryKey: ["collectors"] })

  const newCode = useMutation({
    mutationFn: (c: Collector) => api.post<CollectorPairing>(`/collectors/${c.id}/pairing`),
    onSuccess: (p) => {
      setPairing(p)
      invalidate()
    },
  })
  const updateNow = useMutation({
    mutationFn: (c: Collector) => api.post<Collector>(`/collectors/${c.id}/update`),
    onSuccess: (c) => {
      toast.info(`Aktualisierung von „${c.name}“ angestoßen – dauert einige Minuten (Neubau auf dem Gerät).`)
      invalidate()
    },
    onError: (e) => toast.error(e.message),
  })
  const revoke = useMutation({
    mutationFn: (c: Collector) => api.post<Collector>(`/collectors/${c.id}/revoke`),
    onSuccess: () => {
      toast.success("Sammler gesperrt – sein Schlüssel ist ungültig.")
      invalidate()
    },
  })
  const remove = useMutation({
    mutationFn: (c: Collector) => api.delete<void>(`/collectors/${c.id}`),
    onSuccess: () => {
      toast.success("Sammler gelöscht.")
      invalidate()
    },
    onError: (e) => toast.error(e.message),
  })

  return (
    <>
      <PageHeader
        title="Sammler"
        description="Kleine Geräte (z. B. Raspberry Pi) im Kundennetz. Sie melden sich nur ausgehend per HTTPS beim Server, fragen die Drucker vor Ort ab und durchsuchen dort Netze."
        actions={
          <Button onClick={() => setEditing({})}>
            <Plus /> Sammler anlegen
          </Button>
        }
      />
      {settings.data && selected === null ? (
        <>
          <GlobalSettings settings={settings.data} collectors={collectors.data ?? []} />
          <UpdateCard settings={settings.data} />
        </>
      ) : (
        <p className="mb-4 text-xs text-muted-foreground">
          Server-Adresse und mTLS gelten für alle Kunden – einstellbar unter „Alle Kunden“ (Kundenauswahl oben links).
        </p>
      )}
      <Card className="py-0">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="pl-4">Sammler</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">Drucker</TableHead>
              <TableHead className="hidden text-right md:table-cell">Netzbereiche</TableHead>
              <TableHead className="hidden lg:table-cell">Gerät</TableHead>
              <TableHead className="w-12" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {collectors.isPending && (
              <TableRow>
                <TableCell colSpan={6} className="pl-4">
                  <Skeleton className="h-8 w-full" />
                </TableCell>
              </TableRow>
            )}
            {collectors.isSuccess && collectors.data.length === 0 && (
              <TableRow>
                <TableCell colSpan={6} className="py-10 text-center whitespace-normal text-muted-foreground">
                  {selected !== null ? (
                    <>Bei diesem Kunden gibt es keinen Sammler.</>
                  ) : (
                    <>
                      Noch keine Sammler. Nötig nur für Kundennetze, die der Server nicht direkt erreicht – z. B. mehrere
                      Kunden mit dem gleichen Fritzbox-Netz 192.168.178.0/24.
                    </>
                  )}
                </TableCell>
              </TableRow>
            )}
            {collectors.data?.map((c) => (
              <TableRow key={c.id} className={cn(c.status === "revoked" && "opacity-60")}>
                <TableCell className="pl-4 whitespace-normal">
                  <div className="flex items-center gap-2 font-medium">
                    <Router className="size-4 shrink-0 text-muted-foreground" /> {c.name}
                  </div>
                  <div className="text-xs text-muted-foreground">
                    {[showCustomer ? c.customer_name : "", c.site_label].filter(Boolean).join(" · ") || " "}
                  </div>
                </TableCell>
                <TableCell className="whitespace-normal">
                  <CollectorStatus c={c} />
                  {c.last_error && c.status === "active" && (
                    <div className="max-w-64 truncate text-xs text-destructive" title={c.last_error}>
                      {c.last_error}
                    </div>
                  )}
                </TableCell>
                <TableCell className="text-right tabular-nums">{c.printers}</TableCell>
                <TableCell className="hidden text-right tabular-nums md:table-cell">{c.ranges}</TableCell>
                <TableCell className="hidden text-xs text-muted-foreground lg:table-cell">
                  {c.hostname ? (
                    <>
                      <div>
                        {c.hostname} · {c.last_ip}
                      </div>
                      <div>
                        Version {c.version ?? "?"} · gekoppelt {formatDateTime(c.enrolled_at)}
                      </div>
                      <UpdateState c={c} />
                      <div className={cn(!c.cert_expires_at && "text-amber-700 dark:text-warning")}>
                        {c.cert_expires_at
                          ? `Client-Zertifikat bis ${formatDateTime(c.cert_expires_at).split(",")[0]}`
                          : "noch kein Client-Zertifikat (Sammler aktualisieren)"}
                      </div>
                      {c.server_url && (
                        <div
                          className={cn(
                            "font-mono",
                            settings.data?.effective &&
                              c.server_url !== settings.data.effective &&
                              "text-amber-700 dark:text-warning",
                          )}
                          title="Adresse, über die sich der Sammler meldet"
                        >
                          → {c.server_url}
                        </div>
                      )}
                    </>
                  ) : (
                    "–"
                  )}
                </TableCell>
                <TableCell className="pr-4 text-right">
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="ghost" size="icon" aria-label="Aktionen">
                        <MoreHorizontal />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem onClick={() => setEditing({ collector: c })}>
                        <Pencil /> Bearbeiten
                      </DropdownMenuItem>
                      <DropdownMenuItem
                        onClick={() =>
                          (c.status !== "active" ||
                            window.confirm("Neuer Kopplungscode? Der bisherige Schlüssel des Sammlers wird sofort ungültig.")) &&
                          newCode.mutate(c)
                        }
                      >
                        <KeyRound /> Neuer Kopplungscode
                      </DropdownMenuItem>
                      <DropdownMenuItem
                        disabled={!c.updater || c.status !== "active" || c.update_pending}
                        onClick={() => updateNow.mutate(c)}
                      >
                        <RefreshCw /> Jetzt aktualisieren
                      </DropdownMenuItem>
                      {c.status !== "revoked" && (
                        <DropdownMenuItem
                          onClick={() => window.confirm(`Sammler „${c.name}“ sperren?`) && revoke.mutate(c)}
                        >
                          <Ban /> Sperren
                        </DropdownMenuItem>
                      )}
                      <DropdownMenuSeparator />
                      <DropdownMenuItem
                        variant="destructive"
                        onClick={() => window.confirm(`Sammler „${c.name}“ löschen?`) && remove.mutate(c)}
                      >
                        <Trash2 /> Löschen
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>
      <p className="mt-3 text-xs text-muted-foreground">
        Einrichtung des Geräts: siehe Handbuch, Abschnitt „Sammler“ (deploy/collector/README.md im Repository).
      </p>

      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent className="sm:max-w-lg">
          {editing && (
            <CollectorForm
              collector={editing.collector}
              onDone={(p) => {
                setEditing(null)
                if (p) setPairing(p)
              }}
            />
          )}
        </DialogContent>
      </Dialog>
      <Dialog open={!!pairing} onOpenChange={(o) => !o && setPairing(null)}>
        <DialogContent className="max-h-[92svh] overflow-y-auto sm:max-w-2xl">{pairing && <PairingInfo pairing={pairing} onDone={() => setPairing(null)} />}</DialogContent>
      </Dialog>
    </>
  )
}

function CollectorForm({ collector, onDone }: { collector?: Collector; onDone: (p?: CollectorPairing) => void }) {
  const client = useQueryClient()
  const sites = useSites()
  const defaultCustomer = useDefaultCustomer(useSelectedCustomer())
  const [customerId, setCustomerId] = useState<number | null>(collector?.customer_id ?? defaultCustomer)
  const [siteId, setSiteId] = useState<number | null>(collector?.site_id ?? null)
  const [name, setName] = useState(collector?.name ?? "")
  const [notes, setNotes] = useState(collector?.notes ?? "")
  const save = useMutation({
    mutationFn: async () => {
      const body = { customer_id: customerId, site_id: siteId, name, notes }
      if (collector) {
        await api.patch<Collector>(`/collectors/${collector.id}`, body)
        return undefined
      }
      return api.post<CollectorPairing>("/collectors", body)
    },
    onSuccess: (p) => {
      client.invalidateQueries({ queryKey: ["collectors"] })
      toast.success(collector ? "Sammler gespeichert." : "Sammler angelegt.")
      onDone(p)
    },
  })
  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate()
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{collector ? "Sammler bearbeiten" : "Sammler anlegen"}</DialogTitle>
        <DialogDescription>
          Ein Sammler gehört fest zu einem Kunden – er kann nur Daten für diesen Kunden liefern.
        </DialogDescription>
      </DialogHeader>
      <CustomerSelect
        id="c-customer"
        value={customerId}
        onChange={(v) => {
          setCustomerId(v)
          setSiteId(null)
        }}
        disabled={!!collector}
      />
      <div className="grid gap-2">
        <Label>Standort</Label>
        <Select value={siteId ? String(siteId) : "none"} onValueChange={(v) => setSiteId(v === "none" ? null : Number(v))}>
          <SelectTrigger className="w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="none">ohne Standort</SelectItem>
            {(sites.data ?? [])
              .filter((s) => s.customer_id === customerId)
              .map((s) => (
                <SelectItem key={s.id} value={String(s.id)}>
                  {s.label}
                </SelectItem>
              ))}
          </SelectContent>
        </Select>
      </div>
      <FormField id="c-name" label="Name *" required placeholder="z. B. Pi Kita Sonnenschein" value={name} onChange={(e) => setName(e.target.value)} />
      <FormField id="c-notes" label="Notiz (optional)" placeholder="z. B. Seriennummer des Pi, Netzwerkdose" value={notes} onChange={(e) => setNotes(e.target.value)} />
      <FormError error={save.error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={() => onDone()}>
          Abbrechen
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" />}
          {collector ? "Speichern" : "Anlegen"}
        </Button>
      </DialogFooter>
    </form>
  )
}

function CopyBlock({ text }: { text: string }) {
  const [done, setDone] = useState(false)
  return (
    <div className="flex min-w-0 items-start gap-2 rounded-md border bg-muted px-3 py-2.5">
      <code className="min-w-0 flex-1 font-mono text-xs leading-relaxed break-all whitespace-pre-wrap">{text}</code>
      <Button
        type="button"
        size="icon"
        variant="ghost"
        className="-my-1 size-7 shrink-0"
        aria-label="Kopieren"
        onClick={() =>
          navigator.clipboard.writeText(text).then(() => {
            setDone(true)
            setTimeout(() => setDone(false), 1500)
          })
        }
      >
        {done ? <Check /> : <Copy />}
      </Button>
    </div>
  )
}

function Step({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <li className="grid min-w-0 grid-cols-[1.5rem_1fr] gap-x-2 gap-y-1.5">
      <span className="flex size-6 items-center justify-center rounded-full bg-primary/15 text-xs font-semibold text-primary">
        {n}
      </span>
      <span className="self-center text-sm font-medium">{title}</span>
      <div className="col-start-2 grid min-w-0 gap-1.5">{children}</div>
    </li>
  )
}

function PairingInfo({ pairing, onDone }: { pairing: CollectorPairing; onDone: () => void }) {
  const server = pairing.https_url ?? window.location.origin
  const pinned = server.startsWith("https://") ? ` --ca-fingerprint ${pairing.ca_fingerprint}` : ""
  const command = `docker compose run --rm sammler collector enroll --server ${server} --code ${pairing.code}${pinned}`
  return (
    <div className="grid min-w-0 gap-5">
      <DialogHeader>
        <DialogTitle>Sammler „{pairing.collector.name}“ koppeln</DialogTitle>
        <DialogDescription>
          Code gilt einmalig bis {formatDateTime(pairing.expires_at)} und wird nur jetzt angezeigt.
        </DialogDescription>
      </DialogHeader>
      <div className="grid justify-items-center gap-1 rounded-lg border bg-muted/40 py-4">
        <div className="text-xs text-muted-foreground">Kopplungscode</div>
        <div className="font-mono text-2xl font-semibold tracking-widest sm:text-3xl">{pairing.code}</div>
      </div>
      {!pairing.https_url && (
        <p className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-warning">
          Noch keine Server-Adresse für Sammler: unter „Globale Konfiguration“ eintragen oder HTTPS einschalten (System →
          Zertifikate).
        </p>
      )}
      <ol className="grid min-w-0 gap-4">
        <Step n={1} title="Auf dem Sammler koppeln">
          <p className="text-xs text-muted-foreground">
            Im Ordner <span className="font-mono">/opt/paperhawk-sammler</span> ausführen:
          </p>
          <CopyBlock text={command} />
          <p className="text-xs text-muted-foreground">
            {pinned
              ? "Der Sammler prüft die PaperHawk-CA anhand des Fingerabdrucks, erzeugt seinen eigenen Schlüssel und erhält sein Client-Zertifikat."
              : "Ohne HTTPS gibt es keine Prüfung des Servers – nur für Tests im eigenen Netz."}
          </p>
        </Step>
        <Step n={2} title="Starten">
          <CopyBlock text="docker compose up -d" />
        </Step>
        <Step n={3} title="Update-Dienst einrichten (für Aktualisierung per Knopf)">
          <CopyBlock text="sudo /opt/paperhawk-sammler/app/deploy/collector/updater/install.sh" />
        </Step>
        <Step n={4} title="Fertig">
          <p className="text-xs text-muted-foreground">
            Nach wenigen Sekunden steht der Sammler hier auf „online“. Dann Drucker oder Netzbereiche auf „Abfrage über:
            Sammler“ stellen.
          </p>
        </Step>
      </ol>
      <DialogFooter>
        <Button onClick={onDone}>Fertig</Button>
      </DialogFooter>
    </div>
  )
}

function GlobalSettings({ settings, collectors }: { settings: CollectorSettings; collectors: Collector[] }) {
  const client = useQueryClient()
  const [url, setUrl] = useState(settings.server_url ?? "")
  useEffect(() => setUrl(settings.server_url ?? ""), [settings.server_url])
  const save = useMutation({
    mutationFn: () => api.put<CollectorSettings>("/collectors/settings", { server_url: url.trim() || null }),
    onSuccess: (data) => {
      client.setQueryData(["collector-settings"], data)
      toast.success(
        data.server_url
          ? "Gespeichert – die Sammler prüfen die Adresse und wechseln selbst, sobald sie funktioniert."
          : "Gespeichert – es gilt die Adresse aus den HTTPS-Einstellungen.",
      )
    },
  })
  const active = collectors.filter((c) => c.status === "active" && c.server_url)
  const moved = active.filter((c) => c.server_url === settings.effective).length
  return (
    <Card className="mb-6">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Globe className="size-4" /> Globale Konfiguration
          <Badge variant="secondary" className="font-normal">
            gilt für alle Kunden
          </Badge>
        </CardTitle>
        <CardDescription>Nur für Oberadmins sichtbar.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-6 lg:grid-cols-2">
        <form
          className="grid content-start gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <Label htmlFor="c-server">Server-Adresse für Sammler</Label>
          <div className="flex gap-2">
            <Input
              id="c-server"
              className="min-w-0 font-mono"
              placeholder={settings.suggestion ?? "https://paperhawk.firma.de:8443"}
              value={url}
              onChange={(e) => setUrl(e.target.value)}
            />
            <Button type="submit" disabled={save.isPending || url.trim() === (settings.server_url ?? "")}>
              {save.isPending && <Loader2 className="animate-spin" />} Speichern
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            Unter dieser Adresse erreichen die Sammler PaperHawk per HTTPS (z. B. öffentlicher DNS-Name).{" "}
            {settings.server_url
              ? "Fest eingestellt."
              : settings.suggestion
                ? `Leer = aus den HTTPS-Einstellungen (${settings.suggestion}).`
                : "Noch keine Adresse – hier eintragen oder HTTPS einschalten."}{" "}
            Bei einer Änderung wechseln gekoppelte Sammler selbst, sobald die neue Adresse funktioniert.
          </p>
          {active.length > 0 && settings.effective && (
            <p className="text-xs">
              <span className={cn("font-medium", moved < active.length && "text-amber-700 dark:text-warning")}>
                {moved} von {active.length}
              </span>{" "}
              <span className="text-muted-foreground">Sammlern nutzen diese Adresse.</span>
            </p>
          )}
          <FormError error={save.error} />
        </form>
        <MtlsSwitch settings={settings} />
      </CardContent>
    </Card>
  )
}

function MtlsSwitch({ settings }: { settings: CollectorSettings }) {
  const client = useQueryClient()
  const toggle = useMutation({
    mutationFn: (on: boolean) =>
      api.put<CollectorSettings>("/collectors/settings", { server_url: settings.server_url, require_mtls: on }),
    onSuccess: (data) => {
      client.setQueryData(["collector-settings"], data)
      toast.success(data.require_mtls ? "Sammler nur noch mit Client-Zertifikat." : "Client-Zertifikat nicht mehr verlangt.")
    },
    onError: (e) => toast.error(e.message),
  })
  const missing = settings.active - settings.with_cert
  return (
    <div className="grid content-start gap-2">
      <div className="flex items-center justify-between gap-3">
        <Label htmlFor="c-mtls">Nur mit Client-Zertifikat (mTLS)</Label>
        <Switch
          id="c-mtls"
          checked={settings.require_mtls}
          disabled={toggle.isPending}
          onCheckedChange={(on) =>
            (!on ||
              missing === 0 ||
              window.confirm(`${missing} Sammler haben noch kein Zertifikat und werden abgewiesen. Trotzdem einschalten?`)) &&
            toggle.mutate(on)
          }
        />
      </div>
      <p className="text-xs text-muted-foreground">
        Verbindungen ohne gültiges Client-Zertifikat abweisen – auch über einen Reverse-Proxy. Direkt über das
        PaperHawk-HTTPS prüft der Server das Zertifikat ohnehin immer.
      </p>
      <p className="text-xs">
        <span className={cn("font-medium", missing > 0 ? "text-amber-700 dark:text-warning" : "text-success")}>
          {settings.with_cert} von {settings.active}
        </span>{" "}
        <span className="text-muted-foreground">aktiven Sammlern haben ein Zertifikat.</span>
        {missing > 0 && (
          <span className="text-amber-700 dark:text-warning"> Fehlende: Sammler aktualisieren, bevor du einschaltest.</span>
        )}
      </p>
    </div>
  )
}

function UpdateState({ c }: { c: Collector }) {
  if (c.status !== "active") return null
  const failed = c.update_result && !c.update_result.ok
  return (
    <div
      className={cn(
        c.update_pending
          ? "text-sky-700 dark:text-sky-300"
          : failed
            ? "text-destructive"
            : c.outdated
              ? "text-amber-700 dark:text-warning"
              : c.outdated === false && "text-success",
      )}
      title={c.update_result ? `${c.update_result.message} (${formatDateTime(c.update_result.time)})` : undefined}
    >
      {c.update_pending
        ? "Aktualisierung läuft …"
        : failed
          ? `Aktualisierung fehlgeschlagen: ${c.update_result!.message}`
          : c.outdated
            ? `veraltet${c.updater ? "" : " – Update-Dienst fehlt"}`
            : c.outdated === false
              ? "aktuell"
              : "Stand unbekannt"}
    </div>
  )
}

function UpdateCard({ settings }: { settings: CollectorSettings }) {
  const client = useQueryClient()
  const [open, setOpen] = useState(settings.with_updater < settings.active)
  const refresh = (data?: CollectorSettings) => {
    if (data) client.setQueryData(["collector-settings"], data)
    client.invalidateQueries({ queryKey: ["collectors"] })
    client.invalidateQueries({ queryKey: ["collector-settings"] })
  }
  const all = useMutation({
    mutationFn: () => api.post<{ requested: number; without_updater: number }>("/collectors/update-outdated"),
    onSuccess: (r) => {
      toast.info(
        `${r.requested} Sammler werden aktualisiert.` +
          (r.without_updater ? ` ${r.without_updater} ohne Update-Dienst – dort erst einrichten.` : ""),
      )
      refresh()
    },
    onError: (e) => toast.error(e.message),
  })
  const auto = useMutation({
    mutationFn: (on: boolean) =>
      api.put<CollectorSettings>("/collectors/settings", { server_url: settings.server_url, auto_update: on }),
    onSuccess: (data) => {
      refresh(data)
      toast.success(data.auto_update ? "Veraltete Sammler werden nachts aktualisiert." : "Automatische Aktualisierung aus.")
    },
  })
  return (
    <Card className="mb-6">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <RefreshCw className="size-4" /> Aktualisierung der Sammler
        </CardTitle>
        <CardDescription>
          Ziel ist immer der Stand dieses Servers: Version {settings.server_version}
          {settings.server_commit ? ` (${settings.server_commit.slice(0, 7)})` : " – Stand unbekannt"}.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-5">
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="grid content-start gap-2">
            <p className="text-sm">
              <span className={cn("font-medium", settings.outdated > 0 ? "text-amber-700 dark:text-warning" : "text-success")}>
                {settings.outdated} von {settings.active}
              </span>{" "}
              <span className="text-muted-foreground">aktiven Sammlern veraltet ·</span>{" "}
              <span className="font-medium">{settings.with_updater}</span>{" "}
              <span className="text-muted-foreground">mit Update-Dienst</span>
            </p>
            <Button
              className="justify-self-start"
              disabled={settings.outdated === 0 || !settings.server_commit || all.isPending}
              onClick={() => all.mutate()}
            >
              {all.isPending ? <Loader2 className="animate-spin" /> : <RefreshCw />} Alle veralteten aktualisieren
            </Button>
          </div>
          <div className="grid content-start gap-2">
            <div className="flex items-center justify-between gap-3">
              <Label htmlFor="c-auto">Nachts automatisch aktualisieren (2–4 Uhr)</Label>
              <Switch id="c-auto" checked={settings.auto_update} disabled={auto.isPending} onCheckedChange={(on) => auto.mutate(on)} />
            </div>
            <p className="text-xs text-muted-foreground">
              Veraltete Sammler mit Update-Dienst holen sich den Stand des Servers selbst – z. B. nach einem Server-Update.
            </p>
          </div>
        </div>
        <div className="rounded-md border">
          <button
            type="button"
            className="flex w-full items-center justify-between px-3 py-2.5 text-sm font-medium"
            onClick={() => setOpen(!open)}
          >
            Update-Dienst auf einem Sammler einrichten (einmalig)
            <ChevronDown className={cn("size-4 transition-transform", open && "rotate-180")} />
          </button>
          {open && (
            <ol className="grid min-w-0 gap-4 border-t px-3 py-3">
              <Step n={1} title="Sammler auf den aktuellen Stand bringen (bringt den Update-Dienst mit)">
                <CopyBlock text="cd /opt/paperhawk-sammler/app && git pull && cd .. && docker compose build --pull && docker compose up -d" />
              </Step>
              <Step n={2} title="Update-Dienst einrichten">
                <CopyBlock text="sudo /opt/paperhawk-sammler/app/deploy/collector/updater/install.sh" />
                <p className="text-xs text-muted-foreground">
                  Danach steht beim Sammler „mit Update-Dienst“; Aktualisierungen gehen ab dann per Knopf. Der Dienst
                  übernimmt nur Stände aus dem offiziellen Repository und nie einen älteren als den installierten.
                </p>
              </Step>
            </ol>
          )}
        </div>
      </CardContent>
    </Card>
  )
}
