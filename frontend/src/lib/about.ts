// Angaben für Impressum/Über-Seite und Fußzeilen.
export const COPYRIGHT_HOLDER = "Sebastian Stangneth"
export const COPYRIGHT_SINCE = 2026
export const LICENSE_NAME = "GNU Affero General Public License v3 (AGPLv3)"
export const LICENSE_URL = "https://www.gnu.org/licenses/agpl-3.0.html"
export const REPOSITORY_URL = "https://github.com/fuuussiiidiel/PaperHawk"

export function copyrightLine(now = new Date()): string {
  const year = now.getFullYear()
  const years = year > COPYRIGHT_SINCE ? `${COPYRIGHT_SINCE}–${year}` : String(COPYRIGHT_SINCE)
  return `© ${years} ${COPYRIGHT_HOLDER}`
}

/** Verwendete Open-Source-Bausteine (Auswahl der direkten Abhängigkeiten) mit Lizenz. */
export const COMPONENTS: { name: string; license: string; part: "Server" | "Oberfläche" }[] = [
  { name: "FastAPI", license: "MIT", part: "Server" },
  { name: "Uvicorn", license: "BSD-3-Clause", part: "Server" },
  { name: "PostgreSQL", license: "PostgreSQL License", part: "Server" },
  { name: "psycopg", license: "LGPL-3.0", part: "Server" },
  { name: "SQLAlchemy / Alembic", license: "MIT", part: "Server" },
  { name: "Pydantic", license: "MIT", part: "Server" },
  { name: "PySNMP", license: "BSD-2-Clause", part: "Server" },
  { name: "argon2-cffi", license: "MIT", part: "Server" },
  { name: "cryptography", license: "Apache-2.0 / BSD", part: "Server" },
  { name: "PyYAML", license: "MIT", part: "Server" },
  { name: "Typer / Rich", license: "MIT", part: "Server" },
  { name: "React", license: "MIT", part: "Oberfläche" },
  { name: "React Router", license: "MIT", part: "Oberfläche" },
  { name: "TanStack Query", license: "MIT", part: "Oberfläche" },
  { name: "Tailwind CSS", license: "MIT", part: "Oberfläche" },
  { name: "shadcn/ui · Radix UI", license: "MIT", part: "Oberfläche" },
  { name: "Lucide Icons", license: "ISC", part: "Oberfläche" },
  { name: "Sonner · next-themes", license: "MIT", part: "Oberfläche" },
]
