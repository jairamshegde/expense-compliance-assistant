import { useState } from 'react'
import { ArrowUp, Square } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ChatContainerContent, ChatContainerRoot, ChatContainerScrollAnchor } from '@/components/ui/chat-container'
import { Message, MessageContent } from '@/components/ui/message'
import { PromptInput, PromptInputAction, PromptInputActions, PromptInputTextarea } from '@/components/ui/prompt-input'
import { PromptSuggestion } from '@/components/ui/prompt-suggestion'
import { ScrollButton } from '@/components/ui/scroll-button'
import { pendingApproval, type ChatState } from '@/lib/chat'
import { AssistantEntry } from './assistant-entry'

const SUGGESTIONS = [
  'What is the dinner limit in Chicago?',
  'Is the hotel minibar reimbursable?',
  'Add 18 for lunch in Denver today',
  'What did I spend this month?',
]

type Props = {
  state: ChatState
  showSteps: boolean
  firstName: string
  /** Chat messages left in this session; null when there is no limit. */
  turnsLeft: number | null
  onSend: (text: string) => void
  onStop: () => void
  onDecide: (decision: 'approve' | 'reject', reason?: string) => void
}

export function ChatView({ state, showSteps, firstName, turnsLeft, onSend, onStop, onDecide }: Props) {
  const [input, setInput] = useState('')
  const waitingForApproval = pendingApproval(state) !== null
  const lastIndex = state.entries.length - 1

  const send = (text: string) => {
    const message = text.trim()
    if (!message || state.streaming || waitingForApproval) return
    setInput('')
    onSend(message)
  }

  const composer = (
    <>
      <Composer
        value={input}
        onChange={setInput}
        streaming={state.streaming}
        blocked={waitingForApproval}
        onSubmit={() => send(input)}
        onStop={onStop}
      />
      {turnsLeft !== null && (
        <p className="text-muted-foreground mt-2 text-center text-xs">
          {turnsLeft === 1 ? '1 message left' : `${turnsLeft} messages left`} in this demo session
        </p>
      )}
    </>
  )

  if (state.entries.length === 0) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center px-4 pb-[12vh]">
        <h1 className="mb-8 text-center text-3xl font-medium tracking-tight">
          {firstName ? `How can I help, ${firstName}?` : 'How can I help?'}
        </h1>
        <div className="w-full max-w-3xl">{composer}</div>
        <div className="mt-4 flex max-w-3xl flex-wrap justify-center gap-2">
          {SUGGESTIONS.map((suggestion) => (
            <PromptSuggestion key={suggestion} onClick={() => send(suggestion)}>
              {suggestion}
            </PromptSuggestion>
          ))}
        </div>
      </div>
    )
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <ChatContainerRoot className="relative flex-1">
        <ChatContainerContent className="mx-auto w-full max-w-3xl space-y-8 px-4 py-8">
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
        <div className="absolute bottom-4 left-1/2 -translate-x-1/2">
          <ScrollButton className="shadow-sm" />
        </div>
      </ChatContainerRoot>

      <div className="mx-auto w-full max-w-3xl px-4 pb-3">
        {composer}
        <p className="text-muted-foreground mt-2 text-center text-xs">
          Answers can be wrong. Check the cited policy section before you rely on it.
        </p>
      </div>
    </div>
  )
}

type ComposerProps = {
  value: string
  onChange: (value: string) => void
  streaming: boolean
  blocked: boolean
  onSubmit: () => void
  onStop: () => void
}

function Composer({ value, onChange, streaming, blocked, onSubmit, onStop }: ComposerProps) {
  return (
    <PromptInput
      value={value}
      onValueChange={onChange}
      isLoading={streaming}
      onSubmit={onSubmit}
      disabled={blocked}
      className="bg-background rounded-3xl p-2 shadow-sm"
    >
      <PromptInputTextarea
        className="min-h-11 px-3 pt-2 text-base dark:bg-transparent"
        placeholder={blocked ? 'Approve or reject the deletion first' : 'Ask about an expense or the policy'}
      />
      <PromptInputActions className="justify-end px-1 pt-1">
        <PromptInputAction tooltip={streaming ? 'Stop' : 'Send'}>
          {streaming ? (
            <Button size="icon" className="size-9 rounded-full" onClick={onStop} aria-label="Stop">
              <Square className="size-3.5 fill-current" />
            </Button>
          ) : (
            <Button
              size="icon"
              className="size-9 rounded-full"
              onClick={onSubmit}
              disabled={!value.trim() || blocked}
              aria-label="Send"
            >
              <ArrowUp className="size-4" />
            </Button>
          )}
        </PromptInputAction>
      </PromptInputActions>
    </PromptInput>
  )
}
