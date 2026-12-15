import { useCallback, useEffect, useState } from 'react'
import { AppSidebar } from '@/components/app-sidebar'
import { ChatView } from '@/components/chat/chat-view'
import { SettingsDialog } from '@/components/settings-dialog'
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar'
import { Switch } from '@/components/ui/switch'
import { useChat } from '@/hooks/use-chat'
import { useTheme } from '@/hooks/use-theme'
import { deleteThread, getProfile, listThreads, renameThread } from '@/lib/api'
import type { Profile, ThreadSummary } from '@/lib/types'

export default function App() {
  const [threads, setThreads] = useState<ThreadSummary[]>([])
  const [profile, setProfile] = useState<Profile | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [showSteps, setShowSteps] = useState(false)
  const { theme, setTheme } = useTheme()

  const refreshThreads = useCallback(() => {
    listThreads().then(setThreads).catch(() => setThreads([]))
  }, [])
  const chat = useChat(refreshThreads)

  useEffect(() => {
    refreshThreads()
    getProfile().then(setProfile).catch(() => setProfile(null))
  }, [refreshThreads])

  const activeTitle = threads.find((t) => t.thread_id === chat.state.threadId)?.title

  return (
    <SidebarProvider>
      <AppSidebar
        threads={threads}
        activeId={chat.state.threadId}
        profile={profile}
        onNewChat={chat.newChat}
        onOpen={(id) => void chat.open(id)}
        onRename={(id, title) => void renameThread(id, title).finally(refreshThreads)}
        onDelete={(id) => {
          if (id === chat.state.threadId) chat.newChat()
          void deleteThread(id).finally(refreshThreads)
        }}
        onSettings={() => setSettingsOpen(true)}
      />
      <SidebarInset className="flex h-svh flex-col">
        <header className="flex h-14 shrink-0 items-center gap-2 border-b px-4">
          <SidebarTrigger />
          <span className="truncate text-sm font-medium">{activeTitle ?? 'New chat'}</span>
          <label className="text-muted-foreground ml-auto flex items-center gap-2 text-sm">
            Show steps
            <Switch checked={showSteps} onCheckedChange={setShowSteps} />
          </label>
        </header>
        <ChatView
          state={chat.state}
          showSteps={showSteps}
          onSend={chat.send}
          onStop={chat.stop}
          onDecide={chat.decide}
        />
      </SidebarInset>
      <SettingsDialog
        open={settingsOpen}
        onOpenChange={setSettingsOpen}
        theme={theme}
        onThemeChange={setTheme}
        model={profile?.model ?? null}
      />
    </SidebarProvider>
  )
}
