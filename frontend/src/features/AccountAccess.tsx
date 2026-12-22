import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import {
  ArrowLeft,
  ArrowUpRight,
  BadgeCheck,
  Check,
  CircleAlert,
  KeyRound,
  Mail,
  MailCheck,
  X,
} from 'lucide-react'
import {
  AnimatedModal,
  Input,
  PasswordInput,
  StatefulButton as Button,
} from '../components/ui/controls'
import { api, errorText, Failure, type Profile } from '../lib/api'
import { useApp } from '../lib/context'
import './account.css'

export type AccountLink = { kind: 'reset' | 'verify' | 'google'; value: string }
export type AuthOptions = { google: boolean; mail: boolean; idle_seconds: number }
export type AccountProps = {
  options?: AuthOptions | null
  onOrderEmailsChange: (enabled: boolean) => void
}

export async function startGoogle(link: boolean, city: string) {
  const response = await api<{ url: string }>(
    '/auth/google/start',
    'POST',
    link ? { link: true } : { link: false, city },
  )
  const target = new URL(response.url, window.location.origin)
  if (
    target.protocol !== 'https:' ||
    target.origin !== 'https://accounts.google.com' ||
    target.username ||
    target.password
  ) {
    throw new Failure(
      'Google sign-in could not start safely. Please try again later.',
      'GOOGLE_REDIRECT',
    )
  }
  window.location.assign(target.href)
}

type AccessProps = AccountProps & {
  profile: Profile
  dirty: boolean
  disabled: boolean
  onWorking: (busy: boolean) => void
}

export function AccountAccess({
  profile,
  dirty,
  options,
  disabled,
  onWorking,
  onOrderEmailsChange,
}: AccessProps) {
  const [pending, setPending] = useState('')
  const [sent, setSent] = useState(false)
  const [feedback, show] = useState('')
  const [error, fail] = useState('')
  const emailAvailable = !!options?.mail
  const emailHelp = useId()
  const googleHelp = useId()
  useEffect(() => {
    if (!sent) return
    const timer = window.setTimeout(() => {
      setSent(false)
      show('')
    }, 60_000)
    return () => window.clearTimeout(timer)
  }, [sent])
  async function update(kind: 'mail' | 'google' | 'verify') {
    if (pending || disabled) return
    setPending(kind)
    onWorking(true)
    fail('')
    show('')
    try {
      if (kind === 'google') {
        await startGoogle(true, profile.city)
        return
      }
      if (kind === 'verify') {
        await api('/auth/resend-verification', 'POST', {})
        setSent(true)
        show('Check your inbox for a verification link. You can request another in a minute.')
      } else {
        const result = await api<{ order_emails: boolean }>('/me/notifications', 'PATCH', {
          order_emails: !profile.order_emails,
        })
        onOrderEmailsChange(result.order_emails)
        show(result.order_emails ? 'Order emails turned on.' : 'Order emails turned off.')
      }
    } catch (e) {
      fail(errorText(e))
    } finally {
      onWorking(false)
      setPending('')
    }
  }
  return (
    <section aria-label="Account access" className="account-access">
      <div className="account-identity">
        <span className="account-mark">
          <Mail aria-hidden="true" />
        </span>
        <div>
          <strong>{profile.email}</strong>
          <small className={profile.email_verified ? 'verified' : ''}>
            {profile.email_verified ? (
              <>
                <BadgeCheck aria-hidden="true" />
                Email verified
              </>
            ) : (
              'Email not verified'
            )}
          </small>
        </div>
      </div>
      {!profile.email_verified && emailAvailable && (
        <Button
          className="outline verify-action"
          disabled={disabled || sent}
          status={pending === 'verify' ? 'loading' : 'idle'}
          onClick={() => void update('verify')}
        >
          {sent ? (
            <>
              <Check />
              Verification email requested
            </>
          ) : (
            'Send verification email'
          )}
        </Button>
      )}
      <label className="access-option">
        <span>
          <strong>Order emails</strong>
          <small id={emailHelp}>
            {!emailAvailable
              ? 'Email delivery is unavailable on this server.'
              : !profile.email_verified
                ? 'Verify your email to receive order updates.'
                : 'Send updates about your orders to this address.'}
          </small>
        </span>
        <input
          type="checkbox"
          aria-label="Order emails"
          aria-describedby={emailHelp}
          aria-busy={pending === 'mail'}
          checked={profile.email_verified && profile.order_emails}
          disabled={disabled || !profile.email_verified || !emailAvailable}
          onChange={() => void update('mail')}
        />
      </label>
      <div className="access-option">
        <div>
          <strong>{profile.google_linked ? 'Google connected' : 'Google sign-in'}</strong>
          <small id={googleHelp}>
            {!options?.google
              ? 'Google sign-in is unavailable on this server.'
              : profile.google_linked
                ? profile.has_password
                  ? 'Sign in with Google or your password.'
                  : 'Use Google to sign in and recover access.'
                : dirty
                  ? 'Save your profile changes before connecting Google.'
                  : 'Choose the Google account with this email address.'}
          </small>
        </div>
        {profile.google_linked ? (
          <BadgeCheck className="verified" aria-hidden="true" />
        ) : (
          options?.google && (
            <Button
              className="outline"
              aria-describedby={googleHelp}
              disabled={disabled || dirty}
              status={pending === 'google' ? 'loading' : 'idle'}
              onClick={() => void update('google')}
            >
              Connect Google <ArrowUpRight aria-hidden="true" />
            </Button>
          )
        )}
      </div>
      {feedback && (
        <small role="status" className="access-feedback">
          {feedback}
        </small>
      )}
      {error && (
        <p role="alert" className="problem">
          {error}
        </p>
      )}
    </section>
  )
}

