
import { Bell, ChevronRight, Command, PanelLeft, Sparkles } from 'lucide-react'

interface HeaderProps {
  activeUniverse: 'All' | 'Marvel' | 'DC'
  sidebarOpen: boolean
  onToggleSidebar: () => void
}

function Header({
  activeUniverse,
  sidebarOpen,
  onToggleSidebar,
}: HeaderProps) {
  return (
    <header className="app-header">
      <div className="header-left">
        <button
          className="icon-button header-menu-button"
          onClick={onToggleSidebar}
          aria-label={sidebarOpen ? 'Close sidebar' : 'Open sidebar'}
        >
          <PanelLeft size={19} />
        </button>

        <div className="breadcrumb">
          <span>Workspace</span>
          <ChevronRight size={14} />
          <strong>{activeUniverse} Universe</strong>
        </div>
      </div>

      <div className="header-right">
        <div className="model-indicator">
          <span className="status-dot" />
          <span>OdinForce AI</span>
          <Sparkles size={14} />
        </div>

        <button className="icon-button" aria-label="Notifications">
          <Bell size={18} />
        </button>

        <div className="header-divider" />

        <button className="command-button" aria-label="Keyboard shortcuts">
          <Command size={14} />
          <span>K</span>
        </button>
      </div>
    </header>
  )
}

export default Header
