import { useRef, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { motion, AnimatePresence } from 'framer-motion'
import {
  Swords, Search, Trophy, Loader2, ArrowRight, CheckCircle2
} from 'lucide-react'
import { useAppStore } from '../store/appStore'
import MarkdownContent from '../components/MarkdownContent'

/* ── Round Label ────────────────────────────────────────────────── */
function RoundBadge({ round, speaker, topic }) {
  const isModRound = speaker === 'moderator'
  const label = round === 0 ? 'Intro' : isModRound ? 'Verdict' : `Round ${round}`
  return (
    <div className="flex items-center justify-center gap-2 py-2">
      <hr className="flex-1 skeuo-divider" />
      <span
        className="px-3 py-1 rounded-full text-[10px] font-mono font-bold uppercase tracking-widest"
        style={{
          background: 'var(--bg-skeuo)',
          boxShadow: 'inset 2px 2px 4px var(--shadow-dark), inset -2px -2px 4px var(--shadow-light)',
          color: isModRound ? '#7c3aed' : '#f5a623',
        }}
      >
        {label} — {topic}
      </span>
      <hr className="flex-1 skeuo-divider" />
    </div>
  )
}

/* ── Debate Turn Bubble ──────────────────────────────────────────── */
function cleanTurnContent(speaker, content) {
  if (!content) return ''
  if (speaker === 'moderator') {
    return content.replace(/\n?\s*WINNER:\s*(paper_a|paper_b|draw)\s*$/i, '').trimEnd()
  }
  return content
}

function DebateTurn({ speaker, content, isStreaming }) {
  const isA = speaker === 'paper_a'
  const isMod = speaker === 'moderator'
  const renderedContent = cleanTurnContent(speaker, content)

  if (isMod) {
    return (
      <div className="px-4 py-3 rounded-2xl text-sm leading-relaxed text-ink/80 dark:text-cream/75"
        style={{
          background: 'rgba(124,58,237,0.06)',
          boxShadow: 'inset 2px 2px 5px rgba(124,58,237,0.08)',
          borderLeft: '3px solid #7c3aed',
        }}
      >
        <span className="text-[10px] font-mono font-bold text-violet-light uppercase tracking-widest block mb-1.5">
          ⚖ Moderator
        </span>
        <div className="prose prose-sm dark:prose-invert max-w-none text-ink/85 dark:text-cream/80">
          <MarkdownContent content={renderedContent} />
          {isStreaming && <span className="inline-block w-1.5 h-3.5 bg-violet-light ml-1 rounded-sm animate-pulse" style={{ verticalAlign: 'text-bottom' }} />}
        </div>
      </div>
    )
  }

  const label = isA ? 'Paper A' : 'Paper B'

  return (
    <div className={`flex ${isA ? 'justify-start' : 'justify-end'}`}>
      <div
        className={`max-w-[85%] ${isA ? 'debate-bubble-a' : 'debate-bubble-b'} text-sm leading-relaxed text-ink dark:text-cream`}
      >
        <span
          className="text-[10px] font-mono font-bold uppercase tracking-widest block mb-1.5"
          style={{ color: isA ? '#f5a623' : '#8b5cf6' }}
        >
          {label}
        </span>
        <div className="prose prose-sm dark:prose-invert max-w-none text-ink dark:text-cream">
          <MarkdownContent content={renderedContent} />
          {isStreaming && (
            <span
              className="inline-block w-1.5 h-3.5 rounded-sm animate-pulse ml-1"
              style={{ background: isA ? '#f5a623' : '#8b5cf6', verticalAlign: 'text-bottom' }}
            />
          )}
        </div>
      </div>
    </div>
  )
}

/* ── Verdict Card ───────────────────────────────────────────────── */
function VerdictCard({ winner, paperA, paperB }) {
  const winnerTitle = winner === 'paper_a' ? paperA?.title : winner === 'paper_b' ? paperB?.title : 'Draw'
  const winnerColor = winner === 'paper_a' ? '#f5a623' : winner === 'paper_b' ? '#8b5cf6' : '#22c55e'

  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.95 }}
      animate={{ opacity: 1, scale: 1 }}
      className="verdict-card mt-4"
    >
      <div className="flex items-center gap-3 mb-3">
        <Trophy size={22} style={{ color: winnerColor }} />
        <div>
          <p className="text-[10px] font-mono font-bold uppercase tracking-widest text-ink/40 dark:text-cream/35">
            Winner
          </p>
          <p className="text-base font-black text-ink dark:text-cream line-clamp-1">
            {winner === 'draw' ? '🤝 Draw — Both papers excel equally' : winnerTitle}
          </p>
        </div>
      </div>
    </motion.div>
  )
}

