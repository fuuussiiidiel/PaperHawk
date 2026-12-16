import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { KeyRound, Loader2, MoreHorizontal, Pencil, Power, ShieldCheck, ShieldOff, Trash2, UserPlus } from "lucide-react"
import { type FormEvent, useState } from "react"
import { toast } from "sonner"

import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { PageHeader } from "@/components/page-header"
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
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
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
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useMe } from "@/hooks/use-auth"
import { api } from "@/lib/api"
import { formatDateTime, initials } from "@/lib/format"
import { useCustomers } from "@/hooks/use-customers"
import { useSelectedCustomer } from "@/lib/customer"
import { isSuperadmin, ROLE_LABEL } from "@/lib/roles"
import type { Role, User } from "@/lib/types"
import { cn } from "@/lib/utils"

type DialogState = { mode: "create" } | { mode: "edit"; user: User } | { mode: "password"; user: User } | null

function useUsers() {
  return useQuery({ queryKey: ["users"], queryFn: () => api.get<User[]>("/users") })
}

function useInvalidateUsers() {
  const client = useQueryClient()
  return () => {
    client.invalidateQueries({ queryKey: ["users"] })
    client.invalidateQueries({ queryKey: ["system"] })
    client.invalidateQueries({ queryKey: ["me"] })
  }
}

