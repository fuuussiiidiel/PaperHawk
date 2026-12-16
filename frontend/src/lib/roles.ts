import type { Role, User } from "@/lib/types"

export const ROLE_LABEL: Record<Role, string> = {
  superadmin: "Oberadmin",
  admin: "Administrator",
  viewer: "Betrachter",
}

/** Darf verwalten (eigene Kunden bzw. als Oberadmin alles). */
export function isAdmin(user: User | null | undefined): boolean {
  return user?.role === "admin" || user?.role === "superadmin"
}

/** Oberadmin: alle Kunden und gemeinsame Daten (Profile, Firmware, Einstellungen). */
export function isSuperadmin(user: User | null | undefined): boolean {
  return user?.role === "superadmin"
}
