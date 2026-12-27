
import { useState } from 'react'
import {
  Atom,
  ChevronDown,
  ChevronUp,
  Copy,
  FileText,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
} from 'lucide-react'

export interface ChatSource {
  chunk_id: string
  document_id: string
  chunk_index: number
  score: number
  text: string
}

export interface ChatMessageData {
  id: string
  role: 'user' | 'assistant'
  content: string
  sources?: ChatSource[]
}

interface ChatMessageProps {
  message: ChatMessageData
}

function ChatMessage({ message }: ChatMessageProps) {
  const [sourcesOpen, setSourcesOpen] = useState(false)
  const isAssistant = message.role === 'assistant'

  async function copyMessage() {
    await navigator.clipboard.writeText(message.content)
  }

  return (
    <article className={`message-row ${isAssistant ? 'assistant' : 'user'}`}>
      {isAssistant && (
        <div className="message-avatar assistant-avatar">
          <Atom size={18} />
        </div>
      )}

      <div className="message-body">
        <div className="message-author">
          {isAssistant ? 'OdinForce' : 'You'}
          {isAssistant && (
            <span className="response-label">
              <Sparkles size={11} />
              AI RESPONSE
            </span>
          )}
        </div>

        <div className="message-content">{message.content}</div>

        {isAssistant && (
          <>
            {message.sources && message.sources.length > 0 && (
              <div className="message-sources">
                <button
                  className="sources-toggle"
                  onClick={() => setSourcesOpen(!sourcesOpen)}
                  aria-expanded={sourcesOpen}
                >
                  <FileText size={15} />
                  <span>
                    {message.sources.length} source
                    {message.sources.length === 1 ? '' : 's'}
                  </span>
                  {sourcesOpen ? (
                    <ChevronUp size={15} />
                  ) : (
                    <ChevronDown size={15} />
                  )}
                </button>

                {sourcesOpen && (
                  <div className="sources-list">
                    {message.sources.map((source, index) => (
                      <div className="source-card" key={source.chunk_id}>
                        <div className="source-card-header">
                          <span>Source {index + 1}</span>
                          <span className="source-score">
                            Similarity: {(source.score * 100).toFixed(1)}%
                          </span>
                        </div>
                        <p>{source.text}</p>
                        <span className="source-metadata">
                          Document chunk {source.chunk_index + 1}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            <div className="message-actions">
              <button
                className="icon-button"
                onClick={copyMessage}
                aria-label="Copy response"
                title="Copy response"
              >
                <Copy size={14} />
              </button>
              <button
                className="icon-button"
                aria-label="Good response"
                title="Good response"
              >
                <ThumbsUp size={14} />
              </button>
              <button
                className="icon-button"
                aria-label="Bad response"
                title="Bad response"
              >
                <ThumbsDown size={14} />
              </button>
            </div>
          </>
        )}
      </div>
    </article>
  )
}

export default ChatMessage
