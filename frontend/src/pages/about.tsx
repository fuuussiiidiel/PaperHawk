import { useQuery } from "@tanstack/react-query"
import { ExternalLink } from "lucide-react"

import { LogoMark } from "@/components/logo"
import { PageHeader } from "@/components/page-header"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { useSetupStatus } from "@/hooks/use-auth"
import { COMPONENTS, copyrightLine, LICENSE_NAME, LICENSE_URL, REPOSITORY_URL } from "@/lib/about"
import { api } from "@/lib/api"
import { formatDateTime } from "@/lib/format"
import type { SystemInfo } from "@/lib/types"

export function AboutPage() {
  const status = useSetupStatus()
  const system = useQuery({ queryKey: ["system"], queryFn: () => api.get<SystemInfo>("/system") })
  const version = status.data?.version ?? "…"

  return (
    <>
      <PageHeader title="Über PaperHawk" description="Version, Urheberrecht und verwendete Bausteine." />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardContent className="flex flex-col gap-5 pt-2 sm:flex-row sm:items-center">
            <LogoMark className="size-16 shrink-0" />
            <div className="grid gap-1">
              <div className="flex flex-wrap items-baseline gap-x-3">
                <span className="text-2xl font-semibold tracking-tight">PaperHawk</span>
                <span className="rounded-md bg-muted px-2 py-0.5 font-mono text-sm">Version {version}</span>
              </div>
              <p className="text-sm text-muted-foreground">
                Herstellerunabhängiges Drucker-Monitoring per SNMP – Füllstände, Zähler, Firmware und Sicherheit.
              </p>
              <p className="mt-2 text-sm font-medium">{copyrightLine()}</p>
              <p className="text-sm text-muted-foreground">
                Veröffentlicht unter der{" "}
                <a
                  href={LICENSE_URL}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 underline underline-offset-2"
                >
                  {LICENSE_NAME} <ExternalLink className="size-3" />
                </a>{" "}
                – ohne jede Gewährleistung. Nach Abschnitt 7(b) muss die Namensnennung des Urhebers in
                der Oberfläche erhalten und sichtbar bleiben.{" "}
                <a
                  href={REPOSITORY_URL}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 underline underline-offset-2"
                >
                  Quellcode <ExternalLink className="size-3" />
                </a>
              </p>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Diese Installation</CardTitle>
          </CardHeader>
          <CardContent>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
              <dt className="text-muted-foreground">Version</dt>
              <dd className="text-right font-mono">{version}</dd>
              <dt className="text-muted-foreground">Datenbank</dt>
              <dd className="text-right">{system.data?.database || "–"}</dd>
              <dt className="text-muted-foreground">Profile</dt>
              <dd className="text-right tabular-nums">{system.data?.profiles ?? "–"}</dd>
              <dt className="text-muted-foreground">Abfrage alle</dt>
              <dd className="text-right tabular-nums">
                {system.data ? `${Math.round(system.data.poll_interval_seconds / 60)} Min.` : "–"}
              </dd>
              <dt className="text-muted-foreground">Letzter Durchlauf</dt>
              <dd className="text-right">{formatDateTime(system.data?.last_cycle_at)}</dd>
            </dl>
          </CardContent>
        </Card>

        <Card className="lg:col-span-3">
          <CardHeader>
            <CardTitle className="text-base">Open-Source-Bausteine</CardTitle>
            <CardDescription>
              PaperHawk verwendet unter anderem diese Projekte. Vielen Dank an alle Beteiligten.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-x-8 gap-y-1.5 text-sm sm:grid-cols-2 lg:grid-cols-3">
            {COMPONENTS.map((c) => (
              <div key={c.name} className="flex items-baseline justify-between gap-3 border-b border-dashed py-1">
                <span>
                  {c.name} <span className="text-xs text-muted-foreground">· {c.part}</span>
                </span>
                <span className="shrink-0 text-xs text-muted-foreground">{c.license}</span>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>
    </>
  )
}
