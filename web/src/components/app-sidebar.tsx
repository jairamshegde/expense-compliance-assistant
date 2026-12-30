import { useState } from 'react'
import { ArrowLeftRight, History, LogOut, MoreHorizontal, PanelLeft, Pencil, ReceiptText, Settings, SquarePen, Trash2 } from 'lucide-react'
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
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInput,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarTrigger,
  useSidebar,
} from '@/components/ui/sidebar'
import { groupByDate } from '@/lib/groups'
import { initials } from '@/lib/initials'
import type { Profile, ThreadSummary } from '@/lib/types'

const TIER_LABEL = { demo: 'Demo', presenter: 'Presenter' } as const

type Props = {
  threads: ThreadSummary[]
  activeId: string | null
  profile: Profile | null
  historyOpen: boolean
  onNewChat: () => void
  onHistory: () => void
  onOpen: (threadId: string) => void
  onRename: (threadId: string, title: string) => void
  onDelete: (threadId: string) => void
  onSettings: () => void
  onSwitchEmployee: (employeeId: string) => void
  onLogout: () => void
}

export function AppSidebar({
  threads,
  activeId,
  profile,
  historyOpen,
  onNewChat,
  onHistory,
  onOpen,
  onRename,
  onDelete,
  onSettings,
  onSwitchEmployee,
  onLogout,
}: Props) {
  const [editing, setEditing] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<ThreadSummary | null>(null)
  const { state, isMobile } = useSidebar()
  // The collapsed rail is narrow, so the profile menu opens beside it, not above it.
  const menuBeside = state === 'collapsed' && !isMobile

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader className="gap-3 pt-3">
        <Brand />
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton onClick={onNewChat} tooltip="New chat" className="h-9">
              <SquarePen />
              <span>New chat</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
          <SidebarMenuItem>
            <SidebarMenuButton onClick={onHistory} isActive={historyOpen} tooltip="Decision history" className="h-9">
              <History />
              <span>Decision history</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      <SidebarContent className="px-1">
        {groupByDate(threads, (t) => t.updated_at).map((group) => (
        <SidebarGroup key={group.label} className="group-data-[collapsible=icon]:hidden">
          <SidebarGroupLabel>{group.label}</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {group.items.map((thread) => (
                <SidebarMenuItem key={thread.thread_id}>
                  {editing === thread.thread_id ? (
                    <RenameInput
                      title={thread.title}
                      onDone={(title) => {
                        setEditing(null)
                        if (title && title !== thread.title) onRename(thread.thread_id, title)
                      }}
                    />
                  ) : (
                    <>
                      <SidebarMenuButton
                        isActive={thread.thread_id === activeId}
                        onClick={() => onOpen(thread.thread_id)}
                        title={thread.title}
                        className="h-9 font-normal"
                      >
                        <span>{thread.title}</span>
                      </SidebarMenuButton>
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <SidebarMenuAction showOnHover aria-label="Chat options">
                            <MoreHorizontal />
                          </SidebarMenuAction>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent
                          side="right"
                          align="start"
                          // Keep focus off the menu button, so the rename field keeps it.
                          onCloseAutoFocus={(e) => e.preventDefault()}
                        >
                          <DropdownMenuItem onSelect={() => setEditing(thread.thread_id)}>
                            <Pencil />
                            Rename
                          </DropdownMenuItem>
                          <DropdownMenuItem variant="destructive" onSelect={() => setDeleting(thread)}>
                            <Trash2 />
                            Delete
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </>
                  )}
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
        ))}
      </SidebarContent>

      <SidebarFooter className="border-sidebar-border border-t">
        <SidebarMenu>
          <SidebarMenuItem>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <SidebarMenuButton size="lg">
                  <Avatar className="size-8">
                    <AvatarFallback>{initials(profile?.name ?? '')}</AvatarFallback>
                  </Avatar>
                  <div className="grid flex-1 text-left text-sm leading-tight">
                    <span className="truncate font-medium">{profile?.name}</span>
                    <span className="text-muted-foreground truncate text-xs">{profile ? TIER_LABEL[profile.tier] : ''}</span>
                  </div>
                  <MoreHorizontal className="ml-auto" />
                </SidebarMenuButton>
              </DropdownMenuTrigger>
              <DropdownMenuContent
                side={menuBeside ? 'right' : 'top'}
                align="end"
                sideOffset={menuBeside ? 8 : 4}
                className="w-56"
              >
                {profile?.employees
                  .filter((e) => e.employee_id !== profile.employee_id)
                  .map((e) => (
                    <DropdownMenuItem key={e.employee_id} onSelect={() => onSwitchEmployee(e.employee_id)}>
                      <ArrowLeftRight />
                      Switch to {e.name}
                    </DropdownMenuItem>
                  ))}
                <DropdownMenuItem onSelect={onSettings}>
                  <Settings />
                  Settings
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={onLogout}>
                  <LogOut />
                  Log out
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>

      <AlertDialog open={deleting !== null} onOpenChange={(open) => !open && setDeleting(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this chat?</AlertDialogTitle>
            <AlertDialogDescription>
              “{deleting?.title}” will be removed. Your saved expenses are not affected.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                if (deleting) onDelete(deleting.thread_id)
                setDeleting(null)
              }}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Sidebar>
  )
}

/** The logo and name, with the collapse button. Collapsed, only the logo shows; hovering it
 * turns it into the expand button. */
function Brand() {
  const { state, toggleSidebar } = useSidebar()
  if (state === 'collapsed') {
    return (
      <button
        type="button"
        onClick={toggleSidebar}
        aria-label="Open sidebar"
        title="Open sidebar"
        className="group/logo hover:bg-sidebar-accent flex size-8 items-center justify-center rounded-md"
      >
        <ReceiptText className="size-5 group-hover/logo:hidden" />
        <PanelLeft className="text-muted-foreground hidden size-4 group-hover/logo:block" />
      </button>
    )
  }
  return (
    <div className="flex h-8 items-center justify-between pl-2">
      <div className="flex items-center gap-2 font-semibold">
        <ReceiptText className="size-5" />
        <span>Plyvant</span>
      </div>
      <SidebarTrigger className="text-muted-foreground" />
    </div>
  )
}

/** Enter saves, Escape or leaving the field cancels. */
function RenameInput({ title, onDone }: { title: string; onDone: (title: string | null) => void }) {
  const [value, setValue] = useState(title)
  return (
    <SidebarInput
      autoFocus
      value={value}
      aria-label="Chat title"
      onChange={(e) => setValue(e.target.value)}
      onBlur={() => onDone(null)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') onDone(value.trim() || null)
        if (e.key === 'Escape') onDone(null)
      }}
    />
  )
}
