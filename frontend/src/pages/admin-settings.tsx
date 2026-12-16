import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Activity, Gauge, Globe, Loader2, Network, RotateCcw, Save, ShieldCheck } from "lucide-react"
import { type FormEvent, type ReactNode, useEffect, useState } from "react"
import { toast } from "sonner"

import { FormError } from "@/components/form-error"
import { MailSettingsCard } from "@/components/notifications/mail-settings"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { api } from "@/lib/api"
import { formatDateTime } from "@/lib/format"
import type { SystemInfo } from "@/lib/types"

interface Values {
  poll_interval_minutes: number
  poll_concurrency: number
  history_minutes: number
  wake_printers: boolean
  history_detail_days: number
  snmp_timeout: number
  snmp_retries: number
  snmp_port: number
  low_supply_percent: number
  security_scan_hours: number
  security_timeout: number
  printer_web_https: boolean
}

interface SettingsData {
  values: Values
  defaults: Values
  changed: (keyof Values)[]
}

type Field = {
  key: keyof Values
  kind?: "switch"
  label: string
  unit: string
  min: number
  max: number
  step?: number
  hint: string
}

const SECTIONS: { title: string; description: string; icon: ReactNode; fields: Field[] }[] = [
  {
    title: "Abfrage",
    description: "Wie oft und wie viele Drucker gleichzeitig abgefragt werden.",
    icon: <Activity className="size-4" />,
    fields: [
      { key: "poll_interval_minutes", label: "Abfrageintervall", unit: "Minuten", min: 1, max: 1440, hint: "Alle Drucker werden in diesem Abstand abgefragt." },
      { key: "poll_concurrency", label: "Gleichzeitige Abfragen", unit: "Drucker", min: 1, max: 200, hint: "Mehr = schneller bei vielen Druckern, aber mehr Netzlast." },
      { key: "history_minutes", label: "Verlauf speichern", unit: "Minuten", min: 5, max: 1440, hint: "Höchstens so oft entsteht automatisch ein Verlaufseintrag (manuelle Abfragen immer)." },
      { key: "history_detail_days", label: "Verlauf im Detail", unit: "Tage", min: 0, max: 3650, hint: "So lange bleiben alle Verlaufseinträge erhalten, danach nur einer je Tag (Seitenzähler bleiben genau). 0 = nie ausdünnen." },
      {
        key: "wake_printers",
        kind: "switch",
        label: "Drucker im Energiesparmodus aufwecken",
        unit: "",
        min: 0,
        max: 1,
        hint: "Antwortet ein Drucker nicht, klopft PaperHawk an (Port 9100/80/443/631, ohne Daten), wartet kurz und fragt erneut. Reagiert er nur auf das Anklopfen, gilt er als „Energiesparmodus“ – ohne Ausfall-Meldung.",
      },
    ],
  },
  {
    title: "SNMP",
    description: "Verbindungsparameter. Zugangsdaten (Community, SNMPv3) stehen unter Verwaltung → Zugangsdaten.",
    icon: <Network className="size-4" />,
    fields: [
      { key: "snmp_timeout", label: "Timeout", unit: "Sekunden", min: 0.5, max: 30, step: 0.5, hint: "Wartezeit je Anfrage. Langsame Standorte (VPN): höher." },
      { key: "snmp_retries", label: "Wiederholungen", unit: "×", min: 0, max: 5, hint: "Wie oft eine unbeantwortete Anfrage wiederholt wird." },
      { key: "snmp_port", label: "Port", unit: "UDP", min: 1, max: 65535, hint: "Standard ist 161." },
    ],
  },
  {
    title: "Warnschwellen",
    description: "Ab wann PaperHawk warnt.",
    icon: <Gauge className="size-4" />,
    fields: [
      { key: "low_supply_percent", label: "Verbrauchsmaterial niedrig ab", unit: "%", min: 1, max: 50, hint: "Vorgabe für alle – Kunden (Verwaltung → Kundeneinstellungen) und einzelne Drucker können abweichen." },
    ],
  },
  {
    title: "Sicherheitsprüfung",
    description: "Wie oft die Sicherheitsrichtlinien geprüft werden.",
    icon: <ShieldCheck className="size-4" />,
    fields: [
      { key: "security_scan_hours", label: "Prüfung alle", unit: "Stunden", min: 0, max: 168, hint: "0 = nur manuell („Alle prüfen“)." },
      { key: "security_timeout", label: "Timeout Portprüfung", unit: "Sekunden", min: 0.5, max: 30, step: 0.5, hint: "Wartezeit je Port- bzw. HTTPS-Verbindung." },
    ],
  },
  {
    title: "Drucker-Weboberflächen",
    description: "Wie der Knopf „Weboberfläche“ den Drucker öffnet.",
    icon: <Globe className="size-4" />,
    fields: [
      {
        key: "printer_web_https",
        kind: "switch",
        label: "Per HTTPS öffnen",
        unit: "",
        min: 0,
        max: 1,
        hint: "Gilt für alle Drucker mit „Automatisch“. Einzelne Drucker (anderes Protokoll oder anderer Port): Drucker bearbeiten → „Zugang und Weboberfläche nur für diesen Drucker“.",
      },
    ],
  },
]

