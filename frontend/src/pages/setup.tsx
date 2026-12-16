import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Loader2, ShieldCheck } from "lucide-react"
import { type FormEvent, useState } from "react"
import { useNavigate } from "react-router"

import { AuthShell } from "@/components/auth-shell"
import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { useSetupStatus } from "@/hooks/use-auth"
import { copyrightLine } from "@/lib/about"
import { api } from "@/lib/api"
import type { User } from "@/lib/types"

export function SetupPage() {
  const client = useQueryClient()
  const navigate = useNavigate()
  const { data: status } = useSetupStatus()
  const [form, setForm] = useState({ username: "", display_name: "", password: "", confirm: "" })
  const [localError, setLocalError] = useState<string | null>(null)

  const setup = useMutation({
    mutationFn: () =>
      api.post<User>("/setup", {
        username: form.username,
        display_name: form.display_name,
        password: form.password,
      }),
    onSuccess: (user) => {
      client.setQueryData(["setup"], { needs_setup: false, version: status?.version ?? "" })
      client.setQueryData(["me"], user)
      navigate("/", { replace: true })
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    setLocalError(null)
    if (form.password !== form.confirm) {
      setLocalError("Die Kennwörter stimmen nicht überein.")
      return
    }
    setup.mutate()
  }

  const update = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm({ ...form, [key]: e.target.value })

  return (
    <AuthShell footer={status && `PaperHawk ${status.version} · ${copyrightLine()}`}>
      <Card className="shadow-lg">
        <CardHeader>
          <div className="mb-2 flex size-10 items-center justify-center rounded-lg bg-primary/15 text-primary">
            <ShieldCheck className="size-5" />
          </div>
          <CardTitle className="text-xl">Willkommen bei PaperHawk</CardTitle>
          <CardDescription>Legen Sie das erste Administratorkonto an.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="grid gap-4">
            <FormField
              id="username"
              label="Benutzername"
              autoComplete="username"
              required
              autoFocus
              value={form.username}
              onChange={update("username")}
            />
            <FormField
              id="display_name"
              label="Anzeigename"
              placeholder="z. B. Max Mustermann"
              value={form.display_name}
              onChange={update("display_name")}
            />
            <FormField
              id="password"
              label="Kennwort"
              type="password"
              autoComplete="new-password"
              required
              hint="Mindestens 10 Zeichen."
              value={form.password}
              onChange={update("password")}
            />
            <FormField
              id="confirm"
              label="Kennwort wiederholen"
              type="password"
              autoComplete="new-password"
              required
              value={form.confirm}
              onChange={update("confirm")}
            />
            <FormError error={localError ?? setup.error} />
            <Button type="submit" disabled={setup.isPending}>
              {setup.isPending && <Loader2 className="animate-spin" />}
              Konto anlegen
            </Button>
          </form>
        </CardContent>
      </Card>
    </AuthShell>
  )
}
