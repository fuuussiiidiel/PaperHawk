import { useMutation, useQuery } from "@tanstack/react-query"
import { Download, Loader2, Play, Search } from "lucide-react"
import { type FormEvent, useMemo, useState } from "react"
import { toast } from "sonner"

import { FormError } from "@/components/form-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { formatNumber } from "@/lib/format"
import type { PrinterDetail } from "@/lib/types"
import { cn } from "@/lib/utils"

interface WalkJob {
  id: string
  root: string
  status: "pending" | "sent" | "running" | "done" | "error"
  via_collector: boolean
  error: string | null
  count: number
  truncated: boolean
  duration_ms: number | null
  values?: [string, string, string][]
}

const SHOWN = 2000 // mehr Zeilen machen den Browser träge – dafür gibt es den Filter

/** SNMP-Rohwerte eines Druckers: Zweig einmalig auslesen, durchsuchen, als Aufzeichnung laden. */
export function SnmpRawValues({ printer }: { printer: PrinterDetail }) {
  const roots = useQuery({
    queryKey: ["snmp-roots", printer.id],
    queryFn: () => api.get<{ root: string; label: string }[]>(`/printers/${printer.id}/snmp-roots`),
  })
  const [root, setRoot] = useState("1.3.6.1.2.1.43")
  const [jobId, setJobId] = useState<string | null>(null)
  const [filter, setFilter] = useState("")

  const start = useMutation({
    mutationFn: () => api.post<WalkJob>(`/printers/${printer.id}/snmp-walk`, { root }),
    onSuccess: (job) => {
      setJobId(job.id)
      setFilter("")
      if (job.via_collector) toast.info("Auftrag an den Sammler übergeben – er beginnt sofort mit dem Auslesen.")
    },
  })
  const job = useQuery({
    queryKey: ["snmp-walk", jobId],
    queryFn: () => api.get<WalkJob>(`/snmp-walks/${jobId}`),
    enabled: jobId !== null,
    refetchInterval: (q) => (q.state.data && ["done", "error"].includes(q.state.data.status) ? false : 1500),
  })
  const data = job.data
  const busy = start.isPending || (data !== undefined && !["done", "error"].includes(data.status))

  const rows = useMemo(() => {
    const term = filter.trim().toLowerCase()
    const all = data?.values ?? []
    return term ? all.filter(([oid, , value]) => oid.includes(term) || value.toLowerCase().includes(term)) : all
  }, [data?.values, filter])

  function submit(event: FormEvent) {
    event.preventDefault()
    start.mutate()
  }

  return (
    <div className="grid gap-6">
      <Card>
        <CardHeader>
          <CardTitle className="text-base">SNMP-Rohwerte</CardTitle>
          <CardDescription>
            Liest einen OID-Zweig einmalig und nur lesend aus – mit den Zugangsdaten dieses Druckers
            {printer.collector ? ` über den Sammler „${printer.collector.name}“` : " direkt vom Server"}. Gedacht für die
            Arbeit an Profilen: OID anklicken kopiert sie.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3">
          <form onSubmit={submit} className="flex flex-wrap gap-2">
            <Input
              className="max-w-md font-mono"
              value={root}
              onChange={(e) => setRoot(e.target.value)}
              placeholder="z. B. 1.3.6.1.4.1.1347"
              aria-label="OID-Zweig"
            />
            <Button type="submit" disabled={busy || !root.trim()}>
              {busy ? <Loader2 className="animate-spin" /> : <Play />} Auslesen
            </Button>
          </form>
          <div className="flex flex-wrap gap-1.5">
            {roots.data?.map((r) => (
              <button
                key={r.root}
                type="button"
                onClick={() => setRoot(r.root)}
                className={cn(
                  "rounded-full border px-2.5 py-0.5 text-xs hover:bg-accent",
                  root === r.root && "border-primary bg-primary/10",
                )}
                title={r.root}
              >
                {r.label}
              </button>
            ))}
          </div>
          <FormError error={start.error} />
        </CardContent>
      </Card>

      {data && (
        <Card className="gap-0 pb-0">
          <CardHeader className="pb-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-1">
                <CardTitle className="font-mono text-base">{data.root}</CardTitle>
                <CardDescription>
                  {data.status === "pending" || data.status === "sent"
                    ? "Wartet auf den Sammler – er holt den Auftrag mit seinem nächsten Abruf ab (etwa eine Minute)."
                    : data.status === "running"
                      ? "Wird ausgelesen …"
                      : data.status === "error"
                        ? null
                        : `${formatNumber(data.count)} Werte${data.duration_ms !== null ? ` in ${formatNumber(data.duration_ms)} ms` : ""}${data.via_collector ? " · über den Sammler" : ""}`}
                </CardDescription>
              </div>
              {data.status === "done" && (
                <div className="flex flex-wrap gap-2">
                  <Button asChild variant="outline" size="sm">
                    <a href={`/api/snmp-walks/${data.id}/download`} download>
                      <Download /> Aufzeichnung (anonymisiert)
                    </a>
                  </Button>
                  <Button asChild variant="ghost" size="sm">
                    <a href={`/api/snmp-walks/${data.id}/download?anonymized=false`} download>
                      <Download /> roh
                    </a>
                  </Button>
                </div>
              )}
            </div>
            {data.error && <p className="text-sm text-destructive">{data.error}</p>}
            {data.truncated && (
              <p className="text-xs text-amber-700 dark:text-warning">
                Nur die ersten {formatNumber(data.count)} Werte – für mehr einen kleineren Zweig wählen.
              </p>
            )}
            {busy && <Loader2 className="size-5 animate-spin text-muted-foreground" />}
          </CardHeader>
          {data.status === "done" && (
            <CardContent className="grid gap-3 px-0">
              <div className="relative mx-6 max-w-md">
                <Search className="absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
                <Input
                  className="pl-8"
                  placeholder="Filtern nach OID oder Wert, z. B. firm, toner, 43.11"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                />
              </div>
              <Table className="table-fixed">
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-[42%] pl-6">OID</TableHead>
                    <TableHead className="w-28">Typ</TableHead>
                    <TableHead className="pr-6">Wert</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.slice(0, SHOWN).map(([oid, kind, value]) => (
                    <TableRow key={oid}>
                      <TableCell className="pl-6 align-top">
                        <button
                          type="button"
                          title="OID kopieren"
                          className="text-left font-mono text-xs break-all hover:underline"
                          onClick={() => navigator.clipboard.writeText(oid).then(() => toast.success("OID kopiert."))}
                        >
                          {oid}
                        </button>
                      </TableCell>
                      <TableCell className="align-top">
                        <Badge variant="outline" className="font-normal">
                          {kind}
                        </Badge>
                      </TableCell>
                      <TableCell className="pr-6 align-top font-mono text-xs whitespace-pre-wrap break-all">
                        {value || <span className="text-muted-foreground">(leer)</span>}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              {rows.length > SHOWN && (
                <p className="px-6 pb-4 text-xs text-muted-foreground">
                  {formatNumber(rows.length - SHOWN)} weitere Werte – Filter verwenden oder die Aufzeichnung laden.
                </p>
              )}
              {rows.length === 0 && <p className="px-6 pb-4 text-sm text-muted-foreground">Keine Treffer.</p>}
            </CardContent>
          )}
        </Card>
      )}
    </div>
  )
}