export function ForgotPassword({
  email,
  change,
  back,
  google,
}: {
  email: string
  change: (value: string) => void
  back: () => void
  google: boolean
}) {
  const [submitting, wait] = useState(false)
  const [sent, done] = useState(false)
  const [error, fail] = useState('')
  const field = useRef<HTMLInputElement>(null)
  useEffect(() => {
    field.current?.focus()
  }, [])
  async function request(e: FormEvent) {
    e.preventDefault()
    if (submitting || sent) return
    fail('')
    wait(true)
    try {
      await api('/auth/forgot-password', 'POST', { email: email.trim() })
      done(true)
    } catch (error) {
      fail(errorText(error))
    } finally {
      wait(false)
    }
  }
  return (
    <section className="access-page" aria-label="Password recovery">
      {sent ? (
        <div role="status">
          <span className="account-mark">
            <MailCheck aria-hidden="true" />
          </span>
          <h3>Check your inbox</h3>
          <p>
            If an account with a password matches this address, we’ll send a reset link. Check your
            spam folder too.
          </p>
        </div>
      ) : (
        <>
          <h3>Forgot your password?</h3>
          <p>Enter the email address you use to sign in.</p>
          <form className="form" onSubmit={request}>
            <Input
              ref={field}
              label="Email address"
              name="email"
              type="email"
              autoComplete="email"
              maxLength={254}
              required
              value={email}
              onChange={(e) => change(e.target.value)}
            />
            {error && (
              <p className="problem" role="alert">
                {error}
              </p>
            )}
            <Button type="submit" className="primary block" status={submitting ? 'loading' : 'idle'}>
              Send reset link
            </Button>
          </form>
        </>
      )}
      {google && <small>Only use Google to sign in? Recover access through Google.</small>}
      <Button className="link back-to-login" disabled={submitting} onClick={back}>
        <ArrowLeft aria-hidden="true" />
        Back to sign in
      </Button>
    </section>
  )
}

const googleErrors = new Map([
  ['disabled', 'Google sign-in is unavailable on this server.'],
  ['cancelled', 'You cancelled the Google sign-in request.'],
  ['expired', 'The Google sign-in request expired. Start again in this browser.'],
  [
    'conflict',
    'An account already uses this email. Sign in with your password, then choose Connect Google in your profile.',
  ],
  [
    'mismatch',
    'Your Google email must match the email in your profile. Try the matching Google account.',
  ],
  ['invalid', 'Google could not confirm your identity. Start sign-in again.'],
  ['unavailable', 'Google is temporarily unavailable. Please try again later.'],
])

