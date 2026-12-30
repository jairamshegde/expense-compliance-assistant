import { useCallback, useEffect, useState, type CSSProperties } from 'react'
import { SquarePen } from 'lucide-react'
import { AppSidebar } from '@/components/app-sidebar'
import { DecisionHistory } from '@/components/decision-history'
import { LoginForm } from '@/components/login-form'
import { ChatView } from '@/components/chat/chat-view'
import { SettingsDialog } from '@/components/settings-dialog'
import { Button } from '@/components/ui/button'
import { SidebarInset, SidebarProvider, SidebarTrigger, useSidebar } from '@/components/ui/sidebar'
import { Switch } from '@/components/ui/switch'
import { useChat } from '@/hooks/use-chat'
import { useTheme } from '@/hooks/use-theme'
import { deleteThread, getProfile, listThreads, logout, renameThread, resetSandbox, switchEmployee, switchProvider } from '@/lib/api'
import type { Profile, ThreadSummary } from '@/lib/types'

export default function App() {
  const [threads, setThreads] = useState<ThreadSummary[]>([])
  // undefined while loading, null when logged out.
  const [profile, setProfile] = useState<Profile | null | undefined>(undefined)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [showSteps, setShowSteps] = useState(false)
  const { theme, setTheme } = useTheme()

  const refreshThreads = useCallback(() => {
    listThreads().then(setThreads).catch(() => setThreads([]))
  }, [])
  // After each run: the new or renamed thread, and the messages left.
  const refreshAfterRun = useCallback(() => {
    refreshThreads()
    getProfile()
      .then((p) => p && setProfile(p))
      .catch(() => {})
  }, [refreshThreads])
  const chat = useChat(refreshAfterRun)
  const { newChat } = chat
  const showNewChat = useCallback(() => {
    setHistoryOpen(false)
    newChat()
  }, [newChat])

  const loadSession = useCallback(() => {
    getProfile()
      .then((p) => {
        setProfile(p)
        if (p) refreshThreads()
      })
      .catch(() => setProfile(null))
  }, [refreshThreads])

  useEffect(loadSession, [loadSession])

  // Any 401 (expired or ended session) returns to the login form.
  useEffect(() => {
    const onUnauthorized = () => {
      setProfile(null)
      setThreads([])
      showNewChat()
    }
    window.addEventListener('unauthorized', onUnauthorized)
    return () => window.removeEventListener('unauthorized', onUnauthorized)
  }, [showNewChat])

  if (profile === undefined) return null
  if (profile === null) return <LoginForm onLoggedIn={loadSession} />

  const openThread = (id: string) => {
    setHistoryOpen(false)
    void chat.open(id)
  }
  const activeTitle = threads.find((t) => t.thread_id === chat.state.threadId)?.title

  return (
    <SidebarProvider defaultOpen={sidebarWasOpen()} style={{ '--sidebar-width': '17rem' } as CSSProperties}>
      <AppSidebar
        threads={threads}
        activeId={historyOpen ? null : chat.state.threadId}
        historyOpen={historyOpen}
        profile={profile}
        onNewChat={showNewChat}
        onHistory={() => setHistoryOpen(true)}
        onOpen={openThread}
        onRename={(id, title) => void renameThread(id, title).finally(refreshThreads)}
        onDelete={(id) => {
          if (id === chat.state.threadId) chat.newChat()
          void deleteThread(id).finally(refreshThreads)
        }}
        onSettings={() => setSettingsOpen(true)}
        onSwitchEmployee={(id) => {
          showNewChat()
          void switchEmployee(id).finally(loadSession)
        }}
        onLogout={() => {
          void logout().finally(() => {
            setProfile(null)
            setThreads([])
            showNewChat()
          })
        }}
      />
      <SidebarInset className="flex h-svh flex-col">
        <header className="flex h-14 shrink-0 items-center gap-1 px-3">
          <CollapsedControls onNewChat={showNewChat} />
          {!historyOpen && (
            <>
              <span className="text-muted-foreground truncate px-2 text-sm">{activeTitle ?? ''}</span>
              <label className="text-muted-foreground ml-auto flex items-center gap-2 text-sm">
                Show steps
                <Switch checked={showSteps} onCheckedChange={setShowSteps} />
              </label>
            </>
          )}
        </header>
        {historyOpen ? (
          <DecisionHistory threads={threads} onOpen={openThread} />
        ) : (
          <ChatView
            state={chat.state}
            showSteps={showSteps}
            onSend={chat.send}
            onStop={chat.stop}
            onDecide={chat.decide}
            firstName={profile.name.split(' ')[0]}
            turnsLeft={profile.turns_left}
          />
        )}
      </SidebarInset>
      <SettingsDialog
        open={settingsOpen}
        onOpenChange={setSettingsOpen}
        theme={theme}
        onThemeChange={setTheme}
        model={profile.model}
        provider={profile.provider}
        fallbackAvailable={profile.fallback_available}
        onProviderChange={(provider) => void switchProvider(provider).finally(loadSession)}
        onReset={() => {
          setSettingsOpen(false)
          showNewChat()
          void resetSandbox().finally(refreshThreads)
        }}
      />
    </SidebarProvider>
  )
}

/** On a phone the sidebar is a slide-in panel, so the header gets its open and new chat buttons. */
function CollapsedControls({ onNewChat }: { onNewChat: () => void }) {
  const { isMobile } = useSidebar()
  if (!isMobile) return null
  return (
    <>
      <SidebarTrigger className="text-muted-foreground" />
      <Button variant="ghost" size="icon" className="text-muted-foreground size-7" onClick={onNewChat} aria-label="New chat">
        <SquarePen />
      </Button>
    </>
  )
}

/** shadcn's sidebar saves its state in a cookie; read it back so a reload keeps it. */
function sidebarWasOpen(): boolean {
  return !document.cookie.split('; ').includes('sidebar_state=false')
}
