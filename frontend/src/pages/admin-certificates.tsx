import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowRightLeft, Ban, CircleCheck, CircleHelp, CircleX, Download, FileKey2, Loader2, Lock, Plus, RefreshCw, RotateCw, ShieldCheck, X } from "lucide-react"
import { type FormEvent, useEffect, useState } from "react"
import { toast } from "sonner"

import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { formatDate } from "@/lib/format"
import type { CaRotation, CertificateInfo, PkiState } from "@/lib/types"
import { cn } from "@/lib/utils"

const STATUS_LABEL: Record<CertificateInfo["status"], string> = {
  active: "aktiv",
  superseded: "ersetzt",
  revoked: "gesperrt",
  pending: "vorbereitet",
  previous: "noch vertraut",
  retired: "ausgemustert",
  discarded: "verworfen",
}

function usePki() {
  return useQuery({ queryKey: ["pki"], queryFn: () => api.get<PkiState>("/pki") })
}

function download(name: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: "application/x-pem-file" }))
  const a = Object.assign(document.createElement("a"), { href: url, download: name })
  a.click()
  URL.revokeObjectURL(url)
}

function Validity({ c }: { c: CertificateInfo }) {
  const warn = c.days_left < 30
  return (
    <span className={cn(warn && "text-amber-700 dark:text-warning", c.days_left < 0 && "text-destructive")}>
      bis {formatDate(c.not_after)} <span className="text-muted-foreground">({c.days_left < 0 ? "abgelaufen" : `${c.days_left} Tage`})</span>
    </span>
  )
}

function Fingerprint({ value }: { value: string }) {
  return (
    <button
      type="button"
      title="Kopieren"
      className="w-full rounded-md border bg-muted px-2 py-1.5 text-left font-mono text-[11px] leading-relaxed break-all hover:bg-accent"
      onClick={() => navigator.clipboard.writeText(value).then(() => toast.success("Fingerabdruck kopiert."))}
    >
      {value}
    </button>
  )
}

