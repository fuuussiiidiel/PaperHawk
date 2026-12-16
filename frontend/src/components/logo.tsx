import { cn } from "@/lib/utils"

/** Zeichen: Greifvogel über einem Blatt Papier. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cn("size-8", className)} aria-hidden>
      <rect x="1" y="1" width="30" height="30" rx="8" className="fill-primary" />
      <path
        d="M9.4 5.8h9.4l5.4 5.4v14.2c0 .7-.6 1.3-1.3 1.3H9.4c-.7 0-1.3-.6-1.3-1.3V7.1c0-.7.6-1.3 1.3-1.3z"
        fill="#fff"
      />
      <path d="M18.8 5.8v4.1c0 .7.6 1.3 1.3 1.3h4.1z" fill="#f4cf91" />
      <path
        d="M5 17.4l5.6-.9 3.3-2.9 2.1 1.9 2.1-1.9 3.3 2.9 5.6.9-5.8 1.2-2.6.2-.9 3.9-1.7 1.4-1.7-1.4-.9-3.9-2.6-.2z"
        fill="#7c2d12"
      />
    </svg>
  )
}

export function Logo({ className }: { className?: string }) {
  return (
    <div className={cn("flex items-center gap-2", className)}>
      <LogoMark />
      <span className="text-lg font-semibold tracking-tight">PaperHawk</span>
    </div>
  )
}
