
import { useState } from 'react'
import {
    Atom,
    ChevronDown,
    ChevronUp,
    Copy,
    ExternalLink,
    FileText,
    Play,
    Sparkles,
    ThumbsDown,
    ThumbsUp,
} from 'lucide-react'

export interface ChatSource {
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

export interface ChatMessageData {
    id: string
    role: 'user' | 'assistant'
    content: string
    sources?: ChatSource[]
}

interface ChatMessageProps {
    message: ChatMessageData
}

function formatVideoTimestamp(seconds?: number | null): string {
    const total = Math.max(0, Math.floor(seconds ?? 0))
    const hours = Math.floor(total / 3600)
    const minutes = Math.floor((total % 3600) / 60)
    const remainder = total % 60

    if (hours > 0) {
        return `${hours}:${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`
    }

    return `${minutes}:${String(remainder).padStart(2, '0')}`
}

function getYouTubeVideoId(source: ChatSource): string | null {
    const candidates = [source.timestamp_url, source.source_uri]

    for (const value of candidates) {
        if (!value) continue

        try {
            const url = new URL(value)
            const hostname = url.hostname.toLowerCase().replace(/^www\./, '')

            let videoId: string | null = null

            if (hostname === 'youtu.be') {
                videoId = url.pathname.split('/').filter(Boolean)[0] ?? null
            } else if (
                hostname === 'youtube.com' ||
                hostname.endsWith('.youtube.com')
            ) {
                videoId = url.searchParams.get('v')

                if (!videoId) {
                    const parts = url.pathname.split('/').filter(Boolean)

                    if (['embed', 'shorts', 'live'].includes(parts[0])) {
                        videoId = parts[1] ?? null
                    }
                }
            }

            if (videoId && /^[a-zA-Z0-9_-]{11}$/.test(videoId)) {
                return videoId
            }
        } catch {
            // Ignore invalid URLs and try the next candidate.
        }
    }

    return null
}

function ChatMessage({ message }: ChatMessageProps) {
    const [sourcesOpen, setSourcesOpen] = useState(false)
    const isAssistant = message.role === 'assistant'

    const videoSources = (message.sources ?? [])
        .filter(
            (source) =>
                source.media_type?.toLowerCase() === 'video' &&
                Boolean(getYouTubeVideoId(source)) &&
                Boolean(source.timestamp_url || source.source_uri),
        )
        .sort((a, b) => b.score - a.score)
        .filter((source, index, sources) => {
            const videoId = getYouTubeVideoId(source)

            return (
                sources.findIndex(
                    (candidate) => getYouTubeVideoId(candidate) === videoId,
                ) === index
            )
        })

    async function copyMessage() {
        await navigator.clipboard.writeText(message.content)
    }

    return (
        <article className={`message-row ${isAssistant ? 'assistant' : 'user'}`}>
            {isAssistant && (
                <div className="message-avatar assistant-avatar">
                    <Atom size={18} />
                </div>
            )}

            <div className="message-body">
                <div className="message-author">
                    {isAssistant ? 'OdinForce' : 'You'}
                    {isAssistant && (
                        <span className="response-label">
                            <Sparkles size={11} />
                            AI RESPONSE
                        </span>
                    )}
                </div>

                <div className="message-content">{message.content}</div>

                {isAssistant && videoSources.length > 0 && (
                    <section className="answer-video-suggestions">
                        <div className="answer-video-heading">
                            <span>Related videos</span>
                            <span>{videoSources.length} video{videoSources.length === 1 ? '' : 's'}</span>
                        </div>

                        <div className="answer-video-grid">
                            {videoSources.map((source) => {
                                const videoId = getYouTubeVideoId(source)
                                const videoUrl = source.timestamp_url || source.source_uri

                                if (!videoId || !videoUrl) return null

                                return (
                                    <a
                                        className="answer-video-card"
                                        key={videoId}
                                        href={videoUrl}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                    >
                                        <div className="answer-video-card-thumbnail">
                                            <img
                                                src={`https://i.ytimg.com/vi/${videoId}/hqdefault.jpg`}
                                                alt={`${source.document_title || 'Video'} thumbnail`}
                                                loading="lazy"
                                            />

                                            <span className="answer-video-card-play">
                                                <Play size={22} fill="currentColor" />
                                            </span>
                                        </div>

                                        <div className="answer-video-card-details">
                                            <strong>
                                                {source.document_title || 'Related video'}
                                            </strong>

                                            <span>
                                                Watch at {formatVideoTimestamp(source.start_seconds)}
                                                <ExternalLink size={12} />
                                            </span>
                                        </div>
                                    </a>
                                )
                            })}
                        </div>
                    </section>
                )}

                {isAssistant && (
                    <>
                        {message.sources && message.sources.length > 0 && (
                            <div className="message-sources">
                                <button
                                    className="sources-toggle"
                                    onClick={() => setSourcesOpen(!sourcesOpen)}
                                    aria-expanded={sourcesOpen}
                                >
                                    <FileText size={15} />
                                    <span>
                                        {message.sources.length} source
                                        {message.sources.length === 1 ? '' : 's'}
                                    </span>
                                    {sourcesOpen ? (
                                        <ChevronUp size={15} />
                                    ) : (
                                        <ChevronDown size={15} />
                                    )}
                                </button>

                                {sourcesOpen && (
                                    <div className="sources-list">
                                        {message.sources.map((source, index) => {
                                            const videoId =
                                                source.media_type?.toLowerCase() === 'video'
                                                    ? getYouTubeVideoId(source)
                                                    : null

                                            const videoUrl = source.timestamp_url || source.source_uri
                                            const isVideoPreview = Boolean(videoId && videoUrl)

                                            return (
                                                <div className="source-card" key={source.chunk_id}>
                                                    <div className="source-card-header">
                                                        <span>Source {index + 1}</span>
                                                        <span className="source-score">
                                                            Similarity: {(source.score * 100).toFixed(1)}%
                                                        </span>
                                                    </div>

                                                    {isVideoPreview ? (
                                                        <div className="source-video-preview">
                                                            <a
                                                                className="source-video-thumbnail"
                                                                href={videoUrl!}
                                                                target="_blank"
                                                                rel="noopener noreferrer"
                                                                aria-label={`Watch ${source.document_title || 'video'} at ${formatVideoTimestamp(source.start_seconds)}`}
                                                            >
                                                                <img
                                                                    src={`https://i.ytimg.com/vi/${videoId}/hqdefault.jpg`}
                                                                    alt={`${source.document_title || 'Video'} thumbnail`}
                                                                    loading="lazy"
                                                                />

                                                                <span className="source-video-play">
                                                                    <Play size={24} fill="currentColor" />
                                                                </span>
                                                            </a>

                                                            <div className="source-video-details">
                                                                <strong className="source-document-title">
                                                                    {source.document_title || 'YouTube video'}
                                                                </strong>

                                                                <p className="source-video-excerpt">{source.text}</p>

                                                                <a
                                                                    className="source-video-link"
                                                                    href={videoUrl!}
                                                                    target="_blank"
                                                                    rel="noopener noreferrer"
                                                                >
                                                                    <Play size={13} />
                                                                    Watch at {formatVideoTimestamp(source.start_seconds)}
                                                                    <ExternalLink size={13} />
                                                                </a>
                                                            </div>
                                                        </div>
                                                    ) : (
                                                        <>
                                                            {source.document_title && (
                                                                <strong className="source-document-title">
                                                                    {source.document_title}
                                                                </strong>
                                                            )}

                                                            <p>{source.text}</p>

                                                            {source.timestamp_url && (
                                                                <a
                                                                    className="source-video-link"
                                                                    href={source.timestamp_url}
                                                                    target="_blank"
                                                                    rel="noopener noreferrer"
                                                                >
                                                                    Watch video at {formatVideoTimestamp(source.start_seconds)}
                                                                </a>
                                                            )}
                                                        </>
                                                    )}

                                                    <span className="source-metadata">
                                                        Document chunk {source.chunk_index + 1}
                                                    </span>
                                                </div>
                                            )
                                        })}
                                    </div>
                                )}
                            </div>
                        )}

                        <div className="message-actions">
                            <button
                                className="icon-button"
                                onClick={copyMessage}
                                aria-label="Copy response"
                                title="Copy response"
                            >
                                <Copy size={14} />
                            </button>
                            <button
                                className="icon-button"
                                aria-label="Good response"
                                title="Good response"
                            >
                                <ThumbsUp size={14} />
                            </button>
                            <button
                                className="icon-button"
                                aria-label="Bad response"
                                title="Bad response"
                            >
                                <ThumbsDown size={14} />
                            </button>
                        </div>
                    </>
                )}
            </div>
        </article>
    )
}

export default ChatMessage
