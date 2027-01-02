import {
  MessageSquare,
  Plus,
  Search,
  Settings,
  UserRound,
  Zap,
} from 'lucide-react'

import type { AuthSession, ConversationSummary } from '../../services/chat'

interface SidebarProps {
  isOpen: boolean
  conversations: ConversationSummary[]
  activeConversationId: string | null
  session: AuthSession
  onNewChat: () => void
  onSelectConversation: (conversationId: string) => void
  onAccountClick: () => void
  onClose: () => void
}

function Sidebar({
  isOpen,
  conversations,
  activeConversationId,
  session,
  onNewChat,
  onSelectConversation,
  onAccountClick,
  onClose,
}: SidebarProps) {
  const profileName = session.is_guest
    ? 'Guest session'
    : session.display_name || 'Your account'
  const profileDescription = session.is_guest
    ? 'Save conversations with an account'
    : session.email || 'Signed in'

  return (
    <aside
      className="sidebar"
      id="odinforce-sidebar"
      aria-hidden={!isOpen}
      inert={!isOpen}
    >
      <div className="sidebar-brand">
        <div className="brand-mark">
          <Zap size={24} strokeWidth={2.4} fill="currentColor" />
        </div>
        <div className="brand-copy">
          <span className="brand-name">ODINFORCE</span>
          <span className="brand-caption">UNIVERSE INTELLIGENCE</span>
        </div>
      </div>

      <div className="sidebar-section">
        <button
          className="sidebar-action active"
          onClick={() => {
            onNewChat()
            onClose()
          }}
          type="button"
        >
          <Plus size={17} />
          <span>New conversation</span>
        </button>
      </div>

      {!session.is_guest && <div className="sidebar-section conversation-section">
        <div className="section-heading">
          <span className="sidebar-label">RECENT CONVERSATIONS</span>
          <button className="icon-button" aria-label="Search conversations" type="button">
            <Search size={15} />
          </button>
        </div>

        <div className="conversation-list">
          {conversations.length === 0 ? (
            <p className="empty-conversations">Your conversations will appear here.</p>
          ) : (
            conversations.map((conversation) => (
              <button
                className={`conversation-item ${activeConversationId === conversation.id ? 'selected' : ''}`}
                key={conversation.id}
                onClick={() => {
                  onSelectConversation(conversation.id)
                  onClose()
                }}
                title={conversation.title}
                type="button"
              >
                <MessageSquare size={15} />
                <span>{conversation.title}</span>
              </button>
            ))
          )}
        </div>
      </div>}

      <div className="sidebar-bottom">
        <button className="sidebar-action" type="button">
          <Settings size={17} />
          <span>Settings</span>
        </button>

        <button
          className="user-profile"
          onClick={() => {
            onAccountClick()
            onClose()
          }}
          type="button"
        >
          <div className="avatar">
            {session.is_guest ? <UserRound size={17} /> : <span>{(session.display_name || session.email || 'U').slice(0, 1).toUpperCase()}</span>}
          </div>
          <div className="profile-copy">
            <strong>{profileName}</strong>
            <span>{profileDescription}</span>
          </div>
          <Zap size={15} className="profile-sparkle" />
        </button>
      </div>
    </aside>
  )
}

export default Sidebar
