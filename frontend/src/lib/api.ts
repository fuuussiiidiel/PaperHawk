// Schlanker Wrapper um fetch: JSON, Fehlertexte vom Backend, CSRF-Header für ändernde Aufrufe.
import { getSelectedCustomer } from "@/lib/customer"

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" }
  if (method !== "GET") headers["X-PaperHawk-Request"] = "1"
  if (body !== undefined) headers["Content-Type"] = "application/json"
  const customer = getSelectedCustomer()
  if (customer !== null) headers["X-PaperHawk-Customer"] = String(customer)

  const response = await fetch(`/api${path}`, {
    method,
    headers,
    credentials: "same-origin",
    body: body === undefined ? undefined : JSON.stringify(body),
  })

  if (response.status === 204) return undefined as T
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    throw new ApiError(response.status, errorMessage(data) ?? `Fehler ${response.status}`)
  }
  return data as T
}

function errorMessage(data: unknown): string | null {
  if (!data || typeof data !== "object" || !("detail" in data)) return null
  const detail = (data as { detail: unknown }).detail
  if (typeof detail === "string") return detail
  if (Array.isArray(detail)) {
    // Validierungsfehler von FastAPI/pydantic
    return detail
      .map((d) => {
        const field = Array.isArray(d?.loc) ? d.loc[d.loc.length - 1] : ""
        return FIELD_NAMES[field] ? `${FIELD_NAMES[field]}: ${translate(d?.msg, field)}` : translate(d?.msg, field)
      })
      .join(" · ")
  }
  return null
}

const FIELD_NAMES: Record<string, string> = {
  username: "Benutzername",
  password: "Kennwort",
  email: "E-Mail",
  display_name: "Name",
  host: "Adresse",
  name: "Anzeigename",
  location: "Standort",
  version: "Version",
  model: "Modell",
}

function translate(msg: unknown, field?: string): string {
  const text = String(msg ?? "")
  if (text.includes("should match pattern"))
    return field === "email"
      ? "keine gültige E-Mail-Adresse"
      : field === "host"
        ? "keine gültige IP-Adresse oder kein gültiger Hostname"
        : "ungültiges Format (Buchstaben, Ziffern, . _ -)"
  if (text.includes("valid email")) return "keine gültige E-Mail-Adresse"
  if (text.includes("Field required")) return "Pflichtfeld"
  if (text.includes("Extra inputs are not permitted")) return "unerwartetes Feld"
  if (text.includes("at most")) return "zu lang"
  return text
}

/** Datei hochladen mit Fortschritt (fetch kann keinen Upload-Fortschritt melden). */
function upload<T>(path: string, file: File, onProgress?: (percent: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open("POST", `/api${path}`)
    xhr.setRequestHeader("X-PaperHawk-Request", "1")
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(Math.round((e.loaded / e.total) * 100))
    xhr.onload = () => {
      const data = (() => {
        try {
          return JSON.parse(xhr.responseText)
        } catch {
          return null
        }
      })()
      if (xhr.status >= 200 && xhr.status < 300) resolve(data as T)
      else reject(new ApiError(xhr.status, errorMessage(data) ?? `Fehler ${xhr.status}`))
    }
    xhr.onerror = () => reject(new ApiError(0, "Netzwerkfehler beim Hochladen."))
    const form = new FormData()
    form.append("file", file)
    xhr.send(form)
  })
}

export const api = {
  upload,
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  delete: <T>(path: string) => request<T>("DELETE", path),
}