// A link is consumed through an explicit POST only. The fragment was removed
// in main.tsx and its value never appears in a form field or persistent storage.
export function AccountCallback({ link, onClose }: { link: AccountLink; onClose: () => void }) {
  const { profile, account, open } = useApp()
  const [submitting, wait] = useState(false)
  const [verified, done] = useState(false)
  const [error, fail] = useState('')
  const reset = link.kind === 'reset'
  const google = link.kind === 'google'
  const success =
    google && (link.value === 'success' || link.value === 'linked') && profile?.google_linked
  const failure =
    google && !success
      ? googleErrors.get(link.value) || 'Could not confirm your Google sign-in. Please try again.'
      : ''
  const title = google
    ? success
      ? link.value === 'linked'
        ? 'Google connected'
        : 'Signed in with Google'
      : 'Google sign-in'
    : reset
      ? 'Reset password'
      : verified
        ? 'Email verified'
        : 'Verify your email'
  const back = () => {
    onClose()
    open(profile ? 'account' : 'login')
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (submitting || verified || google || !link.value) return
    const form = new FormData(e.currentTarget)
    if (reset && form.get('password') !== form.get('confirm')) {
      fail('The passwords don’t match. Enter the same password twice.')
      e.currentTarget.querySelector<HTMLInputElement>('[name=confirm]')?.focus()
      return
    }
    fail('')
    wait(true)
    try {
      if (reset) {
        await api('/auth/reset-password', 'POST', {
          token: link.value,
          password: form.get('password'),
        })
        window.location.replace('/login')
        return
      }
      await api('/auth/verify-email', 'POST', { token: link.value })
      done(true)
      if (profile) {
        const latest = await api<Profile>('/profile').catch(() => null)
        if (latest) account(latest)
        else fail('Email verified. Refresh the page to update your profile.')
      }
    } catch (error) {
      fail(errorText(error))
    } finally {
      wait(false)
    }
  }
  const close = () => {
    if (!submitting) onClose()
  }
  return (
    <AnimatedModal title={title} onDismiss={close}>
      <Button className="icon close" aria-label="Close" disabled={submitting} onClick={close}>
        <X />
      </Button>
      <section className="access-page">
        {google || verified || !link.value ? (
          <>
            <span className="account-mark">
              {failure || !link.value ? <CircleAlert /> : <BadgeCheck />}
            </span>
            <p role={failure || !link.value ? 'alert' : 'status'}>
              {failure ||
                (!link.value
                  ? 'This link is incomplete. Request a new link and try again.'
                  : google
                    ? link.value === 'linked'
                      ? 'You can now use Google to sign in to this account.'
                      : 'Check your delivery address and food preferences before ordering.'
                    : 'You can manage order emails in your profile.')}
            </p>
            {error && (
              <p className="problem" role="alert">
                {error}
              </p>
            )}
            <Button className="primary block" disabled={submitting} onClick={back}>
              {profile ? 'View profile' : 'Sign in'}
            </Button>
            {success && (
              <Button className="link center" onClick={onClose}>
                Continue browsing
              </Button>
            )}
          </>
        ) : (
          <form className="form" onSubmit={submit}>
            {reset ? (
              <>
                <p>
                  Choose a password with at least 8 characters. Resetting it signs you out on all
                  devices and revokes linked assistants and group invites.
                </p>
                <PasswordInput
                  label="New password"
                  autoComplete="new-password"
                  name="password"
                  required
                  minLength={8}
                  maxLength={256}
                />
                <PasswordInput
                  label="Confirm new password"
                  toggleLabel="password confirmation"
                  autoComplete="new-password"
                  name="confirm"
                  required
                  minLength={8}
                  maxLength={256}
                />
              </>
            ) : (
              <>
                <span className="account-mark">
                  <MailCheck aria-hidden="true" />
                </span>
                <p>
                  Confirm the email address that received this link. You can manage order emails in
                  your profile.
                </p>
              </>
            )}
            {error && (
              <p role="alert" className="problem">
                {error}
              </p>
            )}
            <Button className="primary block" type="submit" status={submitting ? 'loading' : 'idle'}>
              {reset && <KeyRound aria-hidden="true" />}
              {reset ? 'Reset password' : 'Verify email'}
            </Button>
            {error && (
              <Button disabled={submitting} className="link" onClick={back}>
                {profile ? 'View profile' : 'Back to sign in'}
              </Button>
            )}
          </form>
        )}
      </section>
    </AnimatedModal>
  )
}
