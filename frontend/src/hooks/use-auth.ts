import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, ApiError } from "@/lib/api"
import type { SetupStatus, User } from "@/lib/types"

export function useSetupStatus() {
  return useQuery({
    queryKey: ["setup"],
    queryFn: () => api.get<SetupStatus>("/setup"),
    staleTime: Infinity,
  })
}

export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      try {
        return await api.get<User>("/auth/me")
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null
        throw error
      }
    },
    staleTime: 60_000,
  })
}

export type LoginResult = User | { two_factor: true; challenge: string }

export function useLogin() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: { username: string; password: string }) => api.post<LoginResult>("/auth/login", body),
    onSuccess: (result) => {
      if (!("challenge" in result)) client.setQueryData(["me"], result)
    },
  })
}

/** Zweiter Schritt: Code aus der App oder Wiederherstellungscode. */
export function useSecondFactor() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: { challenge: string; code: string }) => api.post<User>("/auth/login/2fa", body),
    onSuccess: (user) => client.setQueryData(["me"], user),
  })
}

export function useLogout() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => api.post<void>("/auth/logout"),
    onSettled: () => {
      client.clear()
      client.setQueryData(["me"], null)
    },
  })
}
