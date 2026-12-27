import { useState, type FormEvent, type KeyboardEvent } from 'react'
import { ArrowUp, Paperclip, Sparkles } from 'lucide-react'

interface ChatInputProps {
  onSend: (message: string) => void
  isLoading: boolean
  disabled?: boolean
}

function ChatInput({
  onSend,
  isLoading,
  disabled = false,
}: ChatInputProps) {
  const [message, setMessage] = useState('')

  const canSend = message.trim().length > 0 && !isLoading && !disabled

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()

    if (!canSend) return

    onSend(message.trim())
    setMessage('')
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      event.currentTarget.form?.requestSubmit()
    }
  }

  return (
    <div className="chat-input-wrapper">
      <form className="chat-input-container" onSubmit={handleSubmit}>
        <textarea
          className="chat-input"
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask anything about Marvel or DC..."
          rows={1}
          disabled={disabled || isLoading}
        />

        <div className="chat-input-toolbar">
          <div className="chat-input-tools">
            <button
              type="button"
              className="chat-tool-button"
              aria-label="Attach a file"
              disabled
              title="File attachments coming soon"
            >
              <Paperclip size={17} />
            </button>

            <span className="chat-input-hint">
              <Sparkles size={13} />
              Answers grounded in your knowledge base
            </span>
          </div>

          <button
            type="submit"
            className="chat-send-button"
            disabled={!canSend}
            aria-label="Send message"
          >
            {isLoading ? (
              <span className="chat-send-loader" />
            ) : (
              <ArrowUp size={19} />
            )}
          </button>
        </div>
      </form>

      <p className="chat-input-disclaimer">
        OdinForce can make mistakes. Verify important information with sources.
      </p>
    </div>
  )
}

export default ChatInput