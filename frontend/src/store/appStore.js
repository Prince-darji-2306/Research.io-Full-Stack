import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import { api, API_BASE_URL } from '../utils/api'
import { readSSE } from '../utils/sse'

let _arenaAbortController = null
let _arenaProcessingPromise = null

const INITIAL_ARENA_DEBATE_STATE = {
  arenaIsProcessing: false,
  arenaPerspective: '',
  arenaRestartCount: 0,
  arenaDebateStarted: false,
  arenaDebateFinished: false,
  arenaTurns: [],
  arenaCurrentRound: null,
  arenaWinner: null,
  arenaError: null,
}

export const useAppStore = create(
  persist(
    (set, get) => ({
      // ── Theme ─────────────────────────────────────────────────────
      theme: 'dark',
      toggleTheme: () => set((s) => {
        const next = s.theme === 'dark' ? 'light' : 'dark'
        if (next === 'dark') {
          document.documentElement.classList.add('dark')
        } else {
          document.documentElement.classList.remove('dark')
        }
        return { theme: next }
      }),

      // ── Session ──────────────────────────────────────────────────
      sessionId: null,
      setSessionId: (id) => set({ sessionId: id }),

      // ── Current paper ────────────────────────────────────────────
      paperId: null,
      paperTitle: null,
      setPaper: (id, title) => set({ paperId: id, paperTitle: title }),
      clearPaper: () => set({ paperId: null, paperTitle: null }),

      // ── Paper images (kept for future use) ───────────────────────
      paperImages: [],
      setPaperImages: (imgs) => set({ paperImages: imgs }),

      // ── Chat messages ────────────────────────────────────────────
      chatMessages: [],
      addChatMessage: (msg) => set((s) => ({ chatMessages: [...s.chatMessages, msg] })),
      updateLastMessage: (content) =>
        set((s) => {
          const msgs = [...s.chatMessages]
          if (msgs.length > 0) msgs[msgs.length - 1] = { ...msgs[msgs.length - 1], content }
          return { chatMessages: msgs }
        }),
      clearChat: () => set({ chatMessages: [] }),

      // ── Chat chunks (for PDF highlighting) ───────────────────────
      chatChunks: [],
      setChatChunks: (chunks) => set({ chatChunks: chunks }),
      clearChatChunks: () => set({ chatChunks: [] }),

      // ── Search state ─────────────────────────────────────────────
      searchQuery: '',
      setSearchQuery: (q) => set({ searchQuery: q }),
      agentLogs: [],
      addAgentLog: (log) => set((s) => ({ agentLogs: [...s.agentLogs, log] })),
      clearAgentLogs: () => set({ agentLogs: [] }),
      searchResults: null,
      setSearchResults: (r) => set({ searchResults: r }),
      isSearching: false,
      setIsSearching: (v) => set({ isSearching: v }),

      // ── Arena papers & persistent debate state ───────────────────
      arenaPaperA: null,
      arenaPaperB: null,
      arenaProcessedA: null,
      arenaProcessedB: null,
      arenaTriggerProcess: false,
      ...INITIAL_ARENA_DEBATE_STATE,

      setArenaPaper: (slot, paper) => {
        _arenaAbortController?.abort()
        _arenaAbortController = null
        set((state) => ({
          ...state,
          [slot === 'A' ? 'arenaPaperA' : 'arenaPaperB']: paper,
          // Invalidate processed cache for the updated slot and reset prior debate
          [slot === 'A' ? 'arenaProcessedA' : 'arenaProcessedB']: null,
          ...INITIAL_ARENA_DEBATE_STATE,
        }))
      },
      setArenaProcessed: (slot, paper) => set((state) => ({
        ...state,
        [slot === 'A' ? 'arenaProcessedA' : 'arenaProcessedB']: paper,
      })),
      setArenaTriggerProcess: (v) => set({ arenaTriggerProcess: v }),
      setArenaPerspective: (perspective) => set({ arenaPerspective: perspective }),

      processArenaPapers: async () => {
        if (_arenaProcessingPromise) return _arenaProcessingPromise

        const { arenaPaperA, arenaPaperB, arenaProcessedA, arenaProcessedB } = get()
        if (!arenaPaperA || !arenaPaperB) return

        const urlA = arenaPaperA.pdf_link || arenaPaperA.pdf
        const urlB = arenaPaperB.pdf_link || arenaPaperB.pdf
        const matchA = arenaProcessedA?.paper_id && arenaProcessedA?.source_url === urlA
        const matchB = arenaProcessedB?.paper_id && arenaProcessedB?.source_url === urlB
        if (matchA && matchB) return

        _arenaProcessingPromise = (async () => {
          set({ arenaIsProcessing: true, arenaError: null, arenaTriggerProcess: false })
          try {
            const [resA, resB] = await Promise.all([
              matchA
                ? Promise.resolve({ data: arenaProcessedA })
                : api.post('/arena/select-url', { title: arenaPaperA.title, pdf_url: urlA }),
              matchB
                ? Promise.resolve({ data: arenaProcessedB })
                : api.post('/arena/select-url', { title: arenaPaperB.title, pdf_url: urlB }),
            ])
            set({
              arenaProcessedA: { paper_id: resA.data.paper_id, title: resA.data.title, source_url: urlA },
              arenaProcessedB: { paper_id: resB.data.paper_id, title: resB.data.title, source_url: urlB },
            })
          } catch (e) {
            set({ arenaError: 'Failed to process selected papers for Arena.' })
          } finally {
            set({ arenaIsProcessing: false })
            _arenaProcessingPromise = null
          }
        })()

        return _arenaProcessingPromise
      },

      startArenaDebate: async (isRestart = false) => {
        const { arenaProcessedA, arenaProcessedB, arenaPerspective, arenaRestartCount, arenaDebateStarted } = get()
        if (!arenaProcessedA?.paper_id || !arenaProcessedB?.paper_id || arenaDebateStarted) return

        _arenaAbortController?.abort()
        const controller = new AbortController()
        _arenaAbortController = controller

        const nextRestartCount = isRestart ? arenaRestartCount + 1 : 0
        set({
          arenaDebateStarted: true,
          arenaDebateFinished: false,
          arenaTurns: [],
          arenaWinner: null,
          arenaError: null,
          arenaCurrentRound: null,
          arenaRestartCount: nextRestartCount,
        })

        try {
          const response = await fetch(`${API_BASE_URL}/arena/debate/stream`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              paper_a_id: arenaProcessedA.paper_id,
              paper_b_id: arenaProcessedB.paper_id,
              perspective: arenaPerspective.trim() || null,
              restart_count: nextRestartCount,
            }),
            signal: controller.signal,
          })

          if (!response.ok) throw new Error(`Server error: ${response.status}`)

          for await (const event of readSSE(response)) {
            if (controller.signal.aborted) break
            if (event.type === 'round_start') {
              set((s) => ({
                arenaCurrentRound: { round: event.round, speaker: event.speaker, topic: event.topic },
                arenaTurns: [
                  ...s.arenaTurns,
                  {
                    round: event.round,
                    speaker: event.speaker,
                    topic: event.topic,
                    content: '',
                    done: false,
                  },
                ],
              }))
            } else if (event.type === 'token') {
              set((s) => {
                if (!s.arenaTurns.length) return s
                const updated = [...s.arenaTurns]
                const last = updated[updated.length - 1]
                updated[updated.length - 1] = { ...last, content: last.content + event.content }
                return { arenaTurns: updated }
              })
            } else if (event.type === 'round_end') {
              set((s) => {
                if (!s.arenaTurns.length) return s
                const updated = [...s.arenaTurns]
                updated[updated.length - 1] = { ...updated[updated.length - 1], done: true }
                return { arenaTurns: updated }
              })
            } else if (event.type === 'verdict') {
              set({
                arenaWinner: event.winner,
                arenaDebateFinished: true,
                arenaCurrentRound: null,
              })
            } else if (event.type === 'error') {
              set({ arenaError: event.message, arenaDebateStarted: false })
              break
            }
          }
        } catch (e) {
          if (e.name !== 'AbortError') set({ arenaError: e.message })
        } finally {
          if (_arenaAbortController === controller) {
            _arenaAbortController = null
          }
          set({ arenaDebateStarted: false })
        }
      },

      clearArenaPapers: () => {
        _arenaAbortController?.abort()
        _arenaAbortController = null
        set({
          arenaPaperA: null,
          arenaPaperB: null,
          arenaProcessedA: null,
          arenaProcessedB: null,
          arenaTriggerProcess: false,
          ...INITIAL_ARENA_DEBATE_STATE,
        })
      },
    }),
    {
      name: 'research-io-store',
      partialize: (s) => ({
        theme: s.theme,
        paperId: s.paperId,
        paperTitle: s.paperTitle,
        arenaPaperA: s.arenaPaperA,
        arenaPaperB: s.arenaPaperB,
        arenaProcessedA: s.arenaProcessedA,
        arenaProcessedB: s.arenaProcessedB,
        arenaPerspective: s.arenaPerspective,
        arenaTurns: s.arenaTurns,
        arenaDebateFinished: s.arenaDebateFinished,
        arenaWinner: s.arenaWinner,
      }),
    }
  )
)