/* ── Main Arena Page ────────────────────────────────────────────── */
export default function Arena() {
  const navigate = useNavigate()
  const {
    arenaPaperA,
    arenaPaperB,
    arenaProcessedA,
    arenaProcessedB,
    arenaIsProcessing,
    arenaPerspective,
    arenaDebateStarted,
    arenaDebateFinished,
    arenaTurns,
    arenaWinner,
    arenaError,
    setArenaPerspective,
    processArenaPapers,
    startArenaDebate,
    clearArenaPapers,
  } = useAppStore()

  const bottomRef = useRef(null)

  const hasSelectedPapers = Boolean(arenaPaperA && arenaPaperB)
  const urlA = arenaPaperA?.pdf_link || arenaPaperA?.pdf
  const urlB = arenaPaperB?.pdf_link || arenaPaperB?.pdf
  const isProcessedSynced = Boolean(
    hasSelectedPapers &&
    arenaProcessedA?.paper_id &&
    arenaProcessedB?.paper_id &&
    arenaProcessedA?.source_url === urlA &&
    arenaProcessedB?.source_url === urlB
  )

  useEffect(() => {
    if (hasSelectedPapers && !isProcessedSynced && !arenaIsProcessing) {
      processArenaPapers()
    }
  }, [hasSelectedPapers, isProcessedSynced, arenaIsProcessing, processArenaPapers])

  useEffect(() => {
    if (arenaTurns.length > 0) {
      bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
    }
  }, [arenaTurns])

  const canStart = isProcessedSynced && !arenaDebateStarted

  return (
    <div className="min-h-screen px-4 py-6">
      <div className="max-w-6xl mx-auto space-y-5">

        {/* ── Page Header ─────────────────────────────────────── */}
        <motion.div initial={{ opacity: 0, x: -20 }} animate={{ opacity: 1, x: 0 }} className="text-center">
          <div
            className="inline-flex items-center gap-2 px-5 py-1.5 rounded-full mb-4 text-xs font-mono font-bold text-amber-brand uppercase tracking-widest"
            style={{
              background: 'var(--bg-skeuo)',
              boxShadow: 'inset 2px 2px 5px var(--shadow-dark), inset -2px -2px 5px var(--shadow-light)',
            }}
          >
            <Swords size={13} /> Debate Arena
          </div>
          <h1 className="font-display text-4xl font-black tracking-tighter text-ink dark:text-cream mb-2">
            Paper vs Paper
          </h1>
          <p className="text-ink/50 dark:text-cream/40 text-sm font-medium max-w-sm mx-auto">
            Select two research papers from the Search tab. AI agents will debate them across 3 structured rounds.
          </p>
        </motion.div>

        {/* ── Error ─────────────────────────────────────────────── */}
        {arenaError && (
          <div
            className="px-4 py-3 rounded-2xl text-sm font-mono text-red-400 max-w-2xl mx-auto"
            style={{ background: 'rgba(239,68,68,0.06)', boxShadow: 'inset 2px 2px 4px rgba(239,68,68,0.08)' }}
          >
            ⚠ {arenaError}
          </div>
        )}

        {/* ── Gate: Require 2 papers selected from Search tab ──── */}
        {!hasSelectedPapers && (
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            className="skeuo-card p-10 rounded-[3rem] text-center max-w-2xl mx-auto space-y-6"
          >
            <div
              className="w-16 h-16 rounded-2xl flex items-center justify-center mx-auto"
              style={{
                background: 'var(--bg-skeuo)',
                boxShadow: 'inset 4px 4px 8px var(--shadow-dark), inset -4px -4px 8px var(--shadow-light)',
              }}
            >
              <Search size={28} className="text-amber-brand" />
            </div>

            <div>
              <h3 className="text-xl font-black text-ink dark:text-cream mb-2">
                Select Papers from Search Tab
              </h3>
              <p className="text-xs font-mono text-ink/50 dark:text-cream/45 leading-relaxed max-w-md mx-auto">
                To access the Debate Arena, select both Paper A and Paper B from the Search tab using the Arena slot buttons.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-left">
              {[
                { slot: 'A', paper: arenaPaperA, color: '#f5a623' },
                { slot: 'B', paper: arenaPaperB, color: '#8b5cf6' },
              ].map(({ slot, paper, color }) => (
                <div
                  key={slot}
                  className="px-4 py-3 rounded-2xl flex items-center gap-3"
                  style={{
                    background: 'var(--bg-skeuo)',
                    boxShadow: 'inset 2px 2px 5px var(--shadow-dark), inset -2px -2px 5px var(--shadow-light)',
                  }}
                >
                  <span
                    className="w-6 h-6 rounded-lg flex items-center justify-center text-[11px] font-black flex-shrink-0"
                    style={{ background: color, color: slot === 'A' ? '#1a1a1a' : '#fff' }}
                  >
                    {slot}
                  </span>
                  <span className="text-xs font-mono truncate flex-1 text-ink/70 dark:text-cream/70">
                    {paper ? paper.title : 'Not selected yet'}
                  </span>
                  {paper && <CheckCircle2 size={14} className="text-green-500 flex-shrink-0" />}
                </div>
              ))}
            </div>

            <motion.button
              whileHover={{ y: -2 }}
              whileTap={{ scale: 0.97 }}
              onClick={() => navigate('/search')}
              className="inline-flex items-center justify-center gap-2 px-7 py-3.5 rounded-2xl font-black text-sm text-ink"
              style={{
                background: 'linear-gradient(145deg, #ffb833, #dd9520)',
                boxShadow: '4px 4px 8px var(--shadow-dark), -4px -4px 8px var(--shadow-light)',
              }}
            >
              Go to Search Tab <ArrowRight size={16} />
            </motion.button>
          </motion.div>
        )}

        {/* ── Processing Selected Papers ───────────────────────── */}
        {hasSelectedPapers && !isProcessedSynced && (
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            className="skeuo-card p-10 rounded-[3rem] text-center max-w-2xl mx-auto"
          >
            <div className="flex flex-col items-center justify-center py-6 gap-4">
              <motion.div animate={{ rotate: 360 }} transition={{ repeat: Infinity, duration: 1, ease: 'linear' }}>
                <Loader2 size={38} className="text-amber-brand" />
              </motion.div>
              <p className="text-sm font-bold text-ink dark:text-cream">
                Preparing selected papers for Arena…
              </p>
              <p className="text-xs font-mono text-ink/50 dark:text-cream/40 max-w-md truncate">
                {arenaPaperA.title} vs {arenaPaperB.title}
              </p>
              {arenaError && (
                <button
                  onClick={() => processArenaPapers()}
                  className="mt-2 px-5 py-2 rounded-xl text-xs font-bold text-ink"
                  style={{ background: 'linear-gradient(145deg, #ffb833, #dd9520)' }}
                >
                  Retry Processing
                </button>
              )}
            </div>
          </motion.div>
        )}

        {/* ── Perspective & Controls ────────────────────────── */}
        {isProcessedSynced && (
          <motion.div
            initial={{ opacity: 0, scale: 0.95 }}
            animate={{ opacity: 1, scale: 1 }}
            className="skeuo-card p-4 rounded-3xl"
          >
            <div className="flex flex-col md:flex-row gap-4 items-center">
              <div
                className="flex-1 relative flex items-center rounded-2xl w-full p-1 px-4"
                style={{
                  background: 'var(--bg-skeuo)',
                  boxShadow: 'inset 3px 3px 6px var(--shadow-dark), inset -3px -3px 6px var(--shadow-light)',
                }}
              >
                <input
                  type="text"
                  value={arenaPerspective}
                  onChange={e => setArenaPerspective(e.target.value)}
                  placeholder="Enter a perspective (e.g. ethical implications, deployment)..."
                  className="w-full bg-transparent text-sm py-2 font-bold focus:outline-none placeholder-ink/30 dark:placeholder-cream/30 text-ink dark:text-cream"
                />
              </div>

              <div className="flex items-center gap-3 w-full md:w-auto">
                <motion.button
                  whileHover={canStart || arenaDebateFinished ? { y: -1 } : {}}
                  whileTap={canStart || arenaDebateFinished ? { scale: 0.97 } : {}}
                  onClick={() => startArenaDebate(arenaDebateFinished)}
                  disabled={(!canStart && !arenaDebateFinished) || arenaDebateStarted}
                  className={`flex items-center justify-center gap-2 px-6 py-3 rounded-2xl font-black text-sm transition-all ${arenaDebateStarted ? 'opacity-40 cursor-not-allowed' : ''}`}
                  style={{
                    background: 'linear-gradient(145deg, #ffb833, #dd9520)',
                    boxShadow: '4px 4px 8px var(--shadow-dark), -4px -4px 8px var(--shadow-light)',
                    color: '#1a1a1a',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {arenaDebateStarted ? (
                    <>
                      <motion.div animate={{ rotate: 360 }} transition={{ repeat: Infinity, duration: 1, ease: 'linear' }}>
                        <Loader2 size={16} />
                      </motion.div>
                      Debating…
                    </>
                  ) : (
                    <>
                      <Swords size={16} /> {arenaDebateFinished ? 'Restart Debate' : 'Start Debate'}
                    </>
                  )}
                </motion.button>

                <motion.button
                  whileHover={{ y: -1 }}
                  whileTap={{ scale: 0.97 }}
                  onClick={clearArenaPapers}
                  className="px-5 py-3 rounded-2xl font-bold text-sm text-ink/50 dark:text-cream/70 hover:text-red-400 transition-colors"
                  style={{
                    background: 'var(--bg-skeuo)',
                    boxShadow: '4px 4px 8px var(--shadow-dark), -4px -4px 8px var(--shadow-light)',
                    whiteSpace: 'nowrap',
                  }}
                >
                  Reinitialise Arena
                </motion.button>
              </div>
            </div>
          </motion.div>
        )}

        {/* ── Main Debate Card ────────────────────────────────── */}
        {isProcessedSynced && (arenaTurns.length > 0 || arenaDebateStarted) && (
          <motion.div
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            className="skeuo-card rounded-[2rem] overflow-hidden"
          >
            {/* Header: Paper A VS Paper B */}
            <div className="px-5 py-4 skeuo-inset-strip flex items-center justify-center gap-4 md:gap-6 border-b border-white/5">
              <div className="flex items-center gap-2">
                <span className="w-6 h-6 rounded-lg flex items-center justify-center text-[11px] font-black" style={{ background: 'linear-gradient(145deg, #f5a623, #d98810)', color: '#1a1a1a', boxShadow: '2px 2px 4px var(--shadow-dark)' }}>A</span>
                <span className="text-sm font-bold text-ink dark:text-cream max-w-[150px] md:max-w-xs truncate">{arenaProcessedA.title}</span>
              </div>
              <span className="text-xs font-black text-ink/30 dark:text-cream/20">VS</span>
              <div className="flex items-center gap-2">
                <span className="w-6 h-6 rounded-lg flex items-center justify-center text-[11px] font-black" style={{ background: 'linear-gradient(145deg, #8b5cf6, #7046c8)', color: '#fff', boxShadow: '2px 2px 4px var(--shadow-dark)' }}>B</span>
                <span className="text-sm font-bold text-ink dark:text-cream max-w-[150px] md:max-w-xs truncate">{arenaProcessedB.title}</span>
              </div>
            </div>

            {/* Turns */}
            <div className="p-5 space-y-3 max-h-[60vh] overflow-y-auto">
              <AnimatePresence initial={false}>
                {arenaTurns.map((turn, i) => (
                  <motion.div
                    key={i}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.2 }}
                  >
                    {(i === 0 || arenaTurns[i - 1].round !== turn.round) && (
                      <RoundBadge round={turn.round} speaker={turn.speaker} topic={turn.topic} />
                    )}
                    <div className="mt-2">
                      <DebateTurn
                        speaker={turn.speaker}
                        content={turn.content}
                        isStreaming={!turn.done && i === arenaTurns.length - 1 && arenaDebateStarted}
                      />
                    </div>
                  </motion.div>
                ))}
              </AnimatePresence>
              <div ref={bottomRef} />
            </div>
          </motion.div>
        )}

        {/* ── Verdict ───────────────────────────────────────────── */}
        {isProcessedSynced && arenaDebateFinished && arenaWinner && (
          <VerdictCard
            winner={arenaWinner}
            paperA={arenaProcessedA}
            paperB={arenaProcessedB}
          />
        )}

      </div>
    </div>
  )
}
