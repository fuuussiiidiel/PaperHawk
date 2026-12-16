import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Site } from "@/lib/types"

export function useSites() {
  return useQuery({ queryKey: ["sites"], queryFn: () => api.get<Site[]>("/sites") })
}
