import { useEffect, useRef, useState } from 'react'
import { AnimatedModal, StatefulButton as Button } from '../components/ui/controls'
import { api, type Session } from '../lib/api'
import { useApp } from '../lib/context'
import '../session.css'

type Sync = { id: string; deadline?: number }
const name = 'twiggy-browser-session'
const warning = 60_000
const gestures = ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart', 'input']

export function endSession(id: string) {
  if (typeof BroadcastChannel === 'undefined') return
  const channel = new BroadcastChannel(name)
  channel.postMessage({ id })
  channel.close()
}

export function SessionGuard({ session }: { session: Session }) {
  const { account } = useApp()
  const [seconds, setSeconds] = useState(0)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const extend = useRef<() => void>(() => {})
  useEffect(() => {
    const channel = typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(name)
    let deadline = Date.now() + session.remaining_ms
    let lastSent = 0
    let trailing = 0
    let active = true
    let generation = 0
    let timer = 0
    function expire() {
      if (!active) return
      active = false
      window.dispatchEvent(new Event('expired'))
    }
    function tick() {
      window.clearTimeout(timer)
      const left = deadline - Date.now()
      if (left <= 0) return expire()
      setSeconds(left > warning ? 0 : Math.ceil(left / 1000))
      timer = window.setTimeout(tick, left > warning ? left - warning : Math.min(1000, left))
    }
    async function sync(renew: boolean, manual = false) {
      if (!active) return
      const version = ++generation
      if (renew) lastSent = Date.now()
      if (manual) setPending(true)
      try {
        const updated = await api<Session>(
          renew ? '/auth/activity' : '/auth/session',
          renew ? 'POST' : 'GET',
        )
        if (!active || version !== generation) return
        if (updated.id !== session.id) return expire()
        deadline = Date.now() + updated.remaining_ms
        setError('')
        if (renew) channel?.postMessage({ id: session.id, deadline })
        tick()
      } catch {
        if (active && manual)
          setError('Unable to extend your session. Check your connection and try again.')
      } finally {
        if (manual && active) setPending(false)
      }
    }
    function gesture(event: Event) {
      // Polling, programmatic events, tab focus and an open tracking stream are passive.
      if (!active || !event.isTrusted || document.hidden) return
      const now = Date.now()
      if (now >= deadline) return expire()
      if (deadline - now <= warning) return
      window.clearTimeout(trailing)
      if (now - lastSent >= 15_000) void sync(true)
      else trailing = window.setTimeout(() => void sync(true), 1200)
    }
    function resume() {
      if (document.hidden) return
      tick()
      if (active) void sync(false)
    }
    extend.current = () => void sync(true, true)
    if (channel)
      channel.onmessage = ({ data }: MessageEvent<Sync>) => {
        if (!active || data?.id !== session.id) return
        if (!data.deadline) return expire()
        deadline = Math.max(deadline, data.deadline)
        tick()
      }
    for (const event of gestures)
      window.addEventListener(event, gesture, { passive: true, capture: true })
    document.addEventListener('visibilitychange', resume)
    window.addEventListener('pageshow', resume)
    tick()
    return () => {
      active = false
      window.clearTimeout(timer)
      window.clearTimeout(trailing)
      for (const event of gestures) window.removeEventListener(event, gesture, true)
      document.removeEventListener('visibilitychange', resume)
      window.removeEventListener('pageshow', resume)
      channel?.close()
    }
  }, [session])

  if (!seconds) return null
  async function signOut() {
    setPending(true)
    try {
      await api('/auth/logout', 'POST')
      account(null)
    } catch {
      setError('Could not sign out. Check your connection and try again.')
      setPending(false)
    }
  }
  return (
    <AnimatedModal title="Still ordering?" onDismiss={() => {}}>
      <div className="session-warning">
        <p>
          For your privacy, we sign you out after 10 minutes of inactivity. Your bag will be saved.
        </p>
        <p role="timer">
          Signing out in{' '}
          <strong>
            {seconds} {seconds === 1 ? 'second' : 'seconds'}
          </strong>
        </p>
        {error && <p role="alert">{error}</p>}
        <div>
          <Button className="primary" disabled={pending} onClick={() => extend.current()}>
            Stay signed in
          </Button>
          <Button className="outline" disabled={pending} onClick={() => void signOut()}>
            Sign out now
          </Button>
        </div>
      </div>
    </AnimatedModal>
  )
}
