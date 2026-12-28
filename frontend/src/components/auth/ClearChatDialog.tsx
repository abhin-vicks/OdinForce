import { X } from 'lucide-react'

interface ClearChatDialogProps {
  open: boolean
  onClear: () => void
  onLogin: () => void
  onClose: () => void
}

function ClearChatDialog({ open, onClear, onLogin, onClose }: ClearChatDialogProps) {
  if (!open) return null

  return (
    <div className="auth-overlay clear-chat-overlay" role="presentation" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose()
    }}>
      <section className="auth-dialog clear-chat-dialog" role="alertdialog" aria-modal="true" aria-labelledby="clear-chat-title">
        <button className="auth-close" type="button" onClick={onClose} aria-label="Close dialog"><X size={18} /></button>
        <h2 id="clear-chat-title">Clear current chat?</h2>
        <p className="auth-description">To start a new chat, your current conversation will be discarded. Sign up or log in to save chats.</p>
        <div className="clear-chat-actions">
          <button className="auth-primary-button clear-chat-confirm" type="button" onClick={onClear}>Clear chat</button>
          <button className="clear-chat-login" type="button" onClick={onLogin}>Log in</button>
        </div>
      </section>
    </div>
  )
}

export default ClearChatDialog
