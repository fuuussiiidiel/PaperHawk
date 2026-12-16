import { Navigate, Outlet, useLocation } from "react-router"

import { FullPageSpinner } from "@/components/full-page-spinner"
import { useMe, useSetupStatus } from "@/hooks/use-auth"
import { isAdmin, isSuperadmin } from "@/lib/roles"

/** Nur für angemeldete Benutzer; leitet sonst zur Einrichtung bzw. Anmeldung. */
export function RequireAuth() {
  const setup = useSetupStatus()
  const me = useMe()
  const location = useLocation()

  if (setup.isPending || me.isPending) return <FullPageSpinner />
  if (setup.data?.needs_setup) return <Navigate to="/setup" replace />
  if (!me.data) {
    const next = location.pathname !== "/" ? `?next=${encodeURIComponent(location.pathname)}` : ""
    return <Navigate to={`/login${next}`} replace />
  }
  // Zwei-Faktor ist Pflicht, aber noch nicht eingerichtet: nur „Mein Konto“
  if (me.data.two_factor_required && !me.data.two_factor && location.pathname !== "/konto") {
    return <Navigate to="/konto?2fa=pflicht" replace />
  }
  return <Outlet />
}

/** Anmelde- und Einrichtungsseite: wer schon angemeldet ist, landet im Dashboard. */
export function RequireGuest() {
  const setup = useSetupStatus()
  const me = useMe()
  const location = useLocation()

  if (setup.isPending || me.isPending) return <FullPageSpinner />
  if (setup.data?.needs_setup && location.pathname !== "/setup") return <Navigate to="/setup" replace />
  if (!setup.data?.needs_setup && location.pathname === "/setup") return <Navigate to="/" replace />
  if (me.data) return <Navigate to="/" replace />
  return <Outlet />
}

export function RequireAdmin() {
  const me = useMe()
  if (!isAdmin(me.data)) return <Navigate to="/" replace />
  return <Outlet />
}

/** Gemeinsame Daten (Kunden, Profile, Firmware-Katalog, Einstellungen): nur Oberadmins. */
export function RequireSuperadmin() {
  const me = useMe()
  if (!isSuperadmin(me.data)) return <Navigate to="/" replace />
  return <Outlet />
}
