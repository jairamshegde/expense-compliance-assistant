import { useCallback, useEffect, useReducer, useRef } from 'react'
import { getThread, streamRun } from '@/lib/api'
import { chatReducer, emptyChat } from '@/lib/chat'

const OPEN_THREAD = 'open-thread'

/** The open conversation. Its id is kept in localStorage, so a reload reopens it, including a
 * pending approval. `onRunEnd` runs after each run, for example to refresh the chat list. */
export function useChat(onRunEnd: () => void) {
  const [state, dispatch] = useReducer(chatReducer, emptyChat)
  const threadRef = useRef<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  const setThread = useCallback((threadId: string | null) => {
    threadRef.current = threadId
    if (threadId) localStorage.setItem(OPEN_THREAD, threadId)
    else localStorage.removeItem(OPEN_THREAD)
  }, [])

  const run = useCallback(
    async (path: '/chat' | '/resume', body: object) => {
      const controller = new AbortController()
      abortRef.current = controller
      try {
        await streamRun(
          path,
          body,
          {
            onThread: (threadId) => {
              setThread(threadId)
              dispatch({ type: 'thread', threadId })
            },
            onEvent: (event) => dispatch({ type: 'event', event }),
          },
          controller.signal,
        )
      } catch (error) {
        if (controller.signal.aborted) dispatch({ type: 'stopped' })
        else dispatch({ type: 'failed', message: error instanceof Error ? error.message : String(error) })
      } finally {
        abortRef.current = null
        dispatch({ type: 'finished' })
        onRunEnd()
      }
    },
    [onRunEnd, setThread],
  )

  const send = useCallback(
    (text: string) => {
      dispatch({ type: 'send', text })
      void run('/chat', { thread_id: threadRef.current, message: text })
    },
    [run],
  )

  const decide = useCallback(
    (decision: 'approve' | 'reject', reason?: string) => {
      dispatch({ type: 'resume', decision })
      void run('/resume', { thread_id: threadRef.current, decision, reason: reason || null })
    },
    [run],
  )

  const stop = useCallback(() => abortRef.current?.abort(), [])

  const open = useCallback(
    async (threadId: string) => {
      abortRef.current?.abort()
      const thread = await getThread(threadId)
      if (thread) {
        setThread(threadId)
        dispatch({ type: 'load', thread })
      } else {
        setThread(null)
        dispatch({ type: 'reset' })
      }
    },
    [setThread],
  )

  const newChat = useCallback(() => {
    abortRef.current?.abort()
    setThread(null)
    dispatch({ type: 'reset' })
  }, [setThread])

  // Reopen the conversation that was open before a reload. A server restart loses it.
  useEffect(() => {
    const saved = localStorage.getItem(OPEN_THREAD)
    if (saved) void open(saved)
  }, [open])

  return { state, send, decide, stop, open, newChat }
}
