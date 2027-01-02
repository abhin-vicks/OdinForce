import { PanelLeft, Sparkles } from 'lucide-react'

interface HeaderProps {
  sidebarOpen: boolean
  onToggleSidebar: () => void
}

function Header({ sidebarOpen, onToggleSidebar }: HeaderProps) {
  return (
    <header className="app-header">
      <div className="header-left">
        <button
          className="icon-button header-menu-button"
          onClick={onToggleSidebar}
          aria-label={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
          aria-expanded={sidebarOpen}
          aria-controls="odinforce-sidebar"
          title={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
          type="button"
        >
          <PanelLeft size={19} />
        </button>
      </div>

      <div className="header-right">
        <div className="model-indicator">
          <span className="status-dot" />
          <span>OdinForce AI</span>
          <Sparkles size={14} />
        </div>
      </div>
    </header>
  )
}

export default Header
