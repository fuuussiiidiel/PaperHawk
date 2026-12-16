import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Customer } from "@/lib/types"

/** Alle Kunden, die der Angemeldete sehen darf (unabhängig von der Auswahl). */
export function useCustomers() {
  return useQuery({ queryKey: ["customers"], queryFn: () => api.get<Customer[]>("/customers") })
}
