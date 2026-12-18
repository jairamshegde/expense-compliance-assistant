import { useState, type FormEvent } from 'react'
import { ReceiptText } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { demoCredentials, login } from '@/lib/api'

const REPOSITORY = 'https://github.com/jairamshegde/expense-compliance-assistant'

/** The first screen: what the assistant does, a one-click demo login, and the login form. */
export function LoginForm({ onLoggedIn }: { onLoggedIn: () => void }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const demo = demoCredentials()

  const submit = async (name: string, secret: string) => {
    setBusy(true)
    setError(null)
    try {
      await login(name, secret)
      onLoggedIn()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The login failed.')
    } finally {
      setBusy(false)
    }
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    void submit(username, password)
  }

  return (
    <main className="flex min-h-svh items-center justify-center p-6">
      <div className="w-full max-w-sm space-y-6">
        <div className="space-y-2">
          <div className="flex items-center gap-2 font-semibold">
            <ReceiptText className="size-5" />
            <span>Plyvant expense assistant</span>
          </div>
          <p className="text-sm">Checks employee expenses against company policy before they are submitted.</p>
          <p className="text-muted-foreground text-sm">Try: add a hotel bill, or ask if a client dinner is allowed.</p>
        </div>

        {demo && (
          <Button className="w-full" size="lg" disabled={busy} onClick={() => void submit(demo.username, demo.password)}>
            Try the demo
          </Button>
        )}

        <form className="space-y-3" onSubmit={onSubmit}>
          {demo && <p className="text-muted-foreground text-center text-xs">or log in</p>}
          <Input
            aria-label="Username"
            placeholder="Username"
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
          />
          <Input
            aria-label="Password"
            placeholder="Password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          <Button type="submit" variant={demo ? 'outline' : 'default'} className="w-full" disabled={busy}>
            Log in
          </Button>
          {error && (
            <p role="alert" className="text-destructive text-sm">
              {error}
            </p>
          )}
        </form>

        <a href={REPOSITORY} className="text-muted-foreground block text-center text-xs underline-offset-4 hover:underline">
          Source and design notes
        </a>
      </div>
    </main>
  )
}
