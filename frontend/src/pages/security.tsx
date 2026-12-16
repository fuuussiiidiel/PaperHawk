import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronRight, Loader2, Search, ShieldAlert, ShieldCheck, ShieldQuestion, X } from "lucide-react"
import { Fragment, useMemo, useState } from "react"
import { Link } from "react-router"
import { toast } from "sonner"

import { PageHeader } from "@/components/page-header"
import { SeverityBadge, SOURCE_LABEL, StatusIcon } from "@/components/security/badges"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { Label } from "@/components/ui/label"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useMe } from "@/hooks/use-auth"
import { isAdmin } from "@/lib/roles"
import { api } from "@/lib/api"
import { useShowCustomer } from "@/components/customer-select"
import { useSelectedCustomer } from "@/lib/customer"
import { formatDateTime, formatRelative } from "@/lib/format"
import type { SecurityOverview } from "@/lib/types"
import { cn } from "@/lib/utils"

export function useSecurityOverview() {
  return useQuery({
    queryKey: ["security", "overview"],
    queryFn: () => api.get<SecurityOverview>("/security/overview"),
    refetchInterval: 60_000,
  })
}

export function SecurityPage() {
  const { data: me } = useMe()
  const client = useQueryClient()
  const overview = useSecurityOverview()
  const showCustomer = useShowCustomer(useSelectedCustomer())
  const [ruleFilter, setRuleFilter] = useState<{ key: string; title: string; ids: number[] } | null>(null)
  const [onlyFailing, setOnlyFailing] = useState(false)
  const [search, setSearch] = useState("")
  const [open, setOpen] = useState<number | null>(null)
  const data = overview.data

  const scanAll = useMutation({
    mutationFn: () => api.post("/security/scan"),
    onSuccess: () => {
      toast.info("Sicherheitsprüfung aller Drucker gestartet – Ergebnisse erscheinen nach und nach.")
      setTimeout(() => client.invalidateQueries({ queryKey: ["security"] }), 8000)
    },
  })

  const printers = useMemo(() => {
    const term = search.trim().toLowerCase()
    return (data?.printers ?? [])
      .filter((p) => !ruleFilter || ruleFilter.ids.includes(p.printer_id))
      .filter((p) => !onlyFailing || p.failed > 0)
      .filter((p) => !term || [p.name, p.host, p.location, p.policy_name, p.customer_name].filter(Boolean).some((v) => v!.toLowerCase().includes(term)))
  }, [data, ruleFilter, onlyFailing, search])

  const failingRules = (data?.rules ?? []).filter((r) => r.failed > 0)

  return (
    <>
      <PageHeader
        title="Sicherheit"
        description="Umsetzungsstand der Sicherheitsrichtlinien – welche Geräte gegen welche Regel verstoßen."
        actions={
          <>
            {isAdmin(me) && (
              <Button variant="outline" asChild>
                <Link to="/admin/sicherheitsrichtlinien">Richtlinien verwalten</Link>
              </Button>
            )}
            <Button onClick={() => scanAll.mutate()} disabled={scanAll.isPending}>
              {scanAll.isPending ? <Loader2 className="animate-spin" /> : <ShieldCheck />} Alle prüfen
            </Button>
          </>
        }
      />

      {!data ? (
        <Skeleton className="h-96" />
      ) : data.printers.every((p) => p.policy_id === null) ? (
        <Card>
          <div className="flex flex-col items-center gap-3 px-6 py-14 text-center">
            <ShieldQuestion className="size-10 text-muted-foreground" />
            <div className="font-semibold">Noch keine Sicherheitsrichtlinie zugeordnet</div>
            <p className="max-w-md text-sm text-muted-foreground">
              Unter Verwaltung → Sicherheitsrichtlinien eine Richtlinie anlegen (z. B. aus der Vorlage „Basisschutz“) und
              als global festlegen oder einem Standort bzw. Drucker zuordnen.
            </p>
            {isAdmin(me) && (
              <Button asChild>
                <Link to="/admin/sicherheitsrichtlinien">Zu den Sicherheitsrichtlinien</Link>
              </Button>
            )}
          </div>
        </Card>
      ) : (
        <>
          <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Card className="gap-1 px-4 py-3">
              <div className="text-xs text-muted-foreground">Erfüllungsgrad</div>
              <div className={cn("text-2xl font-semibold tabular-nums", (data.score ?? 0) >= 90 ? "text-success" : (data.score ?? 0) >= 70 ? "text-amber-600 dark:text-warning" : "text-destructive")}>
                {data.score !== null ? `${data.score.toLocaleString("de-DE")} %` : "–"}
              </div>
              <div className="text-xs text-muted-foreground">erfüllte Prüfungen</div>
            </Card>
            <Card className="gap-1 px-4 py-3">
              <div className="text-xs text-muted-foreground">Konform</div>
              <div className="text-2xl font-semibold text-success tabular-nums">{data.compliant}</div>
              <div className="text-xs text-muted-foreground">Geräte ohne Verstoß</div>
            </Card>
            <Card className="gap-1 px-4 py-3">
              <div className="text-xs text-muted-foreground">Mit Verstößen</div>
              <div className="text-2xl font-semibold text-destructive tabular-nums">{data.violating}</div>
              <div className="text-xs text-muted-foreground">Geräte</div>
            </Card>
            <Card className="gap-1 px-4 py-3">
              <div className="text-xs text-muted-foreground">Offen</div>
              <div className="text-2xl font-semibold tabular-nums">{data.unchecked + data.without_policy}</div>
              <div className="text-xs text-muted-foreground">
                {data.unchecked} nicht geprüft · {data.without_policy} ohne Richtlinie
              </div>
            </Card>
          </div>

          {failingRules.length > 0 && (
            <Card className="mb-6">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <ShieldAlert className="size-4 text-destructive" /> Verstöße nach Regel
                </CardTitle>
                <CardDescription>Klick auf eine Regel zeigt nur die betroffenen Geräte.</CardDescription>
              </CardHeader>
              <CardContent className="grid gap-1.5">
                {failingRules.map((r) => {
                  const key = `${r.policy_id}-${r.rule_id}`
                  const total = r.passed + r.failed
                  return (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setRuleFilter(ruleFilter?.key === key ? null : { key, title: r.title, ids: r.failing })}
                      className={cn(
                        "grid grid-cols-[minmax(0,1fr)_auto_8rem] items-center gap-3 rounded-md border px-3 py-2 text-left text-sm hover:bg-accent",
                        ruleFilter?.key === key && "border-primary ring-2 ring-primary/20",
                      )}
                    >
                      <span className="min-w-0">
                        <span className="font-medium">{r.title}</span>
                        <span className="ml-2 text-xs text-muted-foreground">{r.policy_name}</span>
                      </span>
                      <SeverityBadge severity={r.severity} />
                      <span className="text-right tabular-nums">
                        <span className="font-semibold text-destructive">{r.failed}</span>
                        <span className="text-muted-foreground"> von {total} Geräten</span>
                      </span>
                    </button>
                  )
                })}
              </CardContent>
            </Card>
          )}

          <div className="mb-3 flex flex-wrap items-center gap-4">
            <div className="relative w-full max-w-sm">
              <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input placeholder="Suchen: Drucker, Standort, Richtlinie …" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" />
            </div>
            <div className="flex items-center gap-2">
              <Switch id="only-failing" checked={onlyFailing} onCheckedChange={setOnlyFailing} />
              <Label htmlFor="only-failing" className="font-normal">
                nur Geräte mit Verstößen
              </Label>
            </div>
            {ruleFilter && (
              <button
                type="button"
                className="inline-flex items-center gap-1 rounded-full border border-primary bg-primary/10 px-2.5 py-1 text-xs"
                onClick={() => setRuleFilter(null)}
              >
                Verstoß gegen „{ruleFilter.title}“ <X className="size-3" />
              </button>
            )}
            {data.last_run_at && (
              <span className="ml-auto text-xs text-muted-foreground">Letzte Prüfung aller Geräte: {formatRelative(data.last_run_at)}</span>
            )}
          </div>

          <Card className="py-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-8 pl-4" />
                  <TableHead>Drucker</TableHead>
                  <TableHead>Richtlinie</TableHead>
                  <TableHead className="text-right">Ergebnis</TableHead>
                  <TableHead className="hidden lg:table-cell">Verstöße</TableHead>
                  <TableHead className="hidden pr-4 md:table-cell">Geprüft</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {printers.map((p) => (
                  <Fragment key={p.printer_id}>
                    <TableRow className="cursor-pointer" onClick={() => setOpen(open === p.printer_id ? null : p.printer_id)}>
                      <TableCell className="pl-4">
                        <ChevronRight className={cn("size-4 text-muted-foreground transition-transform", open === p.printer_id && "rotate-90")} />
                      </TableCell>
                      <TableCell className="min-w-48 whitespace-normal">
                        <Link to={`/drucker/${p.printer_id}`} className="font-medium hover:underline" onClick={(e) => e.stopPropagation()}>
                          {p.name}
                        </Link>
                        <div className="text-xs text-muted-foreground">
                          {[showCustomer ? p.customer_name : "", p.location || p.host].filter(Boolean).join(" · ")}
                        </div>
                      </TableCell>
                      <TableCell>
                        <div className="text-sm">{p.policy_name ?? "–"}</div>
                        <div className="text-xs text-muted-foreground">{SOURCE_LABEL[p.source]}</div>
                      </TableCell>
                      <TableCell className="text-right whitespace-nowrap tabular-nums">
                        {p.policy_id === null ? (
                          <span className="text-muted-foreground">–</span>
                        ) : (
                          <span className="inline-flex items-center gap-3">
                            <span className="inline-flex items-center gap-1 text-success" title="erfüllt">
                              <ShieldCheck className="size-4" /> {p.passed}
                            </span>
                            <span className={cn("inline-flex items-center gap-1", p.failed ? "font-semibold text-destructive" : "text-muted-foreground")} title="Verstöße">
                              <ShieldAlert className="size-4" /> {p.failed}
                            </span>
                            <span className="inline-flex items-center gap-1 text-muted-foreground" title="nicht prüfbar / offen">
                              <ShieldQuestion className="size-4" /> {p.unknown}
                            </span>
                          </span>
                        )}
                      </TableCell>
                      <TableCell className="hidden max-w-xs whitespace-normal lg:table-cell">
                        <div className="truncate text-sm text-destructive">
                          {p.results.filter((r) => r.status === "fail").map((r) => r.title).join(" · ")}
                        </div>
                      </TableCell>
                      <TableCell className="hidden pr-4 text-xs text-muted-foreground md:table-cell">
                        {p.checked_at ? formatRelative(p.checked_at) : "noch nicht"}
                      </TableCell>
                    </TableRow>
                    {open === p.printer_id && (
                      <TableRow className="bg-muted/30 hover:bg-muted/30">
                        <TableCell />
                        <TableCell colSpan={5} className="py-3 pr-4">
                          <div className="grid gap-1.5">
                            {p.results.map((r) => (
                              <div key={r.rule_id} className="grid grid-cols-[1.25rem_minmax(0,16rem)_4rem_minmax(0,1fr)] items-center gap-2 text-sm">
                                <StatusIcon status={r.status} />
                                <span className="truncate">{r.title}</span>
                                <SeverityBadge severity={r.severity} />
                                <span className="truncate text-xs text-muted-foreground" title={r.detail}>
                                  {r.detail}
                                </span>
                              </div>
                            ))}
                            {p.checked_at && <div className="mt-1 text-xs text-muted-foreground">Geprüft: {formatDateTime(p.checked_at)}</div>}
                          </div>
                        </TableCell>
                      </TableRow>
                    )}
                  </Fragment>
                ))}
                {printers.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={6} className="py-10 text-center text-muted-foreground">
                      Keine Geräte für diesen Filter.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </Card>
        </>
      )}
    </>
  )
}
