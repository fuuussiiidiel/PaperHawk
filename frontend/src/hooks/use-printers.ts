import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { PrinterDetail, PrinterSummary } from "@/lib/types"

const REFRESH_MS = 30_000

export function usePrinters() {
  return useQuery({
    queryKey: ["printers"],
    queryFn: () => api.get<PrinterSummary[]>("/printers"),
    refetchInterval: REFRESH_MS,
  })
}

export function usePrinter(id: number) {
  return useQuery({
    queryKey: ["printers", id],
    queryFn: () => api.get<PrinterDetail>(`/printers/${id}`),
    refetchInterval: REFRESH_MS,
  })
}

function useStore() {
  const client = useQueryClient()
  return (printer: PrinterDetail) => {
    client.setQueryData(["printers", printer.id], printer)
    client.invalidateQueries({ queryKey: ["printers"], exact: true })
  }
}

export function usePollPrinter() {
  const store = useStore()
  return useMutation({
    mutationFn: (id: number) => api.post<PrinterDetail>(`/printers/${id}/poll`),
    onSuccess: store,
  })
}

export function useSavePrinter() {
  const store = useStore()
  return useMutation({
    mutationFn: ({ id, body }: { id?: number; body: Record<string, unknown> }) =>
      id ? api.patch<PrinterDetail>(`/printers/${id}`, body) : api.post<PrinterDetail>("/printers", body),
    onSuccess: store,
  })
}

export function useDeletePrinter() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.delete<void>(`/printers/${id}`),
    onSuccess: (_, id) => {
      client.removeQueries({ queryKey: ["printers", id] })
      client.invalidateQueries({ queryKey: ["printers"], exact: true })
    },
  })
}

export interface HistoryPoint {
  taken_at: string
  state: string
  page_count: number | null
  page_count_mono: number | null
  page_count_color: number | null
  supplies: { description: string | null; color: string | null; percent: number | null }[] | null
}

export interface History {
  start: string
  end: string
  total: number
  points: HistoryPoint[]
}

export function usePrinterHistory(id: number, start: Date, end: Date) {
  return useQuery({
    queryKey: ["printers", id, "history", start.toISOString(), end.toISOString()],
    queryFn: () =>
      api.get<History>(
        `/printers/${id}/history?start=${encodeURIComponent(start.toISOString())}&end=${encodeURIComponent(end.toISOString())}`,
      ),
    placeholderData: (previous) => previous,
  })
}
