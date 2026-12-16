import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowUpCircle, Download, FileUp, Loader2, MoreHorizontal, Pencil, Plus, Trash2, X } from "lucide-react"
import { type FormEvent, useRef, useState } from "react"
import { toast } from "sonner"

import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { PageHeader } from "@/components/page-header"
import { FIRMWARE_META } from "@/components/printers/firmware-badge"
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
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { formatBytes, formatDate, formatDateTime } from "@/lib/format"
import type { FirmwareModel, FirmwareStatus, FirmwareTarget } from "@/lib/types"
import { cn } from "@/lib/utils"

function useFirmware() {
  return useQuery({ queryKey: ["firmware"], queryFn: () => api.get<FirmwareModel[]>("/firmware") })
}

function useInvalidate() {
  const client = useQueryClient()
  return () => {
    client.invalidateQueries({ queryKey: ["firmware"] })
    client.invalidateQueries({ queryKey: ["printers"] })
  }
}

const CHIP: Record<FirmwareStatus, string> = {
  current: "border-success/30 bg-success/10 text-success",
  outdated: "border-warning/40 bg-warning/12 text-amber-800 dark:text-warning",
  newer: "border-sky-500/30 bg-sky-500/10 text-sky-700 dark:text-sky-300",
  different: "border-warning/40 bg-warning/12 text-amber-800 dark:text-warning",
  unknown: "border-border bg-muted text-muted-foreground",
  no_reference: "border-border bg-muted text-foreground",
}

function Summary({ rows }: { rows: FirmwareModel[] }) {
  const sum = (key: FirmwareStatus) => rows.reduce((n, r) => n + (r.counts[key] ?? 0), 0)
  const items = [
    { label: "Modelle", value: rows.length },
    { label: "aktuell", value: sum("current"), tone: "text-success" },
    { label: "Update verfügbar", value: sum("outdated"), tone: "text-amber-600 dark:text-warning" },
    { label: "ohne Referenz", value: rows.filter((r) => !r.target && r.printers > 0).length, hint: "Modelle" },
  ]
  return (
    <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
      {items.map((item) => (
        <Card key={item.label} className="gap-0 px-4 py-3">
          <div className={cn("text-2xl font-semibold tabular-nums", item.tone)}>{item.value}</div>
          <div className="text-xs text-muted-foreground">
            {item.label}
            {item.hint && ` (${item.hint})`}
          </div>
        </Card>
      ))}
    </div>
  )
}

