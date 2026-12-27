
import {
    Atom,
    Compass,
    FolderOpen,
    MessageSquare,
    Plus,
    Search,
    Settings,
    Sparkles,
    WandSparkles,
  } from 'lucide-react'
  
  import type { ConversationSummary } from '../../services/chat'
  
  interface SidebarProps {
    conversations: ConversationSummary[]
    activeConversationId: string | null
    onNewChat: () => void
    onSelectConversation: (conversationId: string) => void
  }
  
  function Sidebar({
    conversations,
    activeConversationId,
    onNewChat,
    onSelectConversation,
  }: SidebarProps) {
    return (
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark">
            <Atom size={23} strokeWidth={1.8} />
          </div>
  
          <div className="brand-copy">
            <span className="brand-name">ODINFORCE</span>
            <span className="brand-caption">UNIVERSE INTELLIGENCE</span>
          </div>
        </div>
  
        <div className="sidebar-section">
          <span className="sidebar-label">WORKSPACE</span>
  
          <button className="sidebar-action active" onClick={onNewChat}>
            <Plus size={17} />
            <span>New conversation</span>
            <span className="shortcut">⌘ K</span>
          </button>
  
          <button className="sidebar-action">
            <Compass size={17} />
            <span>Explore universe</span>
          </button>
  
          <button className="sidebar-action">
            <FolderOpen size={17} />
            <span>Knowledge library</span>
          </button>
        </div>
  
        <div className="sidebar-section conversation-section">
          <div className="section-heading">
            <span className="sidebar-label">RECENT CONVERSATIONS</span>
  
            <button className="icon-button" aria-label="Search conversations">
              <Search size={15} />
            </button>
          </div>
  
          <div className="conversation-list">
            {conversations.length === 0 ? (
              <p className="empty-conversations">
                Your conversations will appear here.
              </p>
            ) : (
              conversations.map((conversation) => (
                <button
                  className={`conversation-item ${
                    activeConversationId === conversation.id ? 'selected' : ''
                  }`}
                  key={conversation.id}
                  onClick={() => onSelectConversation(conversation.id)}
                  title={conversation.title}
                >
                  <MessageSquare size={15} />
                  <span>{conversation.title}</span>
                </button>
              ))
            )}
          </div>
        </div>
  
        <div className="sidebar-bottom">
          <div className="sidebar-tip">
            <div className="tip-icon">
              <WandSparkles size={17} />
            </div>
  
            <div>
              <strong>Knowledge, connected.</strong>
              <p>Explore stories across the multiverse.</p>
            </div>
          </div>
  
          <button className="sidebar-action">
            <Settings size={17} />
            <span>Settings</span>
          </button>
  
          <div className="user-profile">
            <div className="avatar">O</div>
  
            <div className="profile-copy">
              <strong>Explorer</strong>
              <span>Personal workspace</span>
            </div>
  
            <Sparkles size={16} className="profile-sparkle" />
          </div>
        </div>
      </aside>
    )
  }
  
  export default Sidebar
  