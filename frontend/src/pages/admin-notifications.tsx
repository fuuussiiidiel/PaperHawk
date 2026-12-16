import { useQuery } from "@tanstack/react-query"
import { CircleAlert, MailCheck, Plus } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { RecipientForm, RecipientsTable, useRecipients } from "@/components/notifications/recipients"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Dialog, DialogContent } from "@/components/ui/dialog"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useMe } from "@/hooks/use-auth"
import { api } from "@/lib/api"
import { formatDateTime } from "@/lib/format"
import { isSuperadmin } from "@/lib/roles"
import type { NotificationEvent, Recipient } from "@/lib/types"
import { cn } from "@/lib/utils"

const DELIVERY = {
  sent: { label: "versendet", className: "text-success" },
  pending: { label: "wartet", className: "text-amber-700 dark:text-warning" },
  failed: { label: "fehlgeschlagen", className: "text-destructive" },
  skipped: { label: "nicht versendet", className: "text-muted-foreground" },
} as const

export function useNotificationEvents(printerId?: number) {
  return useQuery({
    queryKey: ["notifications", "events", printerId ?? "alle"],
    queryFn: () =>
      api.get<NotificationEvent[]>(`/notifications/events?limit=150${printerId ? `&printer_id=${printerId}` : ""}`),
    refetchInterval: 30_000,
  })
}

export function NotificationsPage() {
  const { data: me } = useMe()
  const recipients = useRecipients()
  const events = useNotificationEvents()
  const status = useQuery({
    queryKey: ["notifications", "status"],
    queryFn: () => api.get<{ ready: boolean; last_error: string | null }>("/notifications/status"),
  })
  const [editing, setEditing] = useState<{ recipient?: Recipient } | null>(null)

  return (
    <>
      <PageHeader
        title="Benachrichtigungen"
        description="Wer per E-Mail erfährt, wenn Toner knapp wird, ein Drucker eine Störung hat oder nicht erreichbar ist."
        actions={
          <Button onClick={() => setEditing({})}>
            <Plus /> Empfänger hinzufügen
          </Button>
        }
      />

      {status.data && !status.data.ready && (
        <div className="mb-4 flex items-start gap-2 rounded-md border border-warning/40 bg-warning/12 px-3 py-2 text-sm text-amber-800 dark:text-warning">
          <CircleAlert className="mt-0.5 size-4 shrink-0" />
          <span>
            Der E-Mail-Versand ist noch nicht eingerichtet – Meldungen werden nur protokolliert.{" "}
            {isSuperadmin(me) ? (
              <Link to="/admin/einstellungen#mail" className="font-medium underline underline-offset-2">
                Smarthost einrichten
              </Link>
            ) : (
              "Bitte den Betreiber (Oberadmin) ansprechen."
            )}
          </span>
        </div>
      )}
      {status.data?.ready && status.data.last_error && (
        <div className="mb-4 flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <CircleAlert className="mt-0.5 size-4 shrink-0" />
          <span>Letzter Versand fehlgeschlagen: {status.data.last_error} Es wird automatisch erneut versucht.</span>
        </div>
      )}

      <div className="grid gap-6">
        <Card className="gap-0 pb-0">
          <CardHeader className="pb-4">
            <CardTitle className="text-base">Empfänger</CardTitle>
            <CardDescription>
              Für alle Kunden, je Kunde oder je Drucker – z. B. die Mitarbeiterin am Gerät, damit sie weiß, dass neuer
              Toner unterwegs ist.
            </CardDescription>
          </CardHeader>
          <CardContent className="px-0">
            {recipients.isPending && <Skeleton className="mx-6 mb-6 h-16" />}
            {recipients.isSuccess && recipients.data.length === 0 && (
              <p className="px-6 pb-6 text-sm text-muted-foreground">Noch keine Empfänger.</p>
            )}
            {recipients.isSuccess && recipients.data.length > 0 && (
              <RecipientsTable recipients={recipients.data} onEdit={(r) => setEditing({ recipient: r })} />
            )}
          </CardContent>
        </Card>

        <Card className="gap-0 pb-0">
          <CardHeader className="pb-4">
            <CardTitle className="flex items-center gap-2 text-base">
              <MailCheck className="size-4" /> Protokoll
            </CardTitle>
            <CardDescription>Die letzten Meldungen und an wen sie gegangen sind.</CardDescription>
          </CardHeader>
          <CardContent className="px-0">
            <EventsTable events={events.data} pending={events.isPending} />
          </CardContent>
        </Card>
      </div>

      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent className="max-h-[92svh] overflow-y-auto sm:max-w-xl">
          {editing && <RecipientForm recipient={editing.recipient} onDone={() => setEditing(null)} />}
        </DialogContent>
      </Dialog>
    </>
  )
}

export function EventsTable({ events, pending, compact = false }: { events?: NotificationEvent[]; pending?: boolean; compact?: boolean }) {
  if (pending) return <Skeleton className="mx-6 mb-6 h-16" />
  if (!events?.length) return <p className="px-6 pb-6 text-sm text-muted-foreground">Noch keine Meldungen.</p>
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="pl-4">Zeit</TableHead>
          <TableHead>Meldung</TableHead>
          {!compact && <TableHead>Drucker</TableHead>}
          <TableHead className="pr-4">Zustellung</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {events.map((e) => (
          <TableRow key={e.id}>
            <TableCell className="pl-4 align-top text-xs text-muted-foreground">{formatDateTime(e.created_at)}</TableCell>
            <TableCell className="align-top whitespace-normal">
              <div className="font-medium">{e.title}</div>
              {e.detail && <div className="text-xs text-muted-foreground">{e.detail}</div>}
            </TableCell>
            {!compact && (
              <TableCell className="max-w-72 align-top whitespace-normal">
                {e.printer_id ? (
                  <Link to={`/drucker/${e.printer_id}`} className="hover:underline">
                    {e.printer_label}
                  </Link>
                ) : (
                  e.printer_label
                )}
                {e.customer_name && <div className="text-xs text-muted-foreground">{e.customer_name}</div>}
              </TableCell>
            )}
            <TableCell className="pr-4 align-top text-xs whitespace-normal">
              {e.deliveries.length === 0 && <span className="text-muted-foreground">kein Empfänger</span>}
              {e.deliveries.map((d, i) => (
                <div key={i} title={d.error || undefined}>
                  <span className={cn("font-medium", DELIVERY[d.status].className)}>{DELIVERY[d.status].label}</span>{" "}
                  <span className="text-muted-foreground">{d.email}</span>
                  {d.status === "pending" && d.attempts > 0 && (
                    <span className="text-muted-foreground"> · Versuch {d.attempts + 1}</span>
                  )}
                </div>
              ))}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