export function FirmwarePage() {
  const firmware = useFirmware()
  const invalidate = useInvalidate()
  const [editing, setEditing] = useState<{ row?: FirmwareModel; newModel?: boolean } | null>(null)
  const [deleting, setDeleting] = useState<FirmwareTarget | null>(null)
  const rows = firmware.data ?? []

  const remove = useMutation({
    mutationFn: (target: FirmwareTarget) => api.delete<void>(`/firmware/targets/${target.id}`),
    onSuccess: () => {
      toast.success("Referenz entfernt.")
      setDeleting(null)
      invalidate()
    },
    onError: (e) => toast.error(e.message),
  })

  return (
    <>
      <PageHeader
        title="Firmware"
        description="Neueste vorliegende Version je Modell. PaperHawk zeigt daran, welche Drucker ein Update brauchen."
        actions={
          <Button onClick={() => setEditing({ newModel: true })}>
            <Plus /> Referenz hinzufügen
          </Button>
        }
      />
      {rows.length > 0 && <Summary rows={rows} />}
      <Card className="py-0">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="pl-4">Modell</TableHead>
              <TableHead className="text-right">Drucker</TableHead>
              <TableHead>Installiert</TableHead>
              <TableHead>Neueste Version (Referenz)</TableHead>
              <TableHead className="w-12" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {firmware.isPending && (
              <TableRow>
                <TableCell colSpan={5} className="pl-4">
                  <Skeleton className="h-8 w-full" />
                </TableCell>
              </TableRow>
            )}
            {rows.map((row) => (
              <TableRow key={row.model}>
                <TableCell className="pl-4">
                  <div className="font-medium">{row.model}</div>
                  <div className="text-xs text-muted-foreground">{row.vendor || "–"}</div>
                </TableCell>
                <TableCell className="text-right tabular-nums">{row.printers}</TableCell>
                <TableCell>
                  <div className="flex flex-wrap gap-1.5">
                    {row.installed.length === 0 && <span className="text-xs text-muted-foreground">–</span>}
                    {row.installed.map((v) => (
                      <span
                        key={v.version ?? "?"}
                        title={FIRMWARE_META[v.status].label}
                        className={cn(
                          "inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 font-mono text-xs",
                          CHIP[v.status],
                        )}
                      >
                        {v.status === "outdated" && <ArrowUpCircle className="size-3" />}
                        {v.version ?? "unbekannt"}
                        <span className="font-sans opacity-70">× {v.count}</span>
                      </span>
                    ))}
                  </div>
                </TableCell>
                <TableCell>
                  {row.target ? (
                    <div className="grid gap-0.5">
                      <span className="font-mono text-sm font-medium">{row.target.version}</span>
                      <span className="text-xs text-muted-foreground">
                        {row.target.released_on && `vom ${formatDate(row.target.released_on)} · `}
                        {row.target.file_name ? `Datei ${formatBytes(row.target.file_size)}` : "ohne Datei"}
                      </span>
                    </div>
                  ) : (
                    <Button variant="outline" size="sm" onClick={() => setEditing({ row })}>
                      <Plus /> Festlegen
                    </Button>
                  )}
                </TableCell>
                <TableCell className="pr-4 text-right">
                  {row.target && (
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button variant="ghost" size="icon" aria-label="Aktionen">
                          <MoreHorizontal />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        <DropdownMenuItem onClick={() => setEditing({ row })}>
                          <Pencil /> Bearbeiten
                        </DropdownMenuItem>
                        {row.target.file_name && (
                          <DropdownMenuItem asChild>
                            <a href={`/api/firmware/targets/${row.target.id}/file`} download>
                              <Download /> Datei herunterladen
                            </a>
                          </DropdownMenuItem>
                        )}
                        <DropdownMenuSeparator />
                        <DropdownMenuItem variant="destructive" onClick={() => setDeleting(row.target)}>
                          <Trash2 /> Referenz entfernen
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  )}
                </TableCell>
              </TableRow>
            ))}
            {firmware.isSuccess && rows.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="py-10 text-center text-muted-foreground">
                  Sobald Drucker eingetragen sind, erscheinen ihre Modelle hier.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </Card>

      <Dialog open={!!editing} onOpenChange={(open) => !open && setEditing(null)}>
        <DialogContent className="sm:max-w-lg">
          {editing && (
            <TargetForm
              row={editing.row}
              models={rows.filter((r) => !r.target).map((r) => r.model)}
              onDone={() => setEditing(null)}
            />
          )}
        </DialogContent>
      </Dialog>

      <AlertDialog open={!!deleting} onOpenChange={(open) => !open && setDeleting(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Referenz entfernen?</AlertDialogTitle>
            <AlertDialogDescription>
              Für {deleting?.model} wird keine neueste Version mehr hinterlegt
              {deleting?.file_name ? " und die abgelegte Datei gelöscht" : ""}.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Abbrechen</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-white hover:bg-destructive/90"
              onClick={(e) => {
                e.preventDefault()
                if (deleting) remove.mutate(deleting)
              }}
            >
              Entfernen
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

function TargetForm({ row, models, onDone }: { row?: FirmwareModel; models: string[]; onDone: () => void }) {
  const invalidate = useInvalidate()
  const target = row?.target ?? null
  const installedVersions = (row?.installed ?? []).map((v) => v.version).filter((v): v is string => !!v)
  const [form, setForm] = useState({
    model: row?.model ?? "",
    vendor: target?.vendor || row?.vendor || "",
    version: target?.version ?? "",
    released_on: target?.released_on ?? "",
    compare: target?.compare ?? "natural",
    notes: target?.notes ?? "",
  })
  const [file, setFile] = useState<File | null>(null)
  const [progress, setProgress] = useState<number | null>(null)
  const [removeFile, setRemoveFile] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)

  const save = useMutation({
    mutationFn: async () => {
      const saved = await api.put<FirmwareTarget>("/firmware/targets", {
        ...form,
        released_on: form.released_on || null,
      })
      if (removeFile && saved.file_name && !file) await api.delete(`/firmware/targets/${saved.id}/file`)
      if (file) {
        setProgress(0)
        await api.upload<FirmwareTarget>(`/firmware/targets/${saved.id}/file`, file, setProgress)
      }
      return saved
    },
    onSuccess: (saved) => {
      toast.success(`Referenz für ${saved.model} gespeichert.`)
      invalidate()
      onDone()
    },
    onSettled: () => setProgress(null),
  })

  const set = (key: "model" | "vendor" | "version" | "released_on" | "notes") =>
    (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [key]: e.target.value })

  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate()
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{target ? "Referenz bearbeiten" : "Neueste Firmware festlegen"}</DialogTitle>
        <DialogDescription>
          {row ? `${row.model}.` : "Für ein Modell, das (noch) nicht im Bestand ist."} Drucker mit älterer Firmware werden
          als „Update verfügbar“ markiert.
        </DialogDescription>
      </DialogHeader>
      {!row && (
        <>
          <FormField
            id="fw-model"
            label="Modell (genau wie vom Drucker gemeldet)"
            required
            list="fw-models"
            value={form.model}
            onChange={set("model")}
          />
          <datalist id="fw-models">
            {models.map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
        </>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField
          id="fw-version"
          label="Neueste Version"
          required
          autoFocus={!!row}
          list="fw-versions"
          placeholder="z. B. 20230115"
          value={form.version}
          onChange={set("version")}
        />
        <datalist id="fw-versions">
          {installedVersions.map((v) => (
            <option key={v} value={v} />
          ))}
        </datalist>
        <FormField id="fw-date" label="Veröffentlicht am (optional)" type="date" value={form.released_on} onChange={set("released_on")} />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField id="fw-vendor" label="Hersteller" value={form.vendor} onChange={set("vendor")} />
        <div className="grid gap-2">
          <Label>Versionsvergleich</Label>
          <Select value={form.compare} onValueChange={(v) => setForm({ ...form, compare: v as "natural" | "exact" })}>
            <SelectTrigger className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="natural">älter / neuer erkennen</SelectItem>
              <SelectItem value="exact">nur gleich / ungleich</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>
      <p className="-mt-2 text-xs text-muted-foreground">
        „älter / neuer“ vergleicht Zahlen als Zahlen (1.10 ist neuer als 1.9, 20230115 neuer als 20210408).
      </p>
      <FormField id="fw-notes" label="Notiz (optional)" placeholder="z. B. Sicherheitsupdate, Bezugsquelle" value={form.notes} onChange={set("notes")} />

      <div className="grid gap-2">
        <Label>Firmware-Datei (optional)</Label>
        {target?.file_name && !file && !removeFile ? (
          <div className="flex items-center justify-between gap-2 rounded-md border px-3 py-2 text-sm">
            <div className="min-w-0">
              <div className="truncate font-medium">{target.file_name}</div>
              <div className="text-xs text-muted-foreground">
                {formatBytes(target.file_size)} · hochgeladen {formatDateTime(target.updated_at)} von {target.updated_by}
              </div>
            </div>
            <Button type="button" variant="ghost" size="icon" aria-label="Datei entfernen" onClick={() => setRemoveFile(true)}>
              <X />
            </Button>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => fileInput.current?.click()}
            className="flex items-center gap-3 rounded-md border border-dashed px-3 py-3 text-left text-sm hover:bg-accent"
          >
            <FileUp className="size-5 shrink-0 text-muted-foreground" />
            <span className="min-w-0">
              <span className="block truncate font-medium">{file ? file.name : "Datei auswählen …"}</span>
              <span className="block text-xs text-muted-foreground">
                {file ? formatBytes(file.size) : "z. B. Hersteller-Updater (.exe) zum späteren Herunterladen, max. 2 GB"}
              </span>
            </span>
          </button>
        )}
        <input
          ref={fileInput}
          type="file"
          className="hidden"
          onChange={(e) => {
            setFile(e.target.files?.[0] ?? null)
            setRemoveFile(false)
          }}
        />
        {progress !== null && (
          <div className="h-1.5 overflow-hidden rounded-full bg-muted">
            <div className="h-full bg-primary transition-all" style={{ width: `${progress}%` }} />
          </div>
        )}
      </div>

      <FormError error={save.error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          Abbrechen
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" />}
          {progress !== null ? `Lädt hoch … ${progress} %` : "Speichern"}
        </Button>
      </DialogFooter>
    </form>
  )
}
