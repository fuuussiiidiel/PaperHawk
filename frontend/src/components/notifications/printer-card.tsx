import { Bell, Plus } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { RecipientForm, RecipientsTable, useRecipients } from "@/components/notifications/recipients"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Dialog, DialogContent } from "@/components/ui/dialog"
import { formatDateTime } from "@/lib/format"
import type { Recipient } from "@/lib/types"
import { useNotificationEvents } from "@/pages/admin-notifications"

/** Empfänger nur für diesen Drucker (z. B. Mitarbeiter am Gerät) und die letzten Meldungen. */
export function PrinterNotificationsCard({ printerId }: { printerId: number }) {
  const recipients = useRecipients(printerId)
  const events = useNotificationEvents(printerId)
  const [editing, setEditing] = useState<{ recipient?: Recipient } | null>(null)
  const recent = (events.data ?? []).slice(0, 4)

  return (
    <Card className="gap-0 pb-0">
      <CardHeader className="flex flex-row items-start justify-between gap-3 pb-4">
        <div className="min-w-0 space-y-1">
          <CardTitle className="flex items-center gap-2 text-base">
            <Bell className="size-4" /> Benachrichtigungen
          </CardTitle>
          <CardDescription>
            Zusätzlich zu den Empfängern des Kunden –{" "}
            <Link to="/admin/benachrichtigungen" className="underline underline-offset-2">
              alle Empfänger
            </Link>
          </CardDescription>
        </div>
        <Button size="sm" variant="outline" onClick={() => setEditing({})}>
          <Plus /> Empfänger
        </Button>
      </CardHeader>
      <CardContent className="px-0">
        {recipients.isSuccess && recipients.data.length > 0 ? (
          <RecipientsTable recipients={recipients.data} showScope={false} onEdit={(r) => setEditing({ recipient: r })} />
        ) : (
          <p className="px-6 pb-4 text-sm text-muted-foreground">
            Niemand speziell für diesen Drucker – z. B. die Mitarbeiterin am Gerät eintragen, damit sie weiß, wenn Toner
            knapp wird.
          </p>
        )}
        {recent.length > 0 && (
          <div className="grid gap-1.5 border-t px-6 py-4">
            <div className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Letzte Meldungen</div>
            {recent.map((e) => (
              <div key={e.id} className="flex items-baseline justify-between gap-3 text-sm">
                <span className="min-w-0 truncate">{e.title}</span>
                <span className="shrink-0 text-xs text-muted-foreground">{formatDateTime(e.created_at)}</span>
              </div>
            ))}
          </div>
        )}
      </CardContent>
      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent className="max-h-[92svh] overflow-y-auto sm:max-w-xl">
          {editing && <RecipientForm recipient={editing.recipient} printerId={printerId} onDone={() => setEditing(null)} />}
        </DialogContent>
      </Dialog>
    </Card>
  )
}
