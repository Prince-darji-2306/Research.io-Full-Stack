import { useEffect, useRef, useState, useCallback, useMemo, memo } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { Send, User, Bot, AlertCircle, BookOpen } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import { useAppStore } from '../store/appStore'
import clsx from 'clsx'
import { readSSE } from '../utils/sse'
import { API_BASE_URL } from '../utils/api'

// Stable plugin references to prevent pipeline re-initialization on re-renders
const remarkPlugins = [remarkGfm, remarkMath]
const rehypePlugins = [[rehypeKatex, { throwOnError: false }]]

/**
 * Preprocesses LaTeX math delimiters in LLM output:
 * - Converts \[ ... \] to $$ ... $$ (display math)
 * - Converts \( ... \) to $ ... $ (inline math)
 * Preserves code blocks and inline code spans untouched.
 */
function preprocessLaTeX(content) {
  if (!content) return ''
  const parts = content.split(/(```[\s\S]*?```|`[^`\n]*`)/g)
  return parts
    .map((part, index) => {
      if (index % 2 === 1) return part // Inside code block or code span
      return part
        .replace(/\\\[([\s\S]*?)\\\]/g, (_, eq) => `\n$$\n${eq.trim()}\n$$\n`)
        .replace(/\\\(([\s\S]*?)\\\)/g, (_, eq) => `$${eq.trim()}$`)
    })
    .join('')
}

/* ── Subtle Streaming Status (replaces Thinking) ────────────────────── */
function StreamingStatus({ status }) {
  return (
    <div className="flex items-center gap-2 py-1">
      <span className="w-1.5 h-1.5 rounded-full bg-ink/35 dark:bg-cream/35 animate-pulse" />
      <span className="text-xs font-medium text-ink/45 dark:text-cream/45 animate-pulse">
        {status || 'Parallel query started...'}
      </span>
    </div>
  )
}

/* ── Markdown + Math Renderer ───────────────────────────────────────── */
const MemoizedMarkdown = memo(function MemoizedMarkdown({ content }) {
  const processed = useMemo(() => preprocessLaTeX(content), [content])
  return (
    <ReactMarkdown
      remarkPlugins={remarkPlugins}
      rehypePlugins={rehypePlugins}
    >
      {processed}
    </ReactMarkdown>
  )
})

function MdContent({ content, statusText, isStreaming }) {
  const hasContent = content && content.trim().length > 0
  return (
    <div className="prose prose-sm dark:prose-invert max-w-none text-ink dark:text-cream">
      {!hasContent && isStreaming && <StreamingStatus status={statusText} />}
      {hasContent && <MemoizedMarkdown content={content} />}
      {hasContent && isStreaming && (
        <span className="inline-block w-1.5 h-4 bg-amber-brand ml-0.5 rounded-sm animate-pulse" style={{ verticalAlign: 'text-bottom' }} />
      )}
    </div>
  )
}

/* ── Source Chunks Strip ────────────────────────────────────────────── */
function SourcesStrip({ chunks }) {
  const [open, setOpen] = useState(false)
  if (!chunks?.length) return null

  return (
    <div className="mt-2.5 border-t border-ink/10 dark:border-cream/10 pt-2">
      <button
        onClick={() => setOpen(o => !o)}
        className="flex items-center gap-1.5 text-[10px] font-mono font-semibold text-amber-brand/70 hover:text-amber-brand transition-colors"
      >
        <BookOpen size={10} />
        {open ? 'Hide' : 'Show'} {chunks.length} source{chunks.length > 1 ? 's' : ''}
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="overflow-hidden"
          >
            <div className="mt-1.5 space-y-1">
              {chunks.map((c, i) => (
                <div key={i} className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-[9.5px] font-mono leading-snug"
                  style={{
                    background: 'var(--shadow-dark)',
                    boxShadow: 'inset 1px 1px 2px var(--shadow-dark)',
                  }}
                >
                  <div className="flex-1 truncate text-ink/50 dark:text-cream/40">
                    <span className="text-amber-brand font-bold">p.{c.page}</span> — {c.text.slice(0, 120)}…
                  </div>
                  <div className="flex gap-1 flex-shrink-0">
                    <div className="px-1.5 py-0.5 rounded-md text-[8.5px] font-bold text-blue-400/80"
                      style={{
                        background: 'var(--bg-skeuo)',
                        boxShadow: '1px 1px 2px var(--shadow-dark)',
                      }}
                      title="Embedding similarity score"
                    >
                      E:{Math.round((c.embed_score ?? c.score) * 100)}%
                    </div>
                    <div className="px-1.5 py-0.5 rounded-md text-[8.5px] font-bold text-amber-brand/70"
                      style={{
                        background: 'var(--bg-skeuo)',
                        boxShadow: '1px 1px 2px var(--shadow-dark)',
                      }}
                      title="Reranker confidence score"
                    >
                      R:{Math.round((c.rerank_score ?? c.score) * 100)}%
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

/* ── Message Bubble ──────────────────────────────────────────────────── */
function MessageBubble({ msg }) {
  const isUser = msg.role === 'user'
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
      className={clsx('flex gap-2.5', isUser ? 'flex-row-reverse' : 'flex-row')}
    >
      {/* Avatar */}
      <div
        className={clsx('w-7 h-7 rounded-full flex items-center justify-center flex-shrink-0 mt-0.5')}
        style={isUser ? {
          background: 'linear-gradient(145deg, #ffb833, #dd9520)',
          boxShadow: '2px 2px 5px var(--shadow-dark), -2px -2px 4px var(--shadow-light)',
        } : {
          background: 'var(--bg-skeuo)',
          boxShadow: '2px 2px 5px var(--shadow-dark), -2px -2px 4px var(--shadow-light)',
        }}
      >
        {isUser ? <User size={13} className="text-ink" /> : <Bot size={13} className="text-violet-light" />}
      </div>

      {/* Content */}
      <div className={clsx('max-w-[84%]', isUser ? 'chat-user' : 'chat-assistant')}>
        {isUser ? (
          <p className="text-sm leading-relaxed font-medium text-ink">{msg.content}</p>
        ) : (
          <>
            <MdContent content={msg.content || ''} statusText={msg.statusText} isStreaming={msg.isStreaming} />
            {!msg.isStreaming && msg.chunks?.length > 0 && (
              <SourcesStrip chunks={msg.chunks} />
            )}
          </>
        )}
      </div>
    </motion.div>
  )
}

/* ── Main Chat Panel ─────────────────────────────────────────────────── */
export default function ChatPanel({ sessionId, titleAccessory }) {
  const {
    chatMessages, addChatMessage, updateLastMessage, paperTitle, paperId,
    setChatChunks,
  } = useAppStore()
  const [input, setInput] = useState('')
  const [isStreaming, setIsStreaming] = useState(false)
  const [error, setError] = useState(null)
  const bottomRef = useRef(null)
  const abortRef = useRef(null)
  const pendingTokens = useRef('')
  const rafRef = useRef(null)
  const textareaRef = useRef(null)

  // Smooth scroll on new messages
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [chatMessages.length])

  // RAF-batched token flush for smooth streaming
  const flushTokens = useCallback(() => {
    if (pendingTokens.current) {
      updateLastMessage(
        useAppStore.getState().chatMessages.slice(-1)[0]?.content + pendingTokens.current
      )
      pendingTokens.current = ''
    }
    rafRef.current = null
  }, [updateLastMessage])

  const updateStatusText = useCallback((statusText) => {
    const msgs = [...useAppStore.getState().chatMessages]
    const lastIdx = msgs.length - 1
    if (lastIdx >= 0 && msgs[lastIdx].role === 'assistant') {
      msgs[lastIdx] = { ...msgs[lastIdx], statusText }
      useAppStore.setState({ chatMessages: msgs })
    }
  }, [])

  const sendMessage = async () => {
    const query = input.trim()
    if (!query || isStreaming) return

    setInput('')
    setError(null)
    setIsStreaming(true)
    pendingTokens.current = ''

    // Reset textarea height
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
    }

    addChatMessage({ role: 'user', content: query })
    addChatMessage({ role: 'assistant', content: '', isStreaming: true, chunks: [], statusText: 'Parallel query started...' })

    try {
      const response = await fetch(`${API_BASE_URL}/chat/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId, content: query, paper_id: paperId }),
      })

      if (!response.ok) {
        const errText = await response.text().catch(() => 'Request failed')
        throw new Error(errText)
      }

      abortRef.current = response

      for await (const event of readSSE(response)) {
        if (event.type === 'parallel_start') {
          updateStatusText('Parallel query started...')
        } else if (event.type === 'tool_call') {
          updateStatusText('Retrieving chunks...')
        } else if (event.type === 'token') {
          pendingTokens.current += event.content
          if (!rafRef.current) {
            rafRef.current = requestAnimationFrame(flushTokens)
          }
        } else if (event.type === 'done') {
          // Flush any remaining tokens
          if (rafRef.current) cancelAnimationFrame(rafRef.current)
          flushTokens()

          updateLastMessage(
            useAppStore.getState().chatMessages.slice(-1)[0]?.content
          )

          // Attach chunks and clear status text
          const lastIdx = useAppStore.getState().chatMessages.length - 1
          const msgs = [...useAppStore.getState().chatMessages]
          msgs[lastIdx] = {
            ...msgs[lastIdx],
            isStreaming: false,
            chunks: event.chunks || [],
            statusText: null,
          }
          useAppStore.setState({ chatMessages: msgs })

          // Set chunks for PDF highlighting (or clear if direct reply used none)
          setChatChunks(event.chunks || [])
        } else if (event.type === 'error') {
          throw new Error(event.message)
        }
      }
    } catch (err) {
      if (err.name === 'AbortError') return
      setError(err.message || 'Failed to get response')
      // Update last message to show error
      const lastIdx = useAppStore.getState().chatMessages.length - 1
      if (lastIdx >= 0) {
        const msgs = [...useAppStore.getState().chatMessages]
        msgs[lastIdx] = { ...msgs[lastIdx], isStreaming: false, content: `Error: ${err.message}` }
        useAppStore.setState({ chatMessages: msgs })
      }
    } finally {
      setIsStreaming(false)
      abortRef.current = null
      if (rafRef.current) {
        cancelAnimationFrame(rafRef.current)
        rafRef.current = null
      }
      pendingTokens.current = ''
    }
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      sendMessage()
    }
  }

  // Auto-resize textarea
  const handleInput = (e) => {
    const el = e.target
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`
  }

  return (
    <div className="flex flex-col h-full relative">
      {/* Title bar */}
      <div className="flex items-center justify-between px-4 py-3 border-b border-ink/10 dark:border-cream/10">
        <div className="flex items-center gap-2 min-w-0">
          <BookOpen size={16} className="text-amber-brand flex-shrink-0" />
          <h3 className="text-sm font-semibold truncate text-ink dark:text-cream">
            {paperTitle || 'No paper loaded'}
          </h3>
        </div>
        {titleAccessory}
      </div>

      {/* Messages area */}
      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-4">
        {chatMessages.map((msg, i) => (
          <MessageBubble key={i} msg={msg} />
        ))}

        {chatMessages.length === 0 && (
          <div className="flex flex-col items-center justify-center h-full text-ink/50 dark:text-cream/50 text-center px-4">
            <Bot size={48} className="mb-4 text-amber-brand opacity-80" />
            <h4 className="text-base font-bold mb-1 text-ink dark:text-cream">Ready for your questions!</h4>
            <p className="text-sm">Ask me anything about this paper.</p>
          </div>
        )}

        {error && (
          <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-red-500/10 text-red-400 text-xs">
            <AlertCircle size={14} />
            {error}
          </div>
        )}

        <div ref={bottomRef} />
      </div>

      {/* Input area */}
      <div className="px-4 py-3 border-t border-ink/10 dark:border-cream/10">
        <div className="flex gap-2 items-end">
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            onInput={handleInput}
            placeholder={paperId ? "Ask about this paper..." : "Upload a paper first..."}
            disabled={!paperId || isStreaming}
            rows={1}
            className="flex-1 min-h-[40px] max-h-[200px] px-3 py-2.5 rounded-xl text-sm resize-none bg-transparent border border-ink/10 dark:border-cream/10 focus:border-amber-brand/50 focus:outline-none transition-colors disabled:opacity-40 text-ink dark:text-cream placeholder:text-ink/30 dark:placeholder:text-cream/30"
            style={{
              boxShadow: 'inset 1px 1px 3px var(--shadow-dark), inset -1px -1px 2px var(--shadow-light)',
            }}
          />
          <button
            onClick={sendMessage}
            disabled={!input.trim() || !paperId || isStreaming}
            className="p-2.5 rounded-xl flex-shrink-0 transition-all disabled:opacity-40 disabled:cursor-not-allowed"
            style={{
              background: 'linear-gradient(145deg, #ffb833, #dd9520)',
              boxShadow: '2px 2px 5px var(--shadow-dark), -2px -2px 4px var(--shadow-light)',
            }}
          >
            <Send size={16} className="text-ink" />
          </button>
        </div>
      </div>
    </div>
  )
}
