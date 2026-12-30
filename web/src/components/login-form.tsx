import { useState, type FormEvent } from 'react'
import { Code, ReceiptText } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { demoCredentials, login } from '@/lib/api'

const REPOSITORY = 'https://github.com/jairamshegde/expense-compliance-assistant'

/** The first screen. Left: what the assistant does and a link to the source. Right: the login. */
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
    <main className="grid min-h-svh md:grid-cols-2">
      <section className="bg-muted/40 flex flex-col justify-center gap-6 p-8 md:p-12">
        <div className="flex items-center gap-2 font-semibold">
          <ReceiptText className="size-5" />
          <span>Plyvant</span>
        </div>
        <div className="max-w-md space-y-3">
          <h1 className="text-2xl font-semibold">Expense assistant</h1>
          <p>Checks employee expenses against company policy before they are submitted.</p>
          <p className="text-muted-foreground text-sm">The demo gives you 7 messages per session.</p>
          <p className="text-muted-foreground text-sm">
            This is a public demo. Your messages are stored and may be read to fix problems. Please don't enter real
            personal data.
          </p>
        </div>
        <Button asChild variant="outline" className="w-fit">
          <a href={REPOSITORY} target="_blank" rel="noreferrer">
            <Code />
            Source and design notes
          </a>
        </Button>
      </section>

      <section className="flex items-center justify-center p-8 md:p-12">
        <div className="w-full max-w-sm space-y-6">
          <div className="space-y-1">
            <h2 className="text-lg font-semibold">Log in</h2>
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
        </div>
      </section>
    </main>
  )
}
