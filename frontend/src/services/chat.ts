const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

let csrfToken: string | null = null
let authSessionPromise: Promise<AuthSession> | null = null

export interface ChatApiSource {
  chunk_id: string
  document_id: string
  chunk_index: number
  score: number
  text: string
  document_title?: string | null
  source_uri?: string | null
  media_type?: string | null
  start_seconds?: number | null
  end_seconds?: number | null
  timestamp_url?: string | null
}

export interface ChatApiResponse {
  answer: string
  sources: ChatApiSource[]
}

export interface ConversationSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
}

export interface ConversationMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  sources: ChatApiSource[]
  created_at: string
}

export interface ConversationDetail extends ConversationSummary {
  messages: ConversationMessage[]
}

export interface AuthSession {
  user_id: string
  email: string | null
  display_name: string | null
  is_guest: boolean
  csrf_token: string
}

export interface ActivityUpdate {
  id: string
  label: string
  detail: string
  state: 'running' | 'completed' | 'failed'
}

async function apiRequest<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  let response: Response
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (method !== 'GET' && csrfToken) headers['X-CSRF-Token'] = csrfToken

  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      credentials: 'include',
      ...(body !== undefined && { body: JSON.stringify(body) }),
    })
  } catch {
    throw new Error('Unable to connect to OdinForce. Check whether the backend is running.')
  }

  if (!response.ok) {
    let errorMessage = `Request failed (${response.status})`
    try {
      const errorData = await response.json()
      if (typeof errorData.detail === 'string') errorMessage = errorData.detail
    } catch { /* use the fallback message */ }
    throw new Error(errorMessage)
  }
  return (await response.json()) as T
}

export function getAuthSession(): Promise<AuthSession> {
  if (!authSessionPromise) {
    authSessionPromise = apiRequest<AuthSession>('/api/v1/auth/session')
      .then((session) => {
        csrfToken = session.csrf_token
        return session
      })
      .catch((error) => {
        authSessionPromise = null
        throw error
      })
  }
  return authSessionPromise!
}

export async function register(email: string, password: string, displayName: string): Promise<AuthSession> {
  const session = await apiRequest<AuthSession>('/api/v1/auth/register', 'POST', {
    email, password, display_name: displayName.trim() || null,
  })
  csrfToken = session.csrf_token
  authSessionPromise = Promise.resolve(session)
  return session
}

export async function login(email: string, password: string, rememberMe = false): Promise<AuthSession> {
  const session = await apiRequest<AuthSession>('/api/v1/auth/login', 'POST', { email, password, remember_me: rememberMe })
  csrfToken = session.csrf_token
  authSessionPromise = Promise.resolve(session)
  return session
}

export async function logout(): Promise<void> {
  await apiRequest<{ logged_out: boolean }>('/api/v1/auth/logout', 'POST', {})
  authSessionPromise = null
}

export function createConversation(title?: string): Promise<ConversationSummary> {
  return apiRequest<ConversationSummary>('/api/v1/conversations', 'POST', title ? { title } : {})
}

export function listConversations(): Promise<ConversationSummary[]> {
  return apiRequest<ConversationSummary[]>('/api/v1/conversations')
}

export function getConversation(conversationId: string): Promise<ConversationDetail> {
  return apiRequest<ConversationDetail>(`/api/v1/conversations/${conversationId}`)
}

export async function sendConversationMessageStream(
  conversationId: string,
  question: string,
  onActivity: (activity: ActivityUpdate) => void,
  retrievalLimit = 5,
): Promise<ConversationMessage> {
  const response = await fetch(`${API_BASE_URL}/api/v1/conversations/${conversationId}/messages/stream`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'text/event-stream',
      ...(csrfToken ? { 'X-CSRF-Token': csrfToken } : {}),
    },
    body: JSON.stringify({ question, retrieval_limit: retrievalLimit }),
  })

  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try {
      const data = await response.json()
      if (typeof data.detail === 'string') message = data.detail
    } catch { /* keep fallback */ }
    throw new Error(message)
  }
  if (!response.body) throw new Error('The server did not return a readable activity stream.')

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let completed: ConversationMessage | null = null

  const handleFrame = (frame: string) => {
    let eventName = 'message'
    const dataLines: string[] = []
    for (const line of frame.split('\n')) {
      if (line.startsWith('event:')) eventName = line.slice(6).trim()
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
    }
    if (!dataLines.length) return
    const payload = JSON.parse(dataLines.join('\n')) as Record<string, unknown>
    if (eventName === 'activity') onActivity(payload as unknown as ActivityUpdate)
    if (eventName === 'done') completed = payload.message as ConversationMessage
    if (eventName === 'error') throw new Error(String(payload.detail || 'Unable to generate an answer.'))
  }

  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
    let boundary = buffer.indexOf('\n\n')
    while (boundary !== -1) {
      const frame = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      handleFrame(frame)
      boundary = buffer.indexOf('\n\n')
    }
  }
  buffer += decoder.decode()
  if (buffer.trim()) handleFrame(buffer)
  const finalMessage = completed as ConversationMessage | null
  if (!finalMessage) throw new Error('The activity stream ended before the answer was saved.')
  return finalMessage
}


export async function sendGuestMessageStream(
  question: string,
  history: Array<{ role: 'user' | 'assistant'; content: string }>,
  onActivity: (activity: ActivityUpdate) => void,
  retrievalLimit = 5,
): Promise<ChatApiResponse> {
  const response = await fetch(`${API_BASE_URL}/api/v1/chat/stream`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'text/event-stream',
      ...(csrfToken ? { 'X-CSRF-Token': csrfToken } : {}),
    },
    body: JSON.stringify({
      question,
      retrieval_limit: retrievalLimit,
      conversation_history: history.slice(-10),
    }),
  })

  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try {
      const data = await response.json()
      if (typeof data.detail === 'string') message = data.detail
    } catch { /* use the fallback */ }
    throw new Error(message)
  }
  if (!response.body) throw new Error('The server did not return a readable activity stream.')

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let completed: ChatApiResponse | null = null

  const handleFrame = (frame: string) => {
    let eventName = 'message'
    const dataLines: string[] = []
    for (const line of frame.split('\n')) {
      if (line.startsWith('event:')) eventName = line.slice(6).trim()
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
    }
    if (!dataLines.length) return
    const payload = JSON.parse(dataLines.join('\n')) as Record<string, unknown>
    if (eventName === 'activity') onActivity(payload as unknown as ActivityUpdate)
    if (eventName === 'done') {
      completed = {
        answer: String(payload.answer ?? ''),
        sources: (payload.sources ?? []) as ChatApiSource[],
      }
    }
    if (eventName === 'error') throw new Error(String(payload.detail || 'Unable to generate an answer.'))
  }

  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
    let boundary = buffer.indexOf('\n\n')
    while (boundary !== -1) {
      const frame = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      handleFrame(frame)
      boundary = buffer.indexOf('\n\n')
    }
  }
  buffer += decoder.decode()
  if (buffer.trim()) handleFrame(buffer)
  if (!completed) throw new Error('The activity stream ended before the answer was generated.')
  return completed
}
