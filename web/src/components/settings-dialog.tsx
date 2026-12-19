import { useState } from 'react'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Switch } from '@/components/ui/switch'
import type { Theme } from '@/hooks/use-theme'
import type { Provider } from '@/lib/types'

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  theme: Theme
  onThemeChange: (theme: Theme) => void
  model: string | null
  provider: Provider
  fallbackAvailable: boolean
  onProviderChange: (provider: Provider) => void
  onReset: () => void
}

export function SettingsDialog({
  open,
  onOpenChange,
  theme,
  onThemeChange,
  model,
  provider,
  fallbackAvailable,
  onProviderChange,
  onReset,
}: Props) {
  const [confirming, setConfirming] = useState(false)
  return (
    <>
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
            {fallbackAvailable && (
              <label className="flex items-center justify-between gap-4 py-3">
                <span>
                  Fallback model
                  <span className="text-muted-foreground block text-xs">Applies to new conversations.</span>
                </span>
                <Switch
                  checked={provider === 'fallback'}
                  onCheckedChange={(on) => onProviderChange(on ? 'fallback' : 'primary')}
                />
              </label>
            )}
            <div className="flex items-center justify-between py-3">
              <span>Sample data</span>
              <Button variant="outline" size="sm" onClick={() => setConfirming(true)}>
                Reset sample data
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>

      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Reset sample data?</AlertDialogTitle>
            <AlertDialogDescription>
              This deletes your conversations and restores the sample expenses.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={onReset}>Reset</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
