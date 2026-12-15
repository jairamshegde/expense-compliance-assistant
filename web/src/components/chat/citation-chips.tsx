import { useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { HoverCard, HoverCardContent, HoverCardTrigger } from '@/components/ui/hover-card'
import { Markdown } from '@/components/ui/markdown'
import type { Citation } from '@/lib/types'

/** One chip per cited section. Hover shows the start of the section; a click opens all of it. */
export function CitationChips({ citations }: { citations: Citation[] }) {
  const [open, setOpen] = useState<Citation | null>(null)
  return (
    <div className="flex flex-wrap gap-2">
      {citations.map((citation) => (
        <HoverCard key={citation.section_id} openDelay={200}>
          <HoverCardTrigger asChild>
            <button type="button" onClick={() => setOpen(citation)}>
              <Badge variant="outline" className="cursor-pointer">
                §{citation.section_id} {citation.title}
              </Badge>
            </button>
          </HoverCardTrigger>
          <HoverCardContent className="w-80 text-sm">
            <p className="text-muted-foreground line-clamp-4">{preview(citation.text)}</p>
          </HoverCardContent>
        </HoverCard>
      ))}
      <Dialog open={open !== null} onOpenChange={(isOpen) => !isOpen && setOpen(null)}>
        <DialogContent className="max-h-[80vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>
              §{open?.section_id} {open?.title}
            </DialogTitle>
          </DialogHeader>
          <Markdown className="prose prose-sm dark:prose-invert max-w-none">{open?.text ?? ''}</Markdown>
        </DialogContent>
      </Dialog>
    </div>
  )
}

function preview(text: string): string {
  return text.replace(/[*_#|>`]/g, '').replace(/\s+/g, ' ').trim()
}
