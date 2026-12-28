
const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

// =========================================
// TYPES
// =========================================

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

// =========================================
// API REQUEST HELPER
// =========================================

async function apiRequest<T>(
  path: string,
  method = 'GET',
  body?: unknown,
): Promise<T> {
  let response: Response

  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers: {
        'Content-Type': 'application/json',
      },
      ...(body !== undefined && {
        body: JSON.stringify(body),
      }),
    })
  } catch {
    throw new Error(
      'Unable to connect to OdinForce. Check whether the backend is running.',
    )
  }

  if (!response.ok) {
    let errorMessage = `Request failed (${response.status})`

    try {
      const errorData = await response.json()

      if (typeof errorData.detail === 'string') {
        errorMessage = errorData.detail
      }
    } catch {
      // Keep the default error message.
    }

    throw new Error(errorMessage)
  }

  return (await response.json()) as T
}

// =========================================
// CONVERSATION APIs
// =========================================

export function createConversation(
  title?: string,
): Promise<ConversationSummary> {
  return apiRequest<ConversationSummary>(
    '/api/v1/conversations',
    'POST',
    title ? { title } : {},
  )
}

export function listConversations(): Promise<ConversationSummary[]> {
  return apiRequest<ConversationSummary[]>(
    '/api/v1/conversations',
  )
}

export function getConversation(
  conversationId: string,
): Promise<ConversationDetail> {
  return apiRequest<ConversationDetail>(
    `/api/v1/conversations/${conversationId}`,
  )
}

// =========================================
// CONVERSATION MESSAGES
// =========================================

export function sendConversationMessage(
  conversationId: string,
  question: string,
  retrievalLimit = 5,
): Promise<ConversationMessage> {
  return apiRequest<ConversationMessage>(
    `/api/v1/conversations/${conversationId}/messages`,
    'POST',
    {
      question,
      retrieval_limit: retrievalLimit,
    },
  )
}
