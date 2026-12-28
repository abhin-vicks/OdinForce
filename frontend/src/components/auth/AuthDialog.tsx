import { useEffect, useState, type FormEvent } from 'react'
import { X, Zap } from 'lucide-react'
import {
  login,
  register,
  type AuthSession,
} from '../../services/chat'

interface AuthDialogProps {
  open: boolean
  session: AuthSession | null
  onClose: () => void
  onAuthenticated: (session: AuthSession) => void
  onLogout: () => Promise<void>
}

type AuthMode = 'register' | 'login'

function AuthDialog({ open, session, onClose, onAuthenticated, onLogout }: AuthDialogProps) {
  const [mode, setMode] = useState<AuthMode>('register')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [rememberMe, setRememberMe] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (open) {
      setMode(session?.is_guest ? 'register' : 'login')
      setError(null)
      setPassword('')
    }
  }, [open, session?.is_guest])

  if (!open) return null

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const result = mode === 'register'
        ? await register(email, password, displayName)
        : await login(email, password, rememberMe)
      onAuthenticated(result)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to complete account action.')
    } finally {
      setBusy(false)
    }
  }

  const handleLogout = async () => {
    setBusy(true)
    setError(null)
    try {
      await onLogout()
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to sign out.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="auth-overlay" role="presentation" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose()
    }}>
      <section className="auth-dialog" role="dialog" aria-modal="true" aria-labelledby="auth-title">
        <button className="auth-close" type="button" onClick={onClose} aria-label="Close dialog">
          <X size={18} />
        </button>
        <div className="auth-brand-mark"><Zap size={23} fill="currentColor" /></div>

        {session && !session.is_guest ? (
          <>
            <h2 id="auth-title">Your OdinForce account</h2>
            <p className="auth-description">Your conversations are synced to this account.</p>
            <div className="auth-account-summary">
              <strong>{session.display_name || 'OdinForce member'}</strong>
              <span>{session.email}</span>
            </div>
            {error && <p className="auth-error" role="alert">{error}</p>}
            <button className="auth-primary-button" type="button" onClick={handleLogout} disabled={busy}>
              {busy ? 'Signing out…' : 'Sign out'}
            </button>
          </>
        ) : (
          <>
            <h2 id="auth-title">{mode === 'register' ? 'Create your account' : 'Welcome back'}</h2>
            <p className="auth-description">
              {mode === 'register'
                ? 'Create an account to save future conversations across devices.'
                : 'Sign in to continue with your saved universe research.'}
            </p>

            <div className="auth-tabs">
              <button type="button" className={mode === 'register' ? 'selected' : ''} onClick={() => { setMode('register'); setError(null) }}>Create account</button>
              <button type="button" className={mode === 'login' ? 'selected' : ''} onClick={() => { setMode('login'); setError(null) }}>Sign in</button>
            </div>

            <form className="auth-form" onSubmit={handleSubmit}>
              {mode === 'register' && (
                <label>
                  Display name
                  <input value={displayName} onChange={(event) => setDisplayName(event.target.value)} maxLength={80} placeholder="Your name" autoComplete="name" />
                </label>
              )}
              <label>
                Email
                <input type="email" value={email} onChange={(event) => setEmail(event.target.value)} required maxLength={320} placeholder="you@example.com" autoComplete="email" />
              </label>
              {mode === 'login' && (
                <label className="auth-remember-row">
                  <input type="checkbox" checked={rememberMe} onChange={(event) => setRememberMe(event.target.checked)} />
                  Remember me for up to 7 days of inactivity
                </label>
              )}
              <label>
                Password
                <input type="password" value={password} onChange={(event) => setPassword(event.target.value)} required minLength={mode === 'register' ? 12 : 1} maxLength={128} placeholder={mode === 'register' ? 'At least 12 characters' : 'Your password'} autoComplete={mode === 'register' ? 'new-password' : 'current-password'} />
              </label>
              {error && <p className="auth-error" role="alert">{error}</p>}
              <button className="auth-primary-button" type="submit" disabled={busy}>
                {busy ? 'Please wait…' : mode === 'register' ? 'Create account' : 'Sign in'}
              </button>
            </form>
            {session?.is_guest && <p className="auth-guest-note">Guest chats are temporary and will not be saved when you sign up or sign in. New chats are saved to your account.</p>}
          </>
        )}
      </section>
    </div>
  )
}

export default AuthDialog
