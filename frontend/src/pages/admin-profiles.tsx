import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CircleAlert, FilePlus2, Lock, RefreshCw } from "lucide-react"
import { useNavigate } from "react-router"
import { toast } from "sonner"

import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import type { ProfileList } from "@/lib/types"

export function ProfilesPage() {
  const navigate = useNavigate()
  const client = useQueryClient()
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: () => api.get<ProfileList>("/profiles") })
  const reload = useMutation({
    mutationFn: () => api.post<ProfileList>("/profiles/reload"),
    onSuccess: (data) => {
      client.setQueryData(["profiles"], data)
      toast.success("Profile neu geladen.")
    },
    onError: (e) => toast.error(e.message),
  })
  const data = profiles.data

  return (
    <>
      <PageHeader
        title="Profile"
        description="Wie PaperHawk Drucker erkennt und ausliest. Eigene Profile ergänzen oder überschreiben die mitgelieferten."
        actions={
          <>
            <Button variant="outline" onClick={() => reload.mutate()} disabled={reload.isPending}>
              <RefreshCw className={reload.isPending ? "animate-spin" : ""} /> Neu laden
            </Button>
            <Button onClick={() => navigate("/admin/profile/neu")}>
              <FilePlus2 /> Neues Profil
            </Button>
          </>
        }
      />

      {data && data.errors.length > 0 && (
        <Card className="mb-6 gap-2 border-destructive/40 px-4 py-3">
          <div className="flex items-center gap-2 text-sm font-medium text-destructive">
            <CircleAlert className="size-4" /> {data.errors.length} Profil(e) fehlerhaft – werden ignoriert
          </div>
          {data.errors.map((e) => (
            <div key={e.source + e.message} className="rounded bg-muted px-2 py-1 font-mono text-xs break-all">
              {e.source.split("/").slice(-2).join("/")}: {e.message}
            </div>
          ))}
        </Card>
      )}

      <Card className="py-0">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="pl-4">Profil</TableHead>
              <TableHead>erbt von</TableHead>
              <TableHead className="hidden lg:table-cell">Erkennung</TableHead>
              <TableHead className="text-right">Priorität</TableHead>
              <TableHead className="text-right">Drucker</TableHead>
              <TableHead className="pr-4">Herkunft</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {profiles.isPending && (
              <TableRow>
                <TableCell colSpan={6} className="pl-4">
                  <Skeleton className="h-8 w-full" />
                </TableCell>
              </TableRow>
            )}
            {data?.profiles.map((p) => (
              <TableRow
                key={p.id}
                className={`cursor-pointer ${p.enabled ? "" : "opacity-55"}`}
                onClick={() => navigate(`/admin/profile/${encodeURIComponent(p.id)}`)}
              >
                <TableCell className="pl-4">
                  <div className="font-medium">
                    {p.name}
                    {!p.enabled && <span className="ml-2 text-xs font-normal text-muted-foreground">(deaktiviert)</span>}
                  </div>
                  <div className="font-mono text-xs text-muted-foreground">{p.id}</div>
                </TableCell>
                <TableCell className="font-mono text-xs">{p.extends ?? "–"}</TableCell>
                <TableCell className="hidden max-w-sm lg:table-cell">
                  <div className="truncate text-xs text-muted-foreground" title={p.detect.join(", ")}>
                    {p.fallback && p.detect.length === 0 ? "Rückfall für alle Drucker" : p.detect.join(", ") || "–"}
                  </div>
                </TableCell>
                <TableCell className="text-right tabular-nums">{p.priority}</TableCell>
                <TableCell className="text-right tabular-nums">{p.printers}</TableCell>
                <TableCell className="pr-4">
                  {p.origin === "builtin" ? (
                    <Badge variant="secondary" className="gap-1">
                      <Lock className="size-3" /> mitgeliefert
                    </Badge>
                  ) : p.overrides_builtin ? (
                    <Badge variant="outline" className="border-primary/50 text-primary">
                      angepasst
                    </Badge>
                  ) : (
                    <Badge>eigenes</Badge>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>
      {data && (
        <p className="mt-3 text-xs text-muted-foreground">
          Eigene Profile liegen als YAML-Dateien in <span className="font-mono">{data.custom_dir}</span>. Nach Änderungen
          per Datei: „Neu laden“.
        </p>
      )}
    </>
  )
}