export function UsersPage() {
  const { data: me } = useMe()
  const users = useUsers()
  const invalidate = useInvalidateUsers()
  const [dialog, setDialog] = useState<DialogState>(null)
  const [toDelete, setToDelete] = useState<User | null>(null)

  const toggleActive = useMutation({
    mutationFn: (user: User) => api.patch<User>(`/users/${user.id}`, { is_active: !user.is_active }),
    onSuccess: (user) => {
      toast.success(user.is_active ? `${user.username} ist wieder aktiv.` : `${user.username} wurde deaktiviert.`)
      invalidate()
    },
    onError: (error) => toast.error(error.message),
  })

  const resetTwoFactor = useMutation({
    mutationFn: (user: User) => api.post<User>(`/users/${user.id}/2fa/reset`),
    onSuccess: (user) => {
      toast.success(`Zwei-Faktor-Anmeldung von ${user.username} zurückgesetzt.`)
      invalidate()
    },
    onError: (error) => toast.error(error.message),
  })

  const remove = useMutation({
    mutationFn: (user: User) => api.delete<void>(`/users/${user.id}`),
    onSuccess: () => {
      toast.success("Benutzer gelöscht.")
      setToDelete(null)
      invalidate()
    },
    onError: (error) => toast.error(error.message),
  })

  return (
    <>
      <PageHeader
        title="Benutzer"
        description="Wer PaperHawk nutzen darf und für welche Kunden. Oberadmins verwalten alles, Administratoren ihre Kunden, Betrachter sehen nur."
        actions={
          <Button onClick={() => setDialog({ mode: "create" })}>
            <UserPlus /> Benutzer anlegen
          </Button>
        }
      />

      {isSuperadmin(me) && <TwoFactorPolicy />}
      <Card className="py-0">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="pl-4">Name</TableHead>
              <TableHead>Rolle</TableHead>
              <TableHead className="hidden lg:table-cell">Kunden</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="hidden md:table-cell">Letzte Anmeldung</TableHead>
              <TableHead className="w-12" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {users.isPending &&
              Array.from({ length: 3 }).map((_, i) => (
                <TableRow key={i}>
                  <TableCell colSpan={6} className="pl-4">
                    <Skeleton className="h-8 w-full" />
                  </TableCell>
                </TableRow>
              ))}
            {users.data?.map((user) => (
              <TableRow key={user.id} className={user.is_active ? "" : "opacity-60"}>
                <TableCell className="pl-4">
                  <div className="flex items-center gap-3">
                    <Avatar className="size-8">
                      <AvatarFallback className="bg-muted text-xs">
                        {initials(user.display_name || user.username)}
                      </AvatarFallback>
                    </Avatar>
                    <div className="min-w-0">
                      <div className="truncate font-medium">
                        {user.display_name || user.username}
                        {user.id === me?.id && <span className="ml-2 text-xs text-muted-foreground">(Sie)</span>}
                      </div>
                      <div className="truncate text-xs text-muted-foreground">
                        @{user.username}
                        {user.email && ` · ${user.email}`}
                      </div>
                    </div>
                  </div>
                </TableCell>
                <TableCell>
                  <Badge variant={user.role === "viewer" ? "secondary" : "default"}>{ROLE_LABEL[user.role]}</Badge>
                </TableCell>
                <TableCell className="hidden max-w-64 lg:table-cell">
                  <span className="line-clamp-2 text-sm text-muted-foreground">
                    {user.role === "superadmin" || user.all_customers
                      ? "alle Kunden"
                      : user.customers.map((c) => c.name).join(", ") || "–"}
                  </span>
                </TableCell>
                <TableCell>
                  {user.is_active ? (
                    <span className="inline-flex items-center gap-1.5 text-sm">
                      <span className="size-2 rounded-full bg-success" /> aktiv
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 text-sm text-muted-foreground">
                      <span className="size-2 rounded-full bg-muted-foreground/50" /> deaktiviert
                    </span>
                  )}
                  <div
                    className={cn(
                      "text-xs",
                      user.two_factor
                        ? "text-success"
                        : user.two_factor_required
                          ? "text-amber-700 dark:text-warning"
                          : "text-muted-foreground",
                    )}
                  >
                    {user.two_factor ? "2FA aktiv" : user.two_factor_required ? "2FA Pflicht – nicht eingerichtet" : "ohne 2FA"}
                  </div>
                </TableCell>
                <TableCell className="hidden text-sm text-muted-foreground md:table-cell">
                  {formatDateTime(user.last_login_at)}
                </TableCell>
                <TableCell className="pr-4 text-right">
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="ghost" size="icon" aria-label="Aktionen">
                        <MoreHorizontal />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem onClick={() => setDialog({ mode: "edit", user })}>
                        <Pencil /> Bearbeiten
                      </DropdownMenuItem>
                      <DropdownMenuItem onClick={() => setDialog({ mode: "password", user })}>
                        <KeyRound /> Kennwort setzen
                      </DropdownMenuItem>
                      {isSuperadmin(me) && user.two_factor && (
                        <DropdownMenuItem
                          onClick={() =>
                            window.confirm(
                              `Zwei-Faktor-Anmeldung von ${user.username} zurücksetzen (z. B. Handy verloren)? Alle Anmeldungen werden beendet.`,
                            ) && resetTwoFactor.mutate(user)
                          }
                        >
                          <ShieldOff /> 2FA zurücksetzen
                        </DropdownMenuItem>
                      )}
                      {user.id !== me?.id && (
                        <>
                          <DropdownMenuItem onClick={() => toggleActive.mutate(user)}>
                            <Power /> {user.is_active ? "Deaktivieren" : "Aktivieren"}
                          </DropdownMenuItem>
                          <DropdownMenuSeparator />
                          <DropdownMenuItem variant="destructive" onClick={() => setToDelete(user)}>
                            <Trash2 /> Löschen
                          </DropdownMenuItem>
                        </>
                      )}
                    </DropdownMenuContent>
                  </DropdownMenu>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>

      <UserDialog state={dialog} onClose={() => setDialog(null)} isSelf={(u) => u.id === me?.id} />

      <AlertDialog open={!!toDelete} onOpenChange={(open) => !open && setToDelete(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Benutzer löschen?</AlertDialogTitle>
            <AlertDialogDescription>
              {toDelete?.display_name || toDelete?.username} wird endgültig gelöscht und sofort abgemeldet. Wenn der
              Zugang nur vorübergehend gesperrt werden soll, besser deaktivieren.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Abbrechen</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-white hover:bg-destructive/90"
              onClick={(e) => {
                e.preventDefault()
                if (toDelete) remove.mutate(toDelete)
              }}
            >
              {remove.isPending && <Loader2 className="animate-spin" />}
              Löschen
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

function UserDialog({
  state,
  onClose,
  isSelf,
}: {
  state: DialogState
  onClose: () => void
  isSelf: (user: User) => boolean
}) {
  return (
    <Dialog open={!!state} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        {state && <UserForm key={state.mode + ("user" in state ? state.user.id : "")} state={state} onDone={onClose} isSelf={isSelf} />}
      </DialogContent>
    </Dialog>
  )
}

function UserForm({
  state,
  onDone,
  isSelf,
}: {
  state: NonNullable<DialogState>
  onDone: () => void
  isSelf: (user: User) => boolean
}) {
  const invalidate = useInvalidateUsers()
  const { data: me } = useMe()
  const customers = useCustomers()
  const selected = useSelectedCustomer()
  const editable = (customers.data ?? []).filter((c) => c.editable)
  const meSeesAll = isSuperadmin(me) || !!me?.all_customers
  const user = state.mode === "create" ? null : state.user
  const [scope, setScope] = useState({
    all_customers: user?.all_customers ?? false,
    customer_ids:
      user?.customers.map((c) => c.id) ??
      (selected !== null ? [selected] : editable.length === 1 ? [editable[0].id] : []),
  })
  const [form, setForm] = useState({
    username: user?.username ?? "",
    display_name: user?.display_name ?? "",
    email: user?.email ?? "",
    role: (user?.role ?? "viewer") as Role,
    is_active: user?.is_active ?? true,
    password: "",
    confirm: "",
  })
  const [localError, setLocalError] = useState<string | null>(null)
  const self = user ? isSelf(user) : false

  const save = useMutation({
    mutationFn: async () => {
      if (state.mode === "create") {
        return api.post<User>("/users", {
          username: form.username,
          display_name: form.display_name,
          email: form.email || null,
          role: form.role,
          ...scope,
          password: form.password,
        })
      }
      if (state.mode === "password") {
        return api.patch<User>(`/users/${state.user.id}`, { password: form.password })
      }
      return api.patch<User>(`/users/${state.user.id}`, {
        display_name: form.display_name,
        email: form.email || null,
        ...(self ? {} : { role: form.role, is_active: form.is_active, ...scope }),
      })
    },
    onSuccess: (saved) => {
      const text = {
        create: `Benutzer ${saved.username} angelegt.`,
        edit: "Änderungen gespeichert.",
        password: `Kennwort für ${saved.username} gesetzt.`,
      }[state.mode]
      toast.success(text)
      invalidate()
      onDone()
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    setLocalError(null)
    if (state.mode !== "edit" && form.password !== form.confirm) {
      setLocalError("Die Kennwörter stimmen nicht überein.")
      return
    }
    if (state.mode !== "password" && !self && form.role !== "superadmin" && !scope.all_customers && !scope.customer_ids.length) {
      setLocalError("Bitte mindestens einen Kunden zuordnen.")
      return
    }
    save.mutate()
  }

  const update = (key: "username" | "display_name" | "email" | "password" | "confirm") =>
    (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [key]: e.target.value })

  const titles = {
    create: ["Benutzer anlegen", "Der neue Benutzer kann sich sofort mit dem Kennwort anmelden."],
    edit: ["Benutzer bearbeiten", `@${user?.username}`],
    password: ["Kennwort setzen", `Neues Kennwort für @${user?.username}. Bestehende Anmeldungen werden beendet.`],
  }[state.mode]

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{titles[0]}</DialogTitle>
        <DialogDescription>{titles[1]}</DialogDescription>
      </DialogHeader>

      {state.mode === "create" && (
        <FormField
          id="u-username"
          label="Benutzername"
          required
          autoFocus
          autoComplete="off"
          value={form.username}
          onChange={update("username")}
          hint="Buchstaben, Ziffern, Punkt, Bindestrich, Unterstrich."
        />
      )}
      {state.mode !== "password" && (
        <>
          <FormField id="u-name" label="Anzeigename" value={form.display_name} onChange={update("display_name")} />
          <FormField id="u-email" label="E-Mail (optional)" type="email" value={form.email} onChange={update("email")} />
          <div className="grid gap-2">
            <Label>Rolle</Label>
            <Select value={form.role} onValueChange={(role) => setForm({ ...form, role: role as Role })} disabled={self}>
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="viewer">Betrachter – sieht seine Kunden</SelectItem>
                <SelectItem value="admin">Administrator – verwaltet seine Kunden</SelectItem>
                {(isSuperadmin(me) || form.role === "superadmin") && (
                  <SelectItem value="superadmin">Oberadmin – alle Kunden und System</SelectItem>
                )}
              </SelectContent>
            </Select>
            {self && <p className="text-xs text-muted-foreground">Die eigene Rolle kann nicht geändert werden.</p>}
          </div>
          {form.role !== "superadmin" && !self && (
            <div className="grid gap-2">
              <Label>Kunden</Label>
              {meSeesAll && (
                <div className="flex items-center justify-between rounded-md border px-3 py-2">
                  <div>
                    <Label htmlFor="u-all">Alle Kunden</Label>
                    <p className="text-xs text-muted-foreground">auch künftig angelegte</p>
                  </div>
                  <Switch
                    id="u-all"
                    checked={scope.all_customers}
                    onCheckedChange={(v) => setScope({ ...scope, all_customers: v })}
                  />
                </div>
              )}
              {!scope.all_customers && (
                <div className="flex flex-wrap gap-1.5">
                  {editable.map((c) => {
                    const on = scope.customer_ids.includes(c.id)
                    return (
                      <button
                        key={c.id}
                        type="button"
                        aria-pressed={on}
                        onClick={() =>
                          setScope({
                            ...scope,
                            customer_ids: on ? scope.customer_ids.filter((id) => id !== c.id) : [...scope.customer_ids, c.id],
                          })
                        }
                        className={cn(
                          "rounded-full border px-3 py-1 text-sm transition-colors",
                          on ? "border-primary bg-primary/15 text-foreground" : "text-muted-foreground hover:bg-accent",
                        )}
                      >
                        {c.name}
                      </button>
                    )
                  })}
                </div>
              )}
            </div>
          )}
        </>
      )}
      {state.mode === "edit" && !self && (
        <div className="flex items-center justify-between rounded-md border px-3 py-2.5">
          <div>
            <Label htmlFor="u-active">Aktiv</Label>
            <p className="text-xs text-muted-foreground">Deaktivierte Benutzer können sich nicht anmelden.</p>
          </div>
          <Switch id="u-active" checked={form.is_active} onCheckedChange={(v) => setForm({ ...form, is_active: v })} />
        </div>
      )}
      {state.mode !== "edit" && (
        <>
          <FormField
            id="u-password"
            label="Kennwort"
            type="password"
            required
            autoComplete="new-password"
            hint="Mindestens 10 Zeichen."
            value={form.password}
            onChange={update("password")}
          />
          <FormField
            id="u-confirm"
            label="Kennwort wiederholen"
            type="password"
            required
            autoComplete="new-password"
            value={form.confirm}
            onChange={update("confirm")}
          />
        </>
      )}

      <FormError error={localError ?? save.error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          Abbrechen
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" />}
          {state.mode === "create" ? "Anlegen" : "Speichern"}
        </Button>
      </DialogFooter>
    </form>
  )
}

/** Zwei-Faktor-Pflicht je Rolle – nur Oberadmin. Je Kunde: unter System → Kunden. */
function TwoFactorPolicy() {
  const client = useQueryClient()
  const policy = useQuery({ queryKey: ["2fa-policy"], queryFn: () => api.get<{ roles: string[] }>("/auth/2fa/policy") })
  const save = useMutation({
    mutationFn: (roles: string[]) => api.put<{ roles: string[] }>("/auth/2fa/policy", { roles }),
    onSuccess: (data) => {
      client.setQueryData(["2fa-policy"], data)
      client.invalidateQueries({ queryKey: ["users"] })
      client.invalidateQueries({ queryKey: ["me"] })
      toast.success("Zwei-Faktor-Pflicht gespeichert.")
    },
    onError: (e) => toast.error(e.message),
  })
  const roles = policy.data?.roles ?? []
  const toggle = (role: string, on: boolean) =>
    save.mutate(on ? [...roles, role] : roles.filter((r) => r !== role))
  return (
    <Card className="mb-6">
      <CardContent className="grid gap-3 text-sm">
        <div className="flex items-center gap-2 font-medium">
          <ShieldCheck className="size-4" /> Zwei-Faktor-Pflicht
        </div>
        <p className="text-xs text-muted-foreground">
          Wer betroffen ist, muss die Zwei-Faktor-Anmeldung bei der nächsten Anmeldung unter „Mein Konto“ einrichten. Je
          Kunde lässt sich die Pflicht zusätzlich unter System → Kunden einschalten. Nur Oberadmins sehen diese
          Einstellung.
        </p>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          {(["superadmin", "admin", "viewer"] as const).map((role) => (
            <label key={role} className="inline-flex items-center gap-2">
              <Switch
                checked={roles.includes(role)}
                disabled={save.isPending || policy.isPending}
                onCheckedChange={(on) =>
                  (!on ||
                    role !== "superadmin" ||
                    window.confirm(
                      "Pflicht für Oberadmins einschalten? Wer noch keine Zwei-Faktor-Anmeldung hat, muss sie sofort einrichten – auch Sie selbst.",
                    )) &&
                  toggle(role, on)
                }
              />
              {ROLE_LABEL[role]}
            </label>
          ))}
        </div>
      </CardContent>
    </Card>
  )
}
