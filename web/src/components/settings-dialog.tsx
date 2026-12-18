import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Switch } from '@/components/ui/switch'
import type { Theme } from '@/hooks/use-theme'

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  theme: Theme
  onThemeChange: (theme: Theme) => void
  model: string | null
  username: string
  tier: 'demo' | 'presenter'
  onLogout: () => void
}

export function SettingsDialog({ open, onOpenChange, theme, onThemeChange, model, username, tier, onLogout }: Props) {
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
          <div className="flex items-center justify-between py-3">
            <span>Account</span>
            <span className="text-muted-foreground">
              {username} ({tier})
            </span>
          </div>
          <div className="flex justify-end pt-3">
            <Button variant="outline" size="sm" onClick={onLogout}>
              Log out
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
