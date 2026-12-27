
import { useEffect, useState } from 'react'
import './App.css'

import Sidebar from './components/layout/Sidebar'
import Header from './components/layout/Header'
import WelcomeScreen from './components/chat/WelcomeScreen'
import ChatMessage, {
  type ChatMessageData,
} from './components/chat/ChatMessage'
import ChatInput from './components/chat/ChatInput'

import {
  createConversation,
  sendConversationMessage,
  listConversations,
  getConversation,
  type ConversationSummary,
} from './services/chat'

function App() {
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [messages, setMessages] = useState<ChatMessageData[]>([])
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Load saved conversations when the application starts.
  useEffect(() => {
    let cancelled = false

    async function loadConversations() {
      try {
        const result = await listConversations()

        if (!cancelled) {
          setConversations(result)
        }
      } catch (err) {
        if (!cancelled) {
          setError(
            err instanceof Error
              ? err.message
              : 'Unable to load conversation history.',
          )
        }
      }
    }

    void loadConversations()

    return () => {
      cancelled = true
    }
  }, [])

  // Start a fresh conversation.
  const handleNewChat = () => {
    setMessages([])
    setConversationId(null)
    setError(null)
  }

  // Refresh sidebar history.
  const refreshConversations = async () => {
    try {
      const result = await listConversations()
      setConversations(result)
    } catch {
      // A history refresh failure should not invalidate a successful chat.
    }
  }

  // Load an existing conversation and its messages.
  const handleSelectConversation = async (id: string) => {
    setIsLoading(true)
    setError(null)

    try {
      const conversation = await getConversation(id)

      setConversationId(conversation.id)

      const restoredMessages: ChatMessageData[] =
        conversation.messages.map((message) => ({
          id: message.id,
          role: message.role,
          content: message.content,
          sources: message.sources,
        }))

      setMessages(restoredMessages)
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Unable to load this conversation.',
      )
    } finally {
      setIsLoading(false)
    }
  }

  // Send a question within the current conversation.
  const handleSendMessage = async (content: string) => {
    const userMessage: ChatMessageData = {
      id: crypto.randomUUID(),
      role: 'user',
      content,
    }

    setMessages((currentMessages) => [
      ...currentMessages,
      userMessage,
    ])

    setError(null)
    setIsLoading(true)

    let currentConversationId = conversationId

    try {
      // Create a conversation when this is the first message.
      if (!currentConversationId) {
        const conversation = await createConversation()

        currentConversationId = conversation.id
        setConversationId(conversation.id)

        setConversations((current) => [
          conversation,
          ...current.filter((item) => item.id !== conversation.id),
        ])
      }

      // Send the question through the persistent conversation API.
      const response = await sendConversationMessage(
        currentConversationId,
        content,
      )

      const assistantMessage: ChatMessageData = {
        id: response.id,
        role: response.role,
        content: response.content,
        sources: response.sources,
      }

      setMessages((currentMessages) => [
        ...currentMessages,
        assistantMessage,
      ])

      // Refresh conversation titles and ordering in the sidebar.
      await refreshConversations()
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Something went wrong while generating the answer.',
      )

      // The user's question may already have been saved.
      await refreshConversations()
    } finally {
      setIsLoading(false)
    }
  }

  const handleSuggestionClick = (question: string) => {
    void handleSendMessage(question)
  }

  return (
    <div className="app-shell">
      {sidebarOpen && (
        <Sidebar
          conversations={conversations}
          activeConversationId={conversationId}
          onNewChat={handleNewChat}
          onSelectConversation={handleSelectConversation}
        />
      )}

      <main className="main-panel">
        <Header
          activeUniverse="All"
          sidebarOpen={sidebarOpen}
          onToggleSidebar={() => setSidebarOpen((open) => !open)}
        />

        <div className="chat-workspace">
          {messages.length === 0 ? (
            <>
              {error && (
                <div className="chat-error" role="alert">
                  <strong>Unable to load conversation</strong>
                  <span>{error}</span>
                </div>
              )}

              <WelcomeScreen
                activeUniverse="All"
                onSuggestionClick={handleSuggestionClick}
              />
            </>
          ) : (
            <div className="chat-messages">
              {messages.map((message) => (
                <ChatMessage
                  key={message.id}
                  message={message}
                />
              ))}

              {error && (
                <div className="chat-error" role="alert">
                  <strong>Unable to generate a response</strong>
                  <span>{error}</span>
                </div>
              )}
            </div>
          )}
        </div>

        <ChatInput
          onSend={(message) => {
            void handleSendMessage(message)
          }}
          isLoading={isLoading}
        />
      </main>
    </div>
  )
}

export default App
