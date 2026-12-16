import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Loader2, ShieldCheck } from "lucide-react"
import { Link } from "react-router"
import { toast } from "sonner"

import { SeverityBadge, SOURCE_LABEL, StatusIcon } from "@/components/security/badges"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { api } from "@/lib/api"
import { formatRelative } from "@/lib/format"
import type { PrinterSecurity } from "@/lib/types"

/** Sicherheitsrichtlinie und Prüfergebnisse eines Druckers. */
export function PrinterSecurityCard({ printerId }: { printerId: number }) {
  const client = useQueryClient()
  const query = useQuery({
    queryKey: ["security", "printer", printerId],
    queryFn: () => api.get<PrinterSecurity>(`/security/printers/${printerId}`),
    // beim Sammler angefordert: nachsehen, bis das Ergebnis da ist
    refetchInterval: (q) => (q.state.data?.requested ? 10_000 : false),
  })
  const scan = useMutation({
    mutationFn: () => api.post<PrinterSecurity>(`/security/scan/${printerId}`),
    onSuccess: (data) => {
      client.setQueryData(["security", "printer", printerId], data)
      client.invalidateQueries({ queryKey: ["security", "overview"] })
      if (data.via_collector) toast.info("Prüfauftrag an den Sammler übergeben – Ergebnis in wenigen Sekunden.")
      else toast.success(data.failed ? `${data.failed} Verstoß/Verstöße gefunden.` : "Prüfung abgeschlossen.")
    },
  })
  const data = query.data

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <CardTitle className="flex items-center gap-2 text-base">
            <ShieldCheck className="size-4" /> Sicherheit
          </CardTitle>
          <CardDescription>
            {data?.policy_name ? (
              <>
                Richtlinie <span className="font-medium text-foreground">{data.policy_name}</span> ({SOURCE_LABEL[data.source]})
                {data.checked_at ? ` · geprüft ${formatRelative(data.checked_at)}` : " · noch nicht geprüft"}
              </>
            ) : (
              "Keine Richtlinie zugeordnet."
            )}
          </CardDescription>
        </div>
        {data?.policy_id && (
          <Button size="sm" variant="outline" onClick={() => scan.mutate()} disabled={scan.isPending || data.requested}>
            {(scan.isPending || data.requested) && <Loader2 className="animate-spin" />}
            Jetzt prüfen
          </Button>
        )}
      </CardHeader>
      <CardContent className="grid gap-2">
        {query.isPending && <Skeleton className="h-24" />}
        {data?.via_collector && (
          <p className="text-xs text-muted-foreground">
            {data.requested
              ? "Prüfung beim Sammler angefordert – das Ergebnis folgt in wenigen Sekunden."
              : "Geprüft vom Sammler vor Ort (Ports, HTTPS, TLS, SNMP)."}
          </p>
        )}
        {data && !data.policy_id && (
          <p className="text-sm text-muted-foreground">
            Richtlinien werden unter{" "}
            <Link to="/admin/sicherheitsrichtlinien" className="underline underline-offset-2">
              Sicherheitsrichtlinien
            </Link>{" "}
            angelegt und global, am Standort oder am Drucker zugeordnet.
          </p>
        )}
        {data?.results.map((r) => (
          <div key={r.rule_id} className="flex items-start gap-2 text-sm">
            <StatusIcon status={r.status} />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span>{r.title}</span>
                <SeverityBadge severity={r.severity} />
              </div>
              <div className="text-xs text-muted-foreground">{r.detail}</div>
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  )
}
