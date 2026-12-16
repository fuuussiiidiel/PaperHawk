import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Copy, Download, Loader2, ShieldCheck } from "lucide-react"
import { type FormEvent, useState } from "react"
import { useSearchParams } from "react-router"
import { toast } from "sonner"

import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { useMe } from "@/hooks/use-auth"
import { api } from "@/lib/api"
import { formatDateTime } from "@/lib/format"
import { ROLE_LABEL } from "@/lib/roles"

export function AccountPage() {
  const { data: me } = useMe()
  const [form, setForm] = useState({ current: "", next: "", confirm: "" })
  const [localError, setLocalError] = useState<string | null>(null)

  const change = useMutation({
    mutationFn: () => api.post<void>("/auth/password", { current_password: form.current, new_password: form.next }),
    onSuccess: () => {
      toast.success("Kennwort geändert. Andere Anmeldungen wurden beendet.")
      setForm({ current: "", next: "", confirm: "" })
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    setLocalError(null)
    if (form.next !== form.confirm) {
      setLocalError("Die neuen Kennwörter stimmen nicht überein.")
      return
    }
    change.mutate()
  }

  if (!me) return null
  const rows: [string, React.ReactNode][] = [
    ["Benutzername", `@${me.username}`],
    ["Anzeigename", me.display_name],
    ["E-Mail", me.email || "–"],
    ["Rolle", <Badge variant={me.role === "viewer" ? "secondary" : "default"}>{ROLE_LABEL[me.role]}</Badge>],
    ["Konto angelegt", formatDateTime(me.created_at)],
    ["Letzte Anmeldung", formatDateTime(me.last_login_at)],
  ]

  return (
    <>
      <PageHeader title="Mein Konto" description="Ihre Kontodaten und Ihr Kennwort." />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Konto</CardTitle>
            <CardDescription>Änderungen an Name und Rolle nimmt ein Administrator vor.</CardDescription>
          </CardHeader>
          <CardContent>
            <dl className="divide-y text-sm">
              {rows.map(([label, value]) => (
                <div key={label} className="flex items-center justify-between gap-4 py-2.5">
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="text-right font-medium">{value}</dd>
                </div>
              ))}
            </dl>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Kennwort ändern</CardTitle>
            <CardDescription>Mindestens 10 Zeichen. Andere Sitzungen werden danach abgemeldet.</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={submit} className="grid gap-4">
              <FormField
                id="current"
                label="Aktuelles Kennwort"
                type="password"
                autoComplete="current-password"
                required
                value={form.current}
                onChange={(e) => setForm({ ...form, current: e.target.value })}
              />
              <FormField
                id="next"
                label="Neues Kennwort"
                type="password"
                autoComplete="new-password"
                required
                value={form.next}
                onChange={(e) => setForm({ ...form, next: e.target.value })}
              />
              <FormField
                id="confirm"
                label="Neues Kennwort wiederholen"
                type="password"
                autoComplete="new-password"
                required
                value={form.confirm}
                onChange={(e) => setForm({ ...form, confirm: e.target.value })}
              />
              <FormError error={localError ?? change.error} />
              <Button type="submit" disabled={change.isPending} className="justify-self-start">
                {change.isPending && <Loader2 className="animate-spin" />}
                Kennwort ändern
              </Button>
            </form>
          </CardContent>
        </Card>
        <TwoFactorCard />
      </div>
    </>
  )
}

interface TwoFactorState {
  enabled: boolean
  required: boolean
  recovery_left: number
}

function svgDataUrl(svg: string): string {
  return `data:image/svg+xml;base64,${btoa(unescape(encodeURIComponent(svg)))}`
}

function TwoFactorCard() {
  const client = useQueryClient()
  const [params] = useSearchParams()
  const state = useQuery({ queryKey: ["2fa"], queryFn: () => api.get<TwoFactorState>("/auth/2fa") })
  const [setup, setSetup] = useState<{ secret: string; qr_svg: string } | null>(null)
  const [code, setCode] = useState("")
  const [codes, setCodes] = useState<string[] | null>(null)
  const [password, setPassword] = useState("")
  const refresh = () => {
    client.invalidateQueries({ queryKey: ["2fa"] })
    client.invalidateQueries({ queryKey: ["me"] })
  }
  const start = useMutation({
    mutationFn: () => api.post<{ secret: string; qr_svg: string }>("/auth/2fa/setup"),
    onSuccess: (r) => {
      setSetup(r)
      setCode("")
    },
  })
  const activate = useMutation({
    mutationFn: () => api.post<{ recovery_codes: string[] }>("/auth/2fa/activate", { code }),
    onSuccess: (r) => {
      setSetup(null)
      setCodes(r.recovery_codes)
      setCode("")
      refresh()
      toast.success("Zwei-Faktor-Anmeldung ist eingerichtet.")
    },
  })
  const renew = useMutation({
    mutationFn: () => api.post<{ recovery_codes: string[] }>("/auth/2fa/recovery-codes", { code }),
    onSuccess: (r) => {
      setCodes(r.recovery_codes)
      setCode("")
      refresh()
    },
  })
  const off = useMutation({
    mutationFn: () => api.post<void>("/auth/2fa/disable", { password }),
    onSuccess: () => {
      setPassword("")
      refresh()
      toast.success("Zwei-Faktor-Anmeldung ausgeschaltet.")
    },
  })
  const data = state.data
  const forced = params.get("2fa") === "pflicht" && data && !data.enabled

  return (
    <Card className="lg:col-span-2">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <ShieldCheck className="size-4" /> Zwei-Faktor-Anmeldung
          {data && (
            <Badge variant={data.enabled ? "default" : "secondary"}>{data.enabled ? "aktiv" : "aus"}</Badge>
          )}
          {data?.required && <Badge variant="outline">Pflicht</Badge>}
        </CardTitle>
        <CardDescription>
          Zusätzlich zum Kennwort ein Code aus einer Authenticator-App (z. B. Microsoft oder Google Authenticator,
          Aegis, 1Password, Bitwarden).
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        {forced && (
          <p className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-amber-800 dark:text-warning">
            Für Ihr Konto ist die Zwei-Faktor-Anmeldung Pflicht. Bitte jetzt einrichten – danach geht es normal weiter.
          </p>
        )}

        {codes && (
          <div className="grid gap-2 rounded-md border border-sky-500/40 bg-sky-500/5 p-3">
            <div className="font-medium">Wiederherstellungscodes – jetzt sichern, sie werden nur einmal angezeigt</div>
            <p className="text-xs text-muted-foreground">
              Jeder Code gilt genau einmal, falls das Handy fehlt. Ausdrucken oder im Passwort-Tresor ablegen.
            </p>
            <div className="grid grid-cols-2 gap-1 font-mono sm:grid-cols-5">
              {codes.map((c) => (
                <span key={c} className="rounded bg-muted px-2 py-1 text-center">
                  {c}
                </span>
              ))}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="outline"
                onClick={() => navigator.clipboard.writeText(codes.join("\n")).then(() => toast.success("Kopiert."))}
              >
                <Copy /> Kopieren
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={() => {
                  const url = URL.createObjectURL(
                    new Blob([`PaperHawk – Wiederherstellungscodes\n\n${codes.join("\n")}\n`], { type: "text/plain" }),
                  )
                  Object.assign(document.createElement("a"), { href: url, download: "paperhawk-wiederherstellungscodes.txt" }).click()
                  URL.revokeObjectURL(url)
                }}
              >
                <Download /> Als Datei
              </Button>
              <Button size="sm" onClick={() => setCodes(null)}>
                Gesichert
              </Button>
            </div>
          </div>
        )}

        {data && !data.enabled && !setup && (
          <Button className="justify-self-start" onClick={() => start.mutate()} disabled={start.isPending}>
            {start.isPending && <Loader2 className="animate-spin" />} Einrichten
          </Button>
        )}

        {setup && (
          <div className="grid gap-4 md:grid-cols-[auto_1fr]">
            <img
              src={svgDataUrl(setup.qr_svg)}
              alt="QR-Code für die Authenticator-App"
              className="size-48 rounded-md border bg-white p-2"
            />
            <form
              className="grid content-start gap-3"
              onSubmit={(e) => {
                e.preventDefault()
                activate.mutate()
              }}
            >
              <ol className="list-decimal space-y-1 pl-5 text-sm">
                <li>QR-Code mit der Authenticator-App scannen.</li>
                <li>Den angezeigten 6-stelligen Code hier eingeben.</li>
              </ol>
              <p className="text-xs text-muted-foreground">
                Kein Scan möglich? Schlüssel von Hand eingeben:{" "}
                <span className="font-mono break-all text-foreground">{setup.secret.replace(/(.{4})/g, "$1 ").trim()}</span>
              </p>
              <Input
                className="max-w-40 font-mono"
                inputMode="numeric"
                autoComplete="one-time-code"
                placeholder="123456"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                aria-label="Code aus der App"
                autoFocus
              />
              <FormError error={activate.error} />
              <div className="flex gap-2">
                <Button type="submit" disabled={activate.isPending || code.trim().length < 6}>
                  {activate.isPending && <Loader2 className="animate-spin" />} Bestätigen und einschalten
                </Button>
                <Button type="button" variant="ghost" onClick={() => setSetup(null)}>
                  Abbrechen
                </Button>
              </div>
            </form>
          </div>
        )}

        {data?.enabled && (
          <div className="grid gap-4 md:grid-cols-2">
            <form
              className="grid content-start gap-2"
              onSubmit={(e) => {
                e.preventDefault()
                renew.mutate()
              }}
            >
              <div className="font-medium">Wiederherstellungscodes</div>
              <p className="text-xs text-muted-foreground">
                Noch {data.recovery_left} von 10 übrig. Neue erzeugen macht die alten ungültig – dafür einen Code aus der
                App eingeben.
              </p>
              <div className="flex gap-2">
                <Input
                  className="max-w-40 font-mono"
                  inputMode="numeric"
                  placeholder="Code aus der App"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                />
                <Button type="submit" variant="outline" disabled={renew.isPending || code.trim().length < 6}>
                  Neue Codes
                </Button>
              </div>
              <FormError error={renew.error} />
            </form>
            {!data.required && (
              <form
                className="grid content-start gap-2"
                onSubmit={(e) => {
                  e.preventDefault()
                  off.mutate()
                }}
              >
                <div className="font-medium">Ausschalten</div>
                <p className="text-xs text-muted-foreground">Zur Bestätigung das Kennwort eingeben.</p>
                <div className="flex gap-2">
                  <Input
                    type="password"
                    className="max-w-56"
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                  <Button type="submit" variant="outline" disabled={off.isPending || !password}>
                    Ausschalten
                  </Button>
                </div>
                <FormError error={off.error} />
              </form>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  )
}