export function CertificatesPage() {
  const client = useQueryClient()
  const pki = usePki()
  const [issuing, setIssuing] = useState(false)
  const revoke = useMutation({
    mutationFn: (c: CertificateInfo) => api.post<PkiState>(`/pki/certificates/${c.id}/revoke`),
    onSuccess: (data) => {
      client.setQueryData(["pki"], data)
      toast.success("Zertifikat gesperrt.")
    },
    onError: (e) => toast.error(e.message),
  })

  if (pki.isPending) return <Skeleton className="h-96" />
  if (!pki.data) return null
  const { ca, tls, certificates, rotation } = pki.data

  return (
    <>
      <PageHeader
        title="Zertifikate"
        description="Eigene Zertifizierungsstelle (CA) dieser PaperHawk-Installation – für HTTPS, die Sammler und bei Bedarf weitere interne Dienste."
        actions={
          <Button onClick={() => setIssuing(true)}>
            <Plus /> Zertifikat ausstellen
          </Button>
        }
      />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <ShieldCheck className="size-4" /> Zertifizierungsstelle
            </CardTitle>
            <CardDescription>
              Rechner und Browser, die PaperHawk per HTTPS aufrufen, müssen diesem Zertifikat vertrauen – z. B. per
              Gruppenrichtlinie unter „Vertrauenswürdige Stammzertifizierungsstellen“.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3 text-sm">
            <div className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
              <span className="text-muted-foreground">Name</span>
              <span className="font-medium">{ca.common_name}</span>
              <span className="text-muted-foreground">Gültig</span>
              <Validity c={ca} />
            </div>
            <div className="grid gap-1">
              <span className="text-muted-foreground">Fingerabdruck (SHA-256)</span>
              <Fingerprint value={ca.fingerprint} />
            </div>
            <div className="flex flex-wrap gap-2">
              <Button asChild variant="outline">
                <a href="/api/pki/ca.pem" download>
                  <Download /> CA-Zertifikat herunterladen
                </a>
              </Button>
              <Button asChild variant="ghost" title="Gesperrte Zertifikate – öffentlich unter /api/pki/crl.pem">
                <a href="/api/pki/crl.pem" download>
                  <Download /> Sperrliste (CRL)
                </a>
              </Button>
            </div>
          </CardContent>
        </Card>

        <TlsCard tls={tls} />
      </div>

      <RotationCard ca={ca} rotation={rotation} />

      <Card className="mt-6 gap-0 pb-0">
        <CardHeader className="pb-4">
          <CardTitle className="text-base">Ausgestellte Zertifikate</CardTitle>
          <CardDescription>Private Schlüssel weiterer Zertifikate werden nur beim Ausstellen einmal angezeigt.</CardDescription>
        </CardHeader>
        <CardContent className="px-0">
          {certificates.length === 0 ? (
            <p className="px-6 pb-6 text-sm text-muted-foreground">Noch keine.</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-4">Zertifikat</TableHead>
                  <TableHead>Gilt für</TableHead>
                  <TableHead>Gültigkeit</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="pr-4 text-right" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {certificates.map((c) => (
                  <TableRow key={c.id} className={cn(c.status !== "active" && "opacity-60")}>
                    <TableCell className="pl-4 whitespace-normal">
                      <div className="font-medium">{c.common_name}</div>
                      <div className="text-xs text-muted-foreground">
                        {c.kind === "server"
                          ? "HTTPS von PaperHawk"
                          : c.kind === "ca"
                            ? "frühere CA"
                            : c.kind === "collector"
                              ? `Client-Zertifikat · ${c.notes}`
                              : c.notes || "weiteres Zertifikat"} ·{" "}
                        {c.created_by}
                      </div>
                    </TableCell>
                    <TableCell className="max-w-72 text-xs whitespace-normal">{c.sans.join(", ")}</TableCell>
                    <TableCell className="text-sm">
                      <Validity c={c} />
                    </TableCell>
                    <TableCell>
                      <Badge variant={c.status === "active" ? "default" : "secondary"}>
                        {STATUS_LABEL[c.status]}
                      </Badge>
                    </TableCell>
                    <TableCell className="pr-4 text-right whitespace-nowrap">
                      <Button asChild variant="ghost" size="icon" aria-label="Zertifikat mit Kette herunterladen">
                        <a href={`/api/pki/certificates/${c.id}/cert.pem`} download>
                          <Download />
                        </a>
                      </Button>
                      {/* sperrbar: weitere und Sammler-Zertifikate sowie ersetzte HTTPS-Zertifikate (die
                          sonst bis zum Ablauf gültig blieben); das aktive HTTPS-Zertifikat über „Neu ausstellen“ */}
                      {((c.status === "active" && (c.kind === "custom" || c.kind === "collector")) ||
                        (c.status === "superseded" && c.kind === "server")) && (
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label="Sperren"
                          onClick={() =>
                            window.confirm(
                              c.kind === "collector"
                                ? `Client-Zertifikat sperren? Der Sammler (${c.notes}) wird sofort abgewiesen und muss neu gekoppelt werden.`
                                : `Zertifikat „${c.common_name}“ sperren?`,
                            ) && revoke.mutate(c)
                          }
                        >
                          <Ban />
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
      <Dialog open={issuing} onOpenChange={setIssuing}>
        <DialogContent className="max-h-[92svh] overflow-y-auto sm:max-w-xl">{issuing && <IssueForm onDone={() => setIssuing(false)} />}</DialogContent>
      </Dialog>
    </>
  )
}

function NameList({ value, onChange, placeholder }: { value: string[]; onChange: (v: string[]) => void; placeholder: string }) {
  const [draft, setDraft] = useState("")
  const add = () => {
    const parts = draft.split(/[\s,;]+/).map((s) => s.trim()).filter(Boolean)
    if (parts.length) onChange([...new Set([...value, ...parts])])
    setDraft("")
  }
  return (
    <div className="grid gap-2">
      <div className="flex flex-wrap gap-1.5">
        {value.map((h) => (
          <span key={h} className="inline-flex items-center gap-1 rounded-full border bg-muted px-2.5 py-0.5 font-mono text-xs">
            {h}
            <button type="button" aria-label={`${h} entfernen`} onClick={() => onChange(value.filter((x) => x !== h))}>
              <X className="size-3" />
            </button>
          </span>
        ))}
      </div>
      <div className="flex gap-2">
        <Input
          value={draft}
          placeholder={placeholder}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault()
              add()
            }
          }}
        />
        <Button type="button" variant="outline" onClick={add}>
          Hinzufügen
        </Button>
      </div>
    </div>
  )
}

function TlsCard({ tls }: { tls: PkiState["tls"] }) {
  const client = useQueryClient()
  const [enabled, setEnabled] = useState(tls.enabled)
  const [hostnames, setHostnames] = useState<string[]>(tls.hostnames)
  const [redirectHttp, setRedirectHttp] = useState(tls.redirect_http)
  const [hsts, setHsts] = useState(tls.hsts)
  useEffect(() => {
    setEnabled(tls.enabled)
    setHostnames(tls.hostnames)
    setRedirectHttp(tls.redirect_http)
    setHsts(tls.hsts)
  }, [tls.enabled, tls.hostnames, tls.redirect_http, tls.hsts])
  const suggestion = window.location.hostname
  const save = useMutation({
    mutationFn: () => api.put<PkiState>("/pki/tls", { enabled, hostnames, redirect_http: redirectHttp, hsts }),
    onSuccess: (data) => {
      client.setQueryData(["pki"], data)
      toast.success(data.tls.running ? `HTTPS aktiv – Weboberfläche auf Port ${data.tls.browser_port}.` : "Gespeichert.")
    },
  })
  const renew = useMutation({
    mutationFn: () => api.post<PkiState>("/pki/tls/renew"),
    onSuccess: (data) => {
      client.setQueryData(["pki"], data)
      toast.success("Neues Zertifikat ausgestellt und sofort aktiv.")
    },
    onError: (e) => toast.error(e.message),
  })
  const url = hostnames[0] ? `https://${hostnames[0]}:${tls.browser_port}` : null
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Lock className="size-4" /> HTTPS für PaperHawk
        </CardTitle>
        <CardDescription>
          PaperHawk bietet die Weboberfläche zusätzlich verschlüsselt auf Port {tls.browser_port} an – mit einem
          Zertifikat der eigenen CA, das automatisch erneuert wird. Sammler verbinden sich über Port {tls.port} (dort
          fragt der Browser nach einem Client-Zertifikat – für die Oberfläche also Port {tls.browser_port} nutzen).
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        <div className="flex items-center justify-between rounded-md border px-3 py-2.5">
          <div>
            <Label htmlFor="tls-enabled">HTTPS aktiv</Label>
            <p className="text-xs text-muted-foreground">
              {tls.running ? (
                <span className="text-success">läuft{url ? ` – ${url}` : ""}</span>
              ) : !tls.available ? (
                "Nur im Serverbetrieb (paperhawk serve) verfügbar."
              ) : tls.error ? (
                <span className="text-destructive">{tls.error}</span>
              ) : (
                "aus"
              )}
            </p>
          </div>
          <Switch id="tls-enabled" checked={enabled} onCheckedChange={setEnabled} />
        </div>
        <div className="flex items-center justify-between gap-4 rounded-md border px-3 py-2.5">
          <div>
            <Label htmlFor="tls-redirect">HTTP auf HTTPS umleiten</Label>
            <p className="text-xs text-muted-foreground">
              Aufrufe über http://…:8089 landen automatisch auf Port {tls.browser_port}. Erst einschalten, wenn alle
              Rechner der CA vertrauen. Sammler sind nicht betroffen.
            </p>
          </div>
          <Switch id="tls-redirect" checked={enabled && redirectHttp} disabled={!enabled} onCheckedChange={setRedirectHttp} />
        </div>
        <div className="flex items-center justify-between gap-4 rounded-md border px-3 py-2.5">
          <div>
            <Label htmlFor="tls-hsts">HSTS – Browser merken sich „nur HTTPS“</Label>
            <p className="text-xs text-muted-foreground">
              Für ein Jahr; Zertifikatswarnungen lassen sich dann nicht mehr wegklicken und Lesezeichen auf
              http://…:8089 funktionieren nicht mehr. Nur einschalten, wenn die Umleitung länger problemlos läuft.
            </p>
          </div>
          <Switch id="tls-hsts" checked={enabled && hsts} disabled={!enabled} onCheckedChange={setHsts} />
        </div>
        <div className="grid gap-2">
          <Label>Hostnamen und IP-Adressen</Label>
          <NameList value={hostnames} onChange={setHostnames} placeholder={`z. B. ${suggestion}, paperhawk.firma.local`} />
          <p className="text-xs text-muted-foreground">
            Alle Namen, unter denen PaperHawk erreicht wird – auch die Adresse, die die Sammler verwenden.
          </p>
        </div>
        {tls.certificate && (
          <div className="grid gap-1 rounded-md border px-3 py-2 text-xs">
            <span className="text-muted-foreground">Aktuelles Zertifikat</span>
            <Validity c={tls.certificate} />
          </div>
        )}
        <FormError error={save.error} />
        <div className="flex flex-wrap justify-between gap-2">
          <Button variant="outline" disabled={!tls.certificate || renew.isPending} onClick={() => renew.mutate()}>
            {renew.isPending ? <Loader2 className="animate-spin" /> : <RefreshCw />} Neu ausstellen
          </Button>
          <Button disabled={save.isPending} onClick={() => save.mutate()}>
            {save.isPending && <Loader2 className="animate-spin" />} Speichern
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

function IssueForm({ onDone }: { onDone: () => void }) {
  const client = useQueryClient()
  const [cn, setCn] = useState("")
  const [names, setNames] = useState<string[]>([])
  const [days, setDays] = useState("397")
  const [notes, setNotes] = useState("")
  const [result, setResult] = useState<{ certificate: CertificateInfo; cert_pem: string; chain_pem: string; key_pem: string } | null>(null)
  const issue = useMutation({
    mutationFn: () =>
      api.post<NonNullable<typeof result>>("/pki/certificates", { common_name: cn, names, days: Number(days), notes }),
    onSuccess: (r) => {
      setResult(r)
      client.invalidateQueries({ queryKey: ["pki"] })
    },
  })
  function submit(event: FormEvent) {
    event.preventDefault()
    issue.mutate()
  }
  if (result) {
    const base = result.certificate.common_name.replace(/[^\w.-]+/g, "_")
    return (
      <div className="grid gap-4">
        <DialogHeader>
          <DialogTitle>Zertifikat „{result.certificate.common_name}“ ausgestellt</DialogTitle>
          <DialogDescription>
            Den privaten Schlüssel jetzt herunterladen – er wird nicht gespeichert und lässt sich später nicht erneut abrufen.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-2">
          <Button variant="outline" className="justify-start" onClick={() => download(`${base}.crt`, result.chain_pem)}>
            <Download /> Zertifikat mit Kette ({base}.crt)
          </Button>
          <Button className="justify-start" onClick={() => download(`${base}.key`, result.key_pem)}>
            <FileKey2 /> Privater Schlüssel ({base}.key)
          </Button>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onDone}>
            Schließen
          </Button>
        </DialogFooter>
      </div>
    )
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Zertifikat ausstellen</DialogTitle>
        <DialogDescription>Für weitere interne Dienste, z. B. einen Reverse-Proxy vor PaperHawk. Signiert von der eigenen CA.</DialogDescription>
      </DialogHeader>
      <FormField id="i-cn" label="Name *" required placeholder="z. B. reverse-proxy" value={cn} onChange={(e) => setCn(e.target.value)} />
      <div className="grid gap-2">
        <Label>Hostnamen und IP-Adressen *</Label>
        <NameList value={names} onChange={setNames} placeholder="z. B. proxy.firma.local" />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField id="i-days" label="Gültig (Tage)" type="number" min={1} max={825} value={days} onChange={(e) => setDays(e.target.value)} />
        <FormField id="i-notes" label="Notiz" value={notes} onChange={(e) => setNotes(e.target.value)} />
      </div>
      <FormError error={issue.error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          Abbrechen
        </Button>
        <Button type="submit" disabled={issue.isPending || !names.length}>
          {issue.isPending && <Loader2 className="animate-spin" />} Ausstellen
        </Button>
      </DialogFooter>
    </form>
  )
}

function ReadyIcon({ ready }: { ready: boolean | null }) {
  if (ready === true) return <CircleCheck className="size-4 text-success" aria-label="hat die neue CA" />
  if (ready === false) return <CircleX className="size-4 text-amber-600" aria-label="noch nicht" />
  return <CircleHelp className="size-4 text-muted-foreground" aria-label="unbekannt" />
}

function RotationCard({ ca, rotation }: { ca: CertificateInfo; rotation: CaRotation }) {
  const client = useQueryClient()
  const [years, setYears] = useState(10)
  const step = useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown; done: string }) => api.post<PkiState>(`/pki/ca/${path}`, body),
    onSuccess: (data, v) => {
      client.setQueryData(["pki"], data)
      client.invalidateQueries({ queryKey: ["system"] })
      toast.success(v.done)
    },
    onError: (e) => toast.error(e.message),
  })
  const { state, collectors } = rotation
  const notReady = collectors.filter((c) => c.ready !== true)
  const phase = state === "none" ? 0 : state === "prepared" ? 1 : 2
  const soon = ca.days_left < 365

  return (
    <Card className={cn("mt-6", soon && state === "none" && "border-amber-500/60")}>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <RotateCw className="size-4" /> CA erneuern
        </CardTitle>
        <CardDescription>
          Wechsel auf eine neue Zertifizierungsstelle ohne Vor-Ort-Termin: Die Sammler bekommen die neue CA über ihre
          bestehende, geprüfte Verbindung automatisch. Nur Browser/Rechner brauchen das neue CA-Zertifikat (z. B. per
          Gruppenrichtlinie).
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        <ol className="grid gap-2 sm:grid-cols-3">
          {[
            ["Vorbereiten", "Neue CA anlegen. Die bisherige signiert weiter, beide werden vertraut."],
            ["Umschalten", "Neue CA signiert ab jetzt (neues HTTPS-Zertifikat). Die alte wird noch vertraut."],
            ["Abschließen", "Alte CA aus allen Vertrauenslisten entfernen."],
          ].map(([title, text], i) => (
            <li
              key={title}
              className={cn(
                "rounded-md border px-3 py-2",
                i === phase && state !== "none" && "border-primary ring-2 ring-primary/20",
                i < phase && "opacity-60",
              )}
            >
              <div className="font-medium">
                {i + 1}. {title} {i < phase && <CircleCheck className="inline size-3.5 text-success" />}
              </div>
              <p className="text-xs text-muted-foreground">{text}</p>
            </li>
          ))}
        </ol>

        {state === "none" && (
          <>
            {soon && (
              <p className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-amber-800 dark:text-warning">
                Die CA läuft in {ca.days_left} Tagen ab – jetzt erneuern, damit genug Zeit für das Verteilen bleibt.
              </p>
            )}
            <div className="flex flex-wrap items-end gap-3">
              <div className="grid gap-1.5">
                <Label>Laufzeit der neuen CA</Label>
                <div className="flex gap-1">
                  {[5, 10].map((y) => (
                    <Button key={y} type="button" size="sm" variant={years === y ? "default" : "outline"} onClick={() => setYears(y)}>
                      {y} Jahre
                    </Button>
                  ))}
                </div>
              </div>
              <Button
                variant="outline"
                disabled={step.isPending}
                onClick={() =>
                  window.confirm(`Neue CA mit ${years} Jahren Laufzeit vorbereiten? Bis zum Umschalten ändert sich nichts am Betrieb.`) &&
                  step.mutate({ path: "rotate", body: { years }, done: "Neue CA vorbereitet – die Sammler holen sie sich jetzt ab." })
                }
              >
                {step.isPending ? <Loader2 className="animate-spin" /> : <RotateCw />} Neue CA vorbereiten
              </Button>
            </div>
          </>
        )}

        {state !== "none" && (
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="grid content-start gap-2">
              {rotation.pending && (
                <>
                  <span className="text-muted-foreground">Neue CA (vorbereitet)</span>
                  <Validity c={rotation.pending} />
                  <Fingerprint value={rotation.pending.fingerprint} />
                  <Button asChild variant="outline" className="justify-self-start">
                    <a href="/api/pki/ca.pem?which=pending" download>
                      <Download /> Neues CA-Zertifikat für die GPO
                    </a>
                  </Button>
                </>
              )}
              {rotation.previous && (
                <>
                  <span className="text-muted-foreground">Bisherige CA (wird noch vertraut)</span>
                  <Validity c={rotation.previous} />
                  <Fingerprint value={rotation.previous.fingerprint} />
                </>
              )}
            </div>
            <div className="grid content-start gap-2">
              <span className="text-muted-foreground">Sammler mit aktueller CA-Liste</span>
              {collectors.length === 0 ? (
                <p className="text-xs text-muted-foreground">Keine aktiven Sammler.</p>
              ) : (
                <ul className="grid gap-1 rounded-md border p-2">
                  {collectors.map((c) => (
                    <li key={c.id} className="flex items-center gap-2">
                      <ReadyIcon ready={c.ready} />
                      <span className="font-medium">{c.name}</span>
                      <span className="text-xs text-muted-foreground">
                        {c.customer}
                        {!c.online && " · offline"}
                        {c.ready === null && " · Stand unbekannt (ältere Version oder eigene CA-Datei)"}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}

        {state === "prepared" && (
          <div className="flex flex-wrap justify-between gap-2">
            <Button
              variant="ghost"
              disabled={step.isPending}
              onClick={() =>
                window.confirm("Vorbereitete CA verwerfen?") && step.mutate({ path: "abort", done: "CA-Wechsel abgebrochen." })
              }
            >
              <X /> Abbrechen
            </Button>
            <Button
              disabled={step.isPending}
              onClick={() =>
                window.confirm(
                  (notReady.length
                    ? `${notReady.length} Sammler haben die neue CA noch nicht bestätigt (${notReady.map((c) => c.name).join(", ")}). ` +
                      "Sie vertrauen nach dem Umschalten dem HTTPS-Zertifikat nicht mehr, bis sie sich melden – dann ggf. neu koppeln.\n\n"
                    : "") + "Jetzt auf die neue CA umschalten? Browser ohne das neue CA-Zertifikat zeigen danach eine Warnung.",
                ) && step.mutate({ path: "switch", done: "Umgeschaltet – neues HTTPS-Zertifikat ist aktiv." })
              }
            >
              {step.isPending ? <Loader2 className="animate-spin" /> : <ArrowRightLeft />} Umschalten
            </Button>
          </div>
        )}

        {state === "switched" && (
          <div className="flex justify-end">
            <Button
              disabled={step.isPending}
              onClick={() =>
                window.confirm("CA-Wechsel abschließen? Die alte CA wird danach nirgends mehr vertraut.") &&
                step.mutate({ path: "finish", done: "CA-Wechsel abgeschlossen." })
              }
            >
              {step.isPending ? <Loader2 className="animate-spin" /> : <CircleCheck />} Abschließen
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
