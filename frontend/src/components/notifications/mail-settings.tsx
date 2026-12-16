import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Loader2, Mail, Send } from "lucide-react"
import { type FormEvent, useEffect, useState } from "react"
import { toast } from "sonner"

import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { useMe } from "@/hooks/use-auth"
import { api } from "@/lib/api"
import type { MailSettings } from "@/lib/types"

const PORTS = { starttls: 587, ssl: 465, none: 25 } as const

/** Smarthost für den E-Mail-Versand (nur Oberadmin). */
export function MailSettingsCard() {
  const client = useQueryClient()
  const { data: me } = useMe()
  const mail = useQuery({ queryKey: ["notifications", "mail"], queryFn: () => api.get<MailSettings>("/notifications/mail") })
  const [form, setForm] = useState<(Omit<MailSettings, "has_password" | "ready"> & { password: string }) | null>(null)
  const [testTo, setTestTo] = useState("")

  useEffect(() => {
    if (mail.data && form === null) {
      const { has_password: _h, ready: _r, ...rest } = mail.data
      setForm({ ...rest, password: "", base_url: rest.base_url || window.location.origin })
    }
  }, [mail.data, form])
  useEffect(() => {
    if (me?.email && !testTo) setTestTo(me.email)
  }, [me, testTo])

  const save = useMutation({
    mutationFn: () => api.put<MailSettings>("/notifications/mail", { ...form, port: Number(form!.port), password: form!.password || null }),
    onSuccess: (data) => {
      toast.success(data.ready ? "E-Mail-Versand gespeichert und aktiv." : "Gespeichert – der Versand ist ausgeschaltet.")
      setForm((f) => (f ? { ...f, password: "" } : f))
      client.invalidateQueries({ queryKey: ["notifications"] })
    },
  })
  const test = useMutation({
    mutationFn: () => api.post<{ detail: string }>("/notifications/mail/test", { to: testTo }),
    onSuccess: (r) => toast.success(r.detail),
    onError: (e) => toast.error(e.message, { duration: 10_000 }),
  })

  if (!form) return null
  const set = <K extends keyof typeof form>(key: K, value: (typeof form)[K]) => setForm({ ...form, [key]: value })

  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate()
  }

  return (
    <Card id="mail" className="scroll-mt-20">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Mail className="size-4" /> E-Mail-Versand (Smarthost)
        </CardTitle>
        <CardDescription>
          Benachrichtigungen gehen ausschließlich über diesen Smarthost. Empfänger: Verwaltung → Benachrichtigungen.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="grid gap-4">
          <div className="flex items-center justify-between rounded-md border px-3 py-2.5">
            <div>
              <Label htmlFor="m-enabled">Versand aktiv</Label>
              <p className="text-xs text-muted-foreground">Aus: Meldungen werden nur protokolliert.</p>
            </div>
            <Switch id="m-enabled" checked={form.enabled} onCheckedChange={(v) => set("enabled", v)} />
          </div>
          <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_7rem_14rem]">
            <FormField id="m-host" label="Smarthost" placeholder="smtp.example.org" value={form.host} onChange={(e) => set("host", e.target.value)} />
            <FormField id="m-port" label="Port" type="number" min={1} max={65535} value={String(form.port)} onChange={(e) => set("port", Number(e.target.value))} />
            <div className="grid gap-2">
              <Label>Verschlüsselung</Label>
              <Select
                value={form.security}
                onValueChange={(v) => setForm({ ...form, security: v as MailSettings["security"], port: PORTS[v as keyof typeof PORTS] })}
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="starttls">STARTTLS (587)</SelectItem>
                  <SelectItem value="ssl">SSL/TLS (465)</SelectItem>
                  <SelectItem value="none">keine (25, nur im LAN)</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          {form.security === "none" && (
            <p className="-mt-2 text-xs text-amber-700 dark:text-warning">
              Ohne Verschlüsselung gehen Mails und ggf. Kennwort im Klartext über das Netz – nur für einen Smarthost im
              eigenen, vertrauenswürdigen Netz.
            </p>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField id="m-user" label="Benutzer (optional)" autoComplete="off" value={form.username} onChange={(e) => set("username", e.target.value)} />
            <FormField
              id="m-pass"
              label="Kennwort"
              type="password"
              autoComplete="new-password"
              placeholder={mail.data?.has_password ? "•••••• (gespeichert – leer lassen)" : ""}
              value={form.password}
              onChange={(e) => set("password", e.target.value)}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField id="m-from" label="Absender-Adresse" type="email" placeholder="paperhawk@example.org" value={form.from_address} onChange={(e) => set("from_address", e.target.value)} />
            <FormField id="m-from-name" label="Absender-Name" value={form.from_name} onChange={(e) => set("from_name", e.target.value)} />
          </div>
          <FormField
            id="m-base"
            label="Adresse der Weboberfläche"
            hint="Für Links in den Mails, z. B. https://paperhawk.example.org"
            value={form.base_url}
            onChange={(e) => set("base_url", e.target.value)}
          />
          <div className="flex items-center justify-between rounded-md border px-3 py-2.5">
            <div>
              <Label htmlFor="m-verify">Zertifikat prüfen</Label>
              <p className="text-xs text-muted-foreground">Nur bei eigenem Smarthost mit selbstsigniertem Zertifikat abschalten.</p>
            </div>
            <Switch id="m-verify" checked={form.verify_tls} onCheckedChange={(v) => set("verify_tls", v)} />
          </div>
          <FormError error={save.error} />
          <div className="flex flex-wrap items-end justify-between gap-3 border-t pt-4">
            <div className="flex flex-wrap items-end gap-2">
              <div className="grid gap-2">
                <Label htmlFor="m-test">Testmail an</Label>
                <Input id="m-test" type="email" className="w-64" value={testTo} onChange={(e) => setTestTo(e.target.value)} />
              </div>
              <Button type="button" variant="outline" disabled={!testTo || test.isPending} onClick={() => test.mutate()}>
                {test.isPending ? <Loader2 className="animate-spin" /> : <Send />} Testmail senden
              </Button>
            </div>
            <Button type="submit" disabled={save.isPending}>
              {save.isPending && <Loader2 className="animate-spin" />}
              Speichern
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">Die Testmail nutzt die gespeicherten Werte – vorher speichern.</p>
        </form>
      </CardContent>
    </Card>
  )
}