const SWITCHES = new Set<keyof Values>(["wake_printers", "printer_web_https"])

function toValue(key: keyof Values, v: string): number | boolean {
  return SWITCHES.has(key) ? v === "1" : Number(v.replace(",", "."))
}

export function SettingsPage() {
  const client = useQueryClient()
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api.get<SettingsData>("/settings") })
  const system = useQuery({ queryKey: ["system"], queryFn: () => api.get<SystemInfo>("/system") })
  const [form, setForm] = useState<Record<keyof Values, string> | null>(null)

  useEffect(() => {
    if (settings.data && form === null) {
      setForm(Object.fromEntries(Object.entries(settings.data.values).map(([k, v]) => [k, typeof v === "boolean" ? (v ? "1" : "0") : String(v)])) as Record<keyof Values, string>)
    }
  }, [settings.data, form])

  const save = useMutation({
    mutationFn: () =>
      api.put<SettingsData>("/settings", Object.fromEntries(Object.entries(form!).map(([k, v]) => [k, toValue(k as keyof Values, v)]))),
    onSuccess: (data) => {
      client.setQueryData(["settings"], data)
      client.invalidateQueries({ queryKey: ["system"] })
      setForm(null)
      toast.success("Einstellungen gespeichert – gelten ab sofort.")
    },
  })
  const reset = useMutation({
    mutationFn: () => api.delete<void>("/settings"),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["settings"] })
      setForm(null)
      toast.success("Startwerte aus config.yaml wiederhergestellt.")
    },
    onError: (e) => toast.error(e.message),
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate()
  }

  if (!settings.data || !form) return <Skeleton className="h-96" />
  const { defaults, changed } = settings.data
  const dirty = Object.entries(form).some(([k, v]) => toValue(k as keyof Values, v) !== settings.data!.values[k as keyof Values])

  return (
    <>
    <form onSubmit={submit}>
      <PageHeader
        title="Einstellungen"
        description="Änderungen gelten sofort, ohne Neustart. Startwerte kommen aus config.yaml."
        actions={
          <>
            <Button type="button" variant="outline" disabled={changed.length === 0 || reset.isPending} onClick={() => reset.mutate()}>
              <RotateCcw /> Startwerte
            </Button>
            <Button type="submit" disabled={!dirty || save.isPending}>
              {save.isPending ? <Loader2 className="animate-spin" /> : <Save />} Speichern
            </Button>
          </>
        }
      />
      <FormError error={save.error} />
      <div className="mt-2 grid gap-6 lg:grid-cols-2">
        {SECTIONS.map((section) => (
          <Card key={section.title} className={section.title === "Warnschwellen" ? "" : ""}>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <span className="text-muted-foreground">{section.icon}</span> {section.title}
              </CardTitle>
              <CardDescription>{section.description}</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-5">
              {section.fields.map((field) => (
                <div key={field.key} className="grid gap-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <Label htmlFor={`s-${field.key}`}>{field.label}</Label>
                    {changed.includes(field.key) && (
                      <Badge variant="outline" className="text-xs font-normal" title="In der Weboberfläche geändert">
                        geändert · Start: {typeof defaults[field.key] === "boolean" ? (defaults[field.key] ? "an" : "aus") : defaults[field.key]}
                      </Badge>
                    )}
                  </div>
                  {field.kind === "switch" ? (
                    <Switch
                      id={`s-${field.key}`}
                      checked={form[field.key] === "1"}
                      onCheckedChange={(on) => setForm({ ...form, [field.key]: on ? "1" : "0" })}
                    />
                  ) : (
                  <div className="flex items-center gap-2">
                    <Input
                      id={`s-${field.key}`}
                      type="number"
                      inputMode="decimal"
                      min={field.min}
                      max={field.max}
                      step={field.step ?? 1}
                      required
                      className="w-32 tabular-nums"
                      value={form[field.key]}
                      onChange={(e) => setForm({ ...form, [field.key]: e.target.value })}
                    />
                    <span className="text-sm text-muted-foreground">{field.unit}</span>
                  </div>
                  )}
                  <p className="text-xs text-muted-foreground">{field.hint}</p>
                </div>
              ))}
            </CardContent>
          </Card>
        ))}
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Status</CardTitle>
            <CardDescription>Hintergrundabfrage</CardDescription>
          </CardHeader>
          <CardContent>
            <dl className="divide-y text-sm">
              {(
                [
                  ["Letzter Abfragezyklus", formatDateTime(system.data?.last_cycle_at)],
                  ["Intervall", `${Math.round((system.data?.poll_interval_seconds ?? 0) / 60)} Minuten`],
                  ["Herstellerprofile", String(system.data?.profiles ?? "–")],
                  ["Version", system.data?.version ?? "–"],
                ] as const
              ).map(([label, value]) => (
                <div key={label} className="flex justify-between gap-4 py-2">
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="font-medium">{value}</dd>
                </div>
              ))}
            </dl>
          </CardContent>
        </Card>
      </div>
    </form>
    <div className="mt-6">
      <MailSettingsCard />
    </div>
    </>
  )
}
