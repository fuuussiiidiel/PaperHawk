// Gewählter Kunde (Mandant) – gilt für alle Seiten und wird jeder API-Anfrage mitgegeben.
// Das schränkt nur die Anzeige ein; welche Kunden jemand sehen darf, entscheidet der Server.
import { useSyncExternalStore } from "react"

const STORAGE_KEY = "paperhawk.kunde"
let selected: number | null = read()
const listeners = new Set<() => void>()

function read(): number | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw && /^\d+$/.test(raw) ? Number(raw) : null
  } catch {
    return null
  }
}

export function getSelectedCustomer(): number | null {
  return selected
}

export function setSelectedCustomer(id: number | null) {
  if (id === selected) return
  selected = id
  try {
    if (id === null) localStorage.removeItem(STORAGE_KEY)
    else localStorage.setItem(STORAGE_KEY, String(id))
  } catch {
    /* ohne Speicher geht es auch */
  }
  listeners.forEach((l) => l())
}

export function useSelectedCustomer(): number | null {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => selected,
  )
}

/** Query-Parameter für Links (z. B. CSV-Download), die keine Kopfzeilen mitsenden können. */
export function customerParam(): string {
  return selected === null ? "" : `customer=${selected}`
}
