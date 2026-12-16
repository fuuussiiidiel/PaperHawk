import { Construction } from "lucide-react"

import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Card } from "@/components/ui/card"

export function PlaceholderPage({ title, description, step }: { title: string; description: string; step: string }) {
  return (
    <>
      <PageHeader title={title} description={description} />
      <Card>
        <div className="flex flex-col items-center gap-3 px-6 py-16 text-center">
          <Construction className="size-8 text-muted-foreground" />
          <Badge variant="secondary">{step}</Badge>
          <p className="max-w-sm text-sm text-muted-foreground">Dieser Bereich wird gerade gebaut.</p>
        </div>
      </Card>
    </>
  )
}
