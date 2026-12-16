import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  ArrowLeft,
  CircleAlert,
  CircleCheck,
  FlaskConical,
  Loader2,
  Lock,
  Pencil,
  Printer,
  Save,
  Trash2,
} from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { Link, useNavigate, useParams } from "react-router"
import { toast } from "sonner"

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { usePrinters } from "@/hooks/use-printers"
import { api } from "@/lib/api"
import { formatValue } from "@/lib/format"
import type { ProfileCheck, ProfileDetail, ProfileMatch } from "@/lib/types"
import { cn } from "@/lib/utils"

// ------------------------------------------------------------------ Editor
function YamlEditor({ value, onChange, readOnly }: { value: string; onChange: (v: string) => void; readOnly: boolean }) {
  const gutter = useRef<HTMLDivElement>(null)
  const lines = value.split("\n").length
  return (
    <div
      className={cn(
        "flex h-[60vh] min-h-96 overflow-hidden rounded-md border font-mono text-[13px] leading-6",
        readOnly ? "bg-muted/40" : "bg-card focus-within:ring-2 focus-within:ring-ring/40",
      )}
    >
      <div
        ref={gutter}
        aria-hidden
        className="w-11 shrink-0 overflow-hidden border-r bg-muted/50 py-3 pr-2 text-right text-muted-foreground/70 select-none"
      >
        {Array.from({ length: lines }, (_, i) => (
          <div key={i}>{i + 1}</div>
        ))}
      </div>
      <textarea
        aria-label="Profil (YAML)"
        spellCheck={false}
        readOnly={readOnly}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onScroll={(e) => {
          if (gutter.current) gutter.current.scrollTop = e.currentTarget.scrollTop
        }}
        onKeyDown={(e) => {
          if (e.key === "Tab" && !readOnly) {
            // Tab fügt zwei Leerzeichen ein (YAML erlaubt keine Tabs)
            e.preventDefault()
            const el = e.currentTarget
            const { selectionStart: start, selectionEnd: end } = el
            const next = `${value.slice(0, start)}  ${value.slice(end)}`
            onChange(next)
            requestAnimationFrame(() => el.setSelectionRange(start + 2, start + 2))
          }
        }}
        className="flex-1 resize-none bg-transparent px-3 py-3 whitespace-pre outline-none"
        wrap="off"
      />
    </div>
  )
}

function MatchList({ title, items, tone }: { title: string; items: ProfileMatch[]; tone?: string }) {
  if (!items.length) return null
  return (
    <div className="grid gap-1.5">
      <div className={cn("text-xs font-medium", tone)}>{title}</div>
      {items.map((m) => (
        <Link
          key={m.id}
          to={`/drucker/${m.id}`}
          className="flex items-center justify-between gap-2 rounded-md border px-2.5 py-1.5 text-sm hover:bg-accent"
        >
          <span className="min-w-0">
            <span className="block truncate font-medium">{m.display_name}</span>
            <span className="block truncate text-xs text-muted-foreground">
              {m.host} · bisher {m.current_profile ?? "–"}
            </span>
          </span>
        </Link>
      ))}
    </div>
  )
}

interface TestResult {
  profile_id: string | null
  reachable: boolean
  errors: string[]
  duration_ms: number | null
  metrics: Record<string, { label: string; value: unknown; unit: string | null; error: string | null }>
  tables: Record<string, Record<string, unknown>[]>
}

