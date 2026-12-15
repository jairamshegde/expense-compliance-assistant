import { useState } from 'react'
import { ArrowUp, Square } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ChatContainerContent, ChatContainerRoot, ChatContainerScrollAnchor } from '@/components/ui/chat-container'
import { Message, MessageContent } from '@/components/ui/message'
import { PromptInput, PromptInputAction, PromptInputActions, PromptInputTextarea } from '@/components/ui/prompt-input'
import { ScrollButton } from '@/components/ui/scroll-button'
import { pendingApproval, type ChatState } from '@/lib/chat'
import { AssistantEntry } from './assistant-entry'

type Props = {
  state: ChatState
  showSteps: boolean
  onSend: (text: string) => void
  onStop: () => void
  onDecide: (decision: 'approve' | 'reject', reason?: string) => void
}

export function ChatView({ state, showSteps, onSend, onStop, onDecide }: Props) {
  const [input, setInput] = useState('')
  const waitingForApproval = pendingApproval(state) !== null
  const lastIndex = state.entries.length - 1

  const submit = () => {
    const text = input.trim()
    if (!text || state.streaming || waitingForApproval) return
    setInput('')
    onSend(text)
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <ChatContainerRoot className="relative flex-1">
        <ChatContainerContent className="mx-auto w-full max-w-3xl space-y-8 px-4 py-8">
          {state.entries.length === 0 && (
            <div className="text-muted-foreground pt-[20vh] text-center text-2xl">
              How can I help with your expenses?
            </div>
          )}
          {state.entries.map((entry, i) =>
            entry.role === 'user' ? (
              <Message key={i} className="justify-end">
                <MessageContent className="bg-muted max-w-[80%] rounded-3xl px-5 py-2.5">{entry.text}</MessageContent>
              </Message>
            ) : (
              <AssistantEntry
                key={i}
                items={entry.items}
                showSteps={showSteps}
                waiting={state.streaming && i === lastIndex && !entry.items.some((item) => item.type === 'reply')}
                onDecide={onDecide}
              />
            ),
          )}
          <ChatContainerScrollAnchor />
        </ChatContainerContent>
        <div className="absolute right-6 bottom-4">
          <ScrollButton />
        </div>
      </ChatContainerRoot>

      <div className="mx-auto w-full max-w-3xl px-4 pb-4">
        <PromptInput
          value={input}
          onValueChange={setInput}
          isLoading={state.streaming}
          onSubmit={submit}
          disabled={waitingForApproval}
          className="rounded-3xl"
        >
          <PromptInputTextarea
            placeholder={waitingForApproval ? 'Approve or reject the deletion first' : 'Ask about an expense or the policy'}
          />
          <PromptInputActions className="justify-end pt-2">
            <PromptInputAction tooltip={state.streaming ? 'Stop' : 'Send'}>
              {state.streaming ? (
                <Button size="icon" className="size-9 rounded-full" onClick={onStop} aria-label="Stop">
                  <Square className="size-4 fill-current" />
                </Button>
              ) : (
                <Button
                  size="icon"
                  className="size-9 rounded-full"
                  onClick={submit}
                  disabled={!input.trim() || waitingForApproval}
                  aria-label="Send"
                >
                  <ArrowUp className="size-4" />
                </Button>
              )}
            </PromptInputAction>
          </PromptInputActions>
        </PromptInput>
      </div>
    </div>
  )
}
