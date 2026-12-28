import { useState } from 'react'
import { Check, ChevronDown, ChevronUp, Circle, Zap } from 'lucide-react'

export interface ActivityUpdate {
  id: string
  label: string
  detail: string
  state: 'running' | 'completed' | 'failed'
}

interface ActivityIndicatorProps {
  events: ActivityUpdate[]
}

function ActivityIndicator({ events }: ActivityIndicatorProps) {
  const [expanded, setExpanded] = useState(false)
  if (events.length === 0) return null

  const current = [...events].reverse().find((event) => event.state === 'running') ?? events[events.length - 1]

  return (
    <section className="activity-indicator" aria-live="polite">
      <button
        className="activity-summary"
        type="button"
        onClick={() => setExpanded((value) => !value)}
        aria-expanded={expanded}
      >
        <span className="activity-mark"><Zap size={15} fill="currentColor" /></span>
        <span className="activity-summary-label">{current.label}</span>
        <span className="activity-summary-hint">Activity</span>
        {expanded ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
      </button>

      {expanded && (
        <ol className="activity-timeline">
          {events.map((event) => (
            <li className={`activity-step ${event.state}`} key={event.id}>
              <span className="activity-step-icon">
                {event.state === 'completed' ? <Check size={12} /> : <Circle size={9} />}
              </span>
              <span className="activity-step-copy">
                <strong>{event.label}</strong>
                <span>{event.detail}</span>
              </span>
              {event.state === 'running' && <span className="activity-pulse" />}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

export default ActivityIndicator