// ------------------------------------------------------------------ Seite
export function ProfileEditPage() {
  const params = useParams()
  const isNew = params.id === "neu"
  const id = isNew ? null : decodeURIComponent(params.id ?? "")
  const navigate = useNavigate()
  const client = useQueryClient()
  const printers = usePrinters()

  const detail = useQuery({
    queryKey: ["profiles", id],
    queryFn: () => api.get<ProfileDetail>(`/profiles/${encodeURIComponent(id!)}`),
    enabled: !isNew,
  })
  const template = useQuery({
    queryKey: ["profiles", "template"],
    queryFn: () => api.get<{ yaml: string }>("/profiles/template"),
    enabled: isNew,
  })

  const [text, setText] = useState<string | null>(null)
  const [editing, setEditing] = useState(isNew)
  const [check, setCheck] = useState<ProfileCheck | null>(null)
  const [checking, setChecking] = useState(false)
  const [testPrinter, setTestPrinter] = useState<string>("")
  const [deleting, setDeleting] = useState(false)

  const original = isNew ? template.data?.yaml : detail.data?.yaml
  const value = text ?? original ?? ""
  const dirty = text !== null && text !== original
  const readOnly = !editing

  // laufende Prüfung (verzögert)
  useEffect(() => {
    if (!value) return
    setChecking(true)
    const timer = setTimeout(async () => {
      try {
        setCheck(await api.post<ProfileCheck>("/profiles/check", { yaml: value, original_id: id }))
      } catch (error) {
        setCheck({ ok: false, errors: [(error as Error).message], id: null, name: null, chain: [], matches: [], loses: [] })
      } finally {
        setChecking(false)
      }
    }, 500)
    return () => clearTimeout(timer)
  }, [value, id])

  const save = useMutation({
    mutationFn: () =>
      isNew
        ? api.post<ProfileCheck>("/profiles", { yaml: value })
        : api.put<ProfileCheck>(`/profiles/${encodeURIComponent(id!)}`, { yaml: value }),
    onSuccess: (result) => {
      client.invalidateQueries({ queryKey: ["profiles"] })
      const affected = result.matches
      toast.success(`Profil „${result.name}“ gespeichert.`, {
        description: affected.length ? `${affected.length} Drucker nutzen es ab der nächsten Abfrage.` : undefined,
        action: affected.length
          ? {
              label: "Jetzt abfragen",
              onClick: async () => {
                for (const m of affected) await api.post(`/printers/${m.id}/poll`)
                client.invalidateQueries({ queryKey: ["printers"] })
                toast.success(`${affected.length} Drucker neu abgefragt.`)
              },
            }
          : undefined,
      })
      setText(null)
      setEditing(false)
      if (result.id && result.id !== id) navigate(`/admin/profile/${encodeURIComponent(result.id)}`, { replace: true })
      else client.invalidateQueries({ queryKey: ["profiles", id] })
    },
  })

  const remove = useMutation({
    mutationFn: () => api.delete<void>(`/profiles/${encodeURIComponent(id!)}`),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["profiles"] })
      toast.success(detail.data?.overrides_builtin ? "Anpassung verworfen – das mitgelieferte Profil gilt wieder." : "Profil gelöscht.")
      navigate("/admin/profile")
    },
    onError: (e) => toast.error(e.message),
  })

  const test = useMutation({
    mutationFn: () =>
      api.post<TestResult>("/profiles/test", { yaml: value, original_id: id, printer_id: Number(testPrinter) }),
  })

  if ((!isNew && detail.isPending) || (isNew && template.isPending)) return <Skeleton className="h-[70vh]" />
  if (!isNew && detail.isError) {
    return (
      <div className="py-20 text-center text-muted-foreground">
        Profil nicht gefunden.{" "}
        <Link className="underline" to="/admin/profile">
          Zur Übersicht
        </Link>
      </div>
    )
  }

  const d = detail.data
  const title = isNew ? "Neues Profil" : (check?.name ?? id)

  return (
    <>
      <Link to="/admin/profile" className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" /> Alle Profile
      </Link>
      <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-2xl font-semibold tracking-tight">{title}</h2>
            {d?.origin === "builtin" && (
              <Badge variant="secondary" className="gap-1">
                <Lock className="size-3" /> mitgeliefert
              </Badge>
            )}
            {d?.overrides_builtin && (
              <Badge variant="outline" className="border-primary/50 text-primary">
                angepasst
              </Badge>
            )}
            {dirty && <Badge variant="outline">ungespeichert</Badge>}
          </div>
          {!isNew && <p className="font-mono text-xs text-muted-foreground">{id}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          {readOnly ? (
            <Button onClick={() => setEditing(true)}>
              <Pencil /> {d?.origin === "builtin" ? "Anpassen" : "Bearbeiten"}
            </Button>
          ) : (
            <>
              {!isNew && (
                <Button
                  variant="outline"
                  onClick={() => {
                    setText(null)
                    setEditing(false)
                  }}
                >
                  Abbrechen
                </Button>
              )}
              <Button onClick={() => save.mutate()} disabled={save.isPending || checking || !check?.ok}>
                {save.isPending ? <Loader2 className="animate-spin" /> : <Save />}
                {isNew ? "Anlegen" : "Speichern"}
              </Button>
            </>
          )}
          {d?.origin === "custom" && (
            <Button variant="outline" className="text-destructive hover:text-destructive" onClick={() => setDeleting(true)}>
              <Trash2 /> {d.overrides_builtin ? "Anpassung verwerfen" : "Löschen"}
            </Button>
          )}
        </div>
      </div>

      {editing && d?.origin === "builtin" && (
        <p className="mb-3 rounded-md border border-primary/30 bg-primary/10 px-3 py-2 text-sm">
          Beim Speichern entsteht eine eigene Kopie mit derselben id, die das mitgelieferte Profil ersetzt. „Anpassung
          verwerfen“ stellt das Original wieder her.
        </p>
      )}
      {save.error && (
        <p className="mb-3 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {save.error.message}
        </p>
      )}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
        <YamlEditor value={value} onChange={setText} readOnly={readOnly} />

        <div className="grid min-w-0 content-start gap-4 [&>*]:min-w-0">
          <Card className="gap-3">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                {checking ? (
                  <Loader2 className="size-4 animate-spin text-muted-foreground" />
                ) : check?.ok ? (
                  <CircleCheck className="size-4 text-success" />
                ) : (
                  <CircleAlert className="size-4 text-destructive" />
                )}
                Prüfung
              </CardTitle>
            </CardHeader>
            <CardContent className="grid gap-3 text-sm [&>*]:min-w-0">
              {check?.ok && (
                <div>
                  <div className="mb-1 text-xs text-muted-foreground">Vererbung</div>
                  <div className="flex flex-wrap items-center gap-1 font-mono text-xs">
                    {check.chain.map((c, i) => (
                      <span key={c} className="inline-flex items-center gap-1">
                        {i > 0 && <span className="text-muted-foreground">→</span>}
                        <Badge variant="outline">{c}</Badge>
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {check && !check.ok && (
                <ul className="grid gap-1.5">
                  {check.errors.flatMap((e) => e.split("; ")).map((e) => (
                    <li key={e} className="rounded bg-destructive/10 px-2 py-1 font-mono text-xs break-words text-destructive">
                      {e}
                    </li>
                  ))}
                </ul>
              )}
              {check?.ok && (
                <>
                  <MatchList title={`Passende Drucker (${check.matches.length})`} items={check.matches} />
                  <MatchList
                    title="Diese Drucker verlieren das Profil"
                    items={check.loses}
                    tone="text-amber-700 dark:text-warning"
                  />
                  {check.matches.length === 0 && check.loses.length === 0 && (
                    <p className="text-xs text-muted-foreground">Kein eingetragener Drucker passt auf dieses Profil.</p>
                  )}
                </>
              )}
            </CardContent>
          </Card>

          <Card className="gap-3">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <FlaskConical className="size-4 text-muted-foreground" /> Testabfrage
              </CardTitle>
              <CardDescription>Fragt einen Drucker mit diesem Stand ab – ohne zu speichern, nur lesend.</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3 [&>*]:min-w-0">
              <div className="flex gap-2">
                <Select value={testPrinter} onValueChange={setTestPrinter}>
                  <SelectTrigger className="w-full min-w-0 flex-1 overflow-hidden [&>span]:truncate">
                    <SelectValue placeholder="Drucker wählen …" />
                  </SelectTrigger>
                  <SelectContent>
                    {(printers.data ?? []).map((p) => (
                      <SelectItem key={p.id} value={String(p.id)}>
                        {p.display_name} ({p.host})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Button variant="outline" disabled={!testPrinter || !check?.ok || test.isPending} onClick={() => test.mutate()}>
                  {test.isPending ? <Loader2 className="animate-spin" /> : <Printer />} Abfragen
                </Button>
              </div>
              {test.error && <p className="text-sm text-destructive">{test.error.message}</p>}
              {test.data && (
                <div className="grid gap-2 text-sm">
                  <div className="text-xs text-muted-foreground">
                    {test.data.reachable ? `Antwort in ${test.data.duration_ms} ms` : "Drucker antwortet nicht"}
                  </div>
                  {test.data.errors.map((e) => (
                    <div key={e} className="text-xs text-amber-700 dark:text-warning">
                      {e}
                    </div>
                  ))}
                  <dl className="max-h-96 divide-y overflow-auto rounded-md border">
                    {Object.entries(test.data.metrics)
                      .filter(([key]) => key !== "overall_state")
                      .map(([key, m]) => (
                        <div key={key} className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-2 px-2.5 py-1.5 text-xs">
                          <dt className="truncate text-muted-foreground" title={key}>
                            {m.label}
                          </dt>
                          <dd className={cn("break-words", m.error && "text-destructive", m.value == null && "text-muted-foreground")}>
                            {m.error ? m.error : formatValue(m.value, m.unit)}
                          </dd>
                        </div>
                      ))}
                  </dl>
                  {Object.entries(test.data.tables).map(([name, rows]) => (
                    <div key={name} className="text-xs text-muted-foreground">
                      Tabelle <span className="font-mono">{name}</span>: {rows.length} Zeile(n)
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      <AlertDialog open={deleting} onOpenChange={setDeleting}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{d?.overrides_builtin ? "Anpassung verwerfen?" : "Profil löschen?"}</AlertDialogTitle>
            <AlertDialogDescription>
              {d?.overrides_builtin
                ? "Die eigene Kopie wird gelöscht, danach gilt wieder das mitgelieferte Profil."
                : "Die Datei wird gelöscht. Drucker, die dieses Profil nutzen, bekommen bei der nächsten Abfrage ein anderes passendes Profil."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Abbrechen</AlertDialogCancel>
            <AlertDialogAction className="bg-destructive text-white hover:bg-destructive/90" onClick={() => remove.mutate()}>
              {d?.overrides_builtin ? "Verwerfen" : "Löschen"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
