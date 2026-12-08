import { useMemo, memo } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'

// Stable plugin references to prevent pipeline re-initialization on re-renders
const remarkPlugins = [remarkGfm, remarkMath]
const rehypePlugins = [[rehypeKatex, { throwOnError: false }]]

/**
 * Preprocesses LaTeX math delimiters in LLM output:
 * - Converts \[ ... \] to $$ ... $$ (display math)
 * - Converts \( ... \) to $ ... $ (inline math)
 * Preserves code blocks and inline code spans untouched.
 */
export function preprocessLaTeX(content) {
  if (!content) return ''
  const parts = content.split(/(```[\s\S]*?```|`[^`\n]*`)/g)
  return parts
    .map((part, index) => {
      if (index % 2 === 1) return part
      return part
        .replace(/\\\[([\s\S]*?)\\\]/g, (_, eq) => `\n$$\n${eq.trim()}\n$$\n`)
        .replace(/\\\(([\s\S]*?)\\\)/g, (_, eq) => `$${eq.trim()}$`)
    })
    .join('')
}

const MarkdownContent = memo(function MarkdownContent({ content }) {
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

export default MarkdownContent
