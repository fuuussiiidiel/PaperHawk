import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Collector } from "@/lib/types"

/** Sammler, die der Angemeldete sehen darf (Administratoren: zur Auswahl des Abfragewegs). */
export function useCollectors(enabled = true) {
  return useQuery({
    queryKey: ["collectors"],
    queryFn: () => api.get<Collector[]>("/collectors"),
    enabled,
    refetchInterval: 30_000,
  })
}
