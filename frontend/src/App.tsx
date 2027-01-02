import { useEffect, useState } from 'react'
import './App.css'

import Sidebar from './components/layout/Sidebar'
import Header from './components/layout/Header'
import WelcomeScreen from './components/chat/WelcomeScreen'
import ChatMessage, { type ChatMessageData } from './components/chat/ChatMessage'
import ChatInput from './components/chat/ChatInput'
import ActivityIndicator, { type ActivityUpdate } from './components/chat/ActivityIndicator'
import AuthDialog from './components/auth/AuthDialog'
import ClearChatDialog from './components/auth/ClearChatDialog'

import {
  createConversation,
  sendConversationMessageStream,
  sendGuestMessageStream,
  listConversations,
  getConversation,
  getAuthSession,
  logout,
  type AuthSession,
  type ConversationSummary,
} from './services/chat'

function App() {
  const [sidebarOpen, setSidebarOpen] = useState(
    () => !window.matchMedia('(max-width: 640px)').matches,
  )

  useEffect(() => {
    const mediaQuery = window.matchMedia('(max-width: 640px)')
    const handleViewportChange = (event: MediaQueryListEvent) => {
      setSidebarOpen(!event.matches)
    }

    mediaQuery.addEventListener('change', handleViewportChange)
    return () => mediaQuery.removeEventListener('change', handleViewportChange)
  }, [])

  const closeMobileSidebar = () => {
    if (window.matchMedia('(max-width: 640px)').matches) {
      setSidebarOpen(false)
    }
  }
  const [messages, setMessages] = useState<ChatMessageData[]>([])
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [session, setSession] = useState<AuthSession | null>(null)
  const [authOpen, setAuthOpen] = useState(false)
  const [clearChatOpen, setClearChatOpen] = useState(false)
  const [isBootstrapping, setIsBootstrapping] = useState(true)
  const [isLoading, setIsLoading] = useState(false)
  const [activity, setActivity] = useState<ActivityUpdate[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    async function initialize() {
      try {
        const currentSession = await getAuthSession()
        if (cancelled) return
        setSession(currentSession)
        const result = currentSession.is_guest ? [] : await listConversations()
        if (!cancelled) setConversations(result)
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Unable to initialize OdinForce.')
      } finally {
        if (!cancelled) setIsBootstrapping(false)
      }
    }
    void initialize()
    return () => { cancelled = true }
  }, [])

  const clearCurrentChat = () => {
    setMessages([])
    setConversationId(null)
    setError(null)
    setActivity([])
    setClearChatOpen(false)
  }

  const handleNewChat = () => {
    if (isLoading) return
    if (session?.is_guest && messages.length > 0) {
      setClearChatOpen(true)
      return
    }
    clearCurrentChat()
  }

  const refreshConversations = async () => {
    if (session?.is_guest) {
      setConversations([])
      return
    }
    try { setConversations(await listConversations()) } catch { /* do not invalidate a completed answer */ }
  }

  const handleSelectConversation = async (id: string) => {
    if (session?.is_guest) return
    setIsLoading(true)
    setError(null)
    setActivity([{ id: 'loading-history', label: 'Loading conversation', detail: 'Restoring this conversation and its saved sources.', state: 'running' }])
    try {
      const conversation = await getConversation(id)
      setConversationId(conversation.id)
      setMessages(conversation.messages.map((message) => ({
        id: message.id,
        role: message.role,
        content: message.content,
        sources: message.sources,
      })))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load this conversation.')
    } finally {
      setIsLoading(false)
      setActivity([])
    }
  }

  const handleSendMessage = async (content: string) => {
    if (!session || isBootstrapping || isLoading) return
    const userMessage: ChatMessageData = { id: crypto.randomUUID(), role: 'user', content }
    setMessages((current) => [...current, userMessage])
    setError(null)
    setIsLoading(true)
    setActivity([{ id: 'starting', label: 'Starting conversation', detail: session?.is_guest ? 'Preparing a temporary guest chat.' : 'Saving your question to your account.', state: 'running' }])

    try {
      const updateActivity = (event: ActivityUpdate) => setActivity((current) => {
        const existingIndex = current.findIndex((item) => item.id === event.id)
        if (existingIndex === -1) return [...current.filter((item) => item.id !== 'starting'), event]
        return current.map((item, index) => index === existingIndex ? event : item)
      })

      if (session?.is_guest) {
        const history = messages.slice(-10).map((item) => ({ role: item.role, content: item.content }))
        const response = await sendGuestMessageStream(content, history, updateActivity)
        const assistantMessage: ChatMessageData = {
          id: crypto.randomUUID(),
          role: 'assistant',
          content: response.answer,
          sources: response.sources,
        }
        setMessages((current) => [...current, assistantMessage])
      } else {
        let currentConversationId = conversationId
        if (!currentConversationId) {
          const conversation = await createConversation()
          currentConversationId = conversation.id
          setConversationId(conversation.id)
          setConversations((current) => [conversation, ...current.filter((item) => item.id !== conversation.id)])
        }
        const response = await sendConversationMessageStream(currentConversationId, content, updateActivity)
        const assistantMessage: ChatMessageData = {
          id: response.id,
          role: response.role,
          content: response.content,
          sources: response.sources,
        }
        setMessages((current) => [...current, assistantMessage])
        await refreshConversations()
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong while generating the answer.')
      await refreshConversations()
    } finally {
      setIsLoading(false)
      setActivity([])
    }
  }

  const handleAuthSuccess = async (nextSession: AuthSession) => {
    // Guest chat is temporary and is never silently transferred to a new account.
    clearCurrentChat()
    setSession(nextSession)
    setAuthOpen(false)
    setError(null)
    try { setConversations(await listConversations()) } catch { setConversations([]) }
  }

  const handleLogout = async () => {
    await logout()
    const guestSession = await getAuthSession()
    setSession(guestSession)
    setMessages([])
    setConversationId(null)
    setConversations([])
  }

  const handleSuggestionClick = (question: string) => { void handleSendMessage(question) }

  return (
    <div className={`app-shell ${sidebarOpen ? 'sidebar-open' : 'sidebar-collapsed'}`}>
      {session && (
        <Sidebar
          isOpen={sidebarOpen}
          conversations={conversations}
          activeConversationId={conversationId}
          session={session}
          onNewChat={handleNewChat}
          onSelectConversation={handleSelectConversation}
          onAccountClick={() => setAuthOpen(true)}
          onClose={closeMobileSidebar}
        />
      )}

      {session && sidebarOpen && (
        <button
          className="sidebar-backdrop"
          type="button"
          aria-label="Close sidebar"
          onClick={closeMobileSidebar}
        />
      )}

      <main className="main-panel">
        <Header sidebarOpen={sidebarOpen} onToggleSidebar={() => setSidebarOpen((open) => !open)} />

        <div className="chat-workspace">
          {messages.length === 0 ? (
            <>
              {error && <div className="chat-error" role="alert"><strong>Unable to load OdinForce</strong><span>{error}</span></div>}
              <WelcomeScreen activeUniverse="All" onSuggestionClick={handleSuggestionClick} />
            </>
          ) : (
            <div className="chat-messages">
              {messages.map((message) => <ChatMessage key={message.id} message={message} />)}
              {isLoading && <ActivityIndicator events={activity} />}
              {error && <div className="chat-error" role="alert"><strong>Unable to generate a response</strong><span>{error}</span></div>}
            </div>
          )}
        </div>

        <ChatInput
          onSend={(message) => { void handleSendMessage(message) }}
          isLoading={isLoading}
          disabled={isBootstrapping || !session}
        />
      </main>

      <ClearChatDialog
        open={clearChatOpen}
        onClear={clearCurrentChat}
        onLogin={() => { setClearChatOpen(false); setAuthOpen(true) }}
        onClose={() => setClearChatOpen(false)}
      />

      <AuthDialog
        open={authOpen}
        session={session}
        onClose={() => setAuthOpen(false)}
        onAuthenticated={handleAuthSuccess}
        onLogout={handleLogout}
      />
    </div>
  )
}

export default App
