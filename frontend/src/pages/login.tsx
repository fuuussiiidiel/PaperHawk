import { Loader2 } from "lucide-react"
import { type FormEvent, useState } from "react"
import { useNavigate, useSearchParams } from "react-router"

import { AuthShell } from "@/components/auth-shell"
import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { useLogin, useSecondFactor, useSetupStatus } from "@/hooks/use-auth"
import { copyrightLine } from "@/lib/about"

export function LoginPage() {
  const login = useLogin()
  const second = useSecondFactor()
  const [challenge, setChallenge] = useState<string | null>(null)
  const [code, setCode] = useState("")
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const { data: status } = useSetupStatus()
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")

  function done() {
    const next = params.get("next")
    navigate(next && next.startsWith("/") && !next.startsWith("//") ? next : "/", { replace: true })
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    login.mutate(
      { username, password },
      { onSuccess: (r) => ("challenge" in r ? setChallenge(r.challenge) : done()) },
    )
  }

  function submitCode(event: FormEvent) {
    event.preventDefault()
    second.mutate({ challenge: challenge!, code }, { onSuccess: done })
  }

  if (challenge) {
    return (
      <AuthShell footer={status && `PaperHawk ${status.version} · ${copyrightLine()}`}>
        <Card className="shadow-lg">
          <CardHeader>
            <CardTitle className="text-xl">Bestätigungscode</CardTitle>
            <CardDescription>6-stelligen Code aus der Authenticator-App eingeben.</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={submitCode} className="grid gap-4">
              <FormField
                id="code"
                label="Code"
                inputMode="numeric"
                autoComplete="one-time-code"
                required
                autoFocus
                placeholder="123456"
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
              <FormError error={second.error} />
              <Button type="submit" disabled={second.isPending}>
                {second.isPending && <Loader2 className="animate-spin" />}
                Bestätigen
              </Button>
              <p className="text-center text-xs text-muted-foreground">
                Handy nicht zur Hand? Einen der Wiederherstellungscodes eingeben (z. B. ab3d-9xk2).
              </p>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => {
                  setChallenge(null)
                  setCode("")
                }}
              >
                Zurück
              </Button>
            </form>
          </CardContent>
        </Card>
      </AuthShell>
    )
  }

  return (
    <AuthShell footer={status && `PaperHawk ${status.version} · ${copyrightLine()}`}>
      <Card className="shadow-lg">
        <CardHeader>
          <CardTitle className="text-xl">Anmelden</CardTitle>
          <CardDescription>Drucker-Monitoring für Ihre Umgebung.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="grid gap-4">
            <FormField
              id="username"
              label="Benutzername"
              autoComplete="username"
              required
              autoFocus
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
            <FormField
              id="password"
              label="Kennwort"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <FormError error={login.error} />
            <Button type="submit" disabled={login.isPending}>
              {login.isPending && <Loader2 className="animate-spin" />}
              Anmelden
            </Button>
            <p className="text-center text-xs text-muted-foreground">
              Kennwort vergessen? Ein Administrator kann es unter Verwaltung → Benutzer neu setzen.
            </p>
          </form>
        </CardContent>
      </Card>
    </AuthShell>
  )
}
