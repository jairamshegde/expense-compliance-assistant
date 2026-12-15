import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Switch } from '@/components/ui/switch'
import type { Theme } from '@/hooks/use-theme'

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  theme: Theme
  onThemeChange: (theme: Theme) => void
  model: string | null
}

export function SettingsDialog({ open, onOpenChange, theme, onThemeChange, model }: Props) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Settings</DialogTitle>
        </DialogHeader>
        <div className="divide-border divide-y text-sm">
          <label className="flex items-center justify-between py-3">
            <span>Dark mode</span>
            <Switch checked={theme === 'dark'} onCheckedChange={(on) => onThemeChange(on ? 'dark' : 'light')} />
          </label>
          <div className="flex items-center justify-between py-3">
            <span>Model</span>
            <span className="text-muted-foreground font-mono">{model ?? 'Unknown'}</span>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
