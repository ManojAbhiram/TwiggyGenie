import { useEffect, useId, useRef, useState, type RefObject } from 'react'
import { CheckCircle2, Mic, Square, Truck, Volume2, X, ArrowUpRight, CircleX } from 'lucide-react'
import { StatefulButton as Button } from '../components/ui/controls'
import { useApp } from '../lib/context'
import {
  appendDictation,
  keyboardDictation,
  localSpeech,
  speechInput,
  speechIssue,
  spokenReply,
  type Recognition,
} from '../lib/voice'
import '../voice.css'

// This hook can only amend the editable message. It never sends a turn or approves an order.
export function useVoice(input: RefObject<HTMLTextAreaElement | null>) {
  const { messages, draft, type, busy, sending, interrupted, profile, panel } = useApp()
  const [expanded, expand] = useState(false)
  const [listening, listen] = useState(false)
  const [speaking, speak] = useState(false)
  const [notice, announce] = useState('')
  const [pack, setPack] = useState<Awaited<ReturnType<typeof localSpeech>>>()
  const [installing, setInstalling] = useState(false)
  const [fallback, setFallback] = useState(false)
  const generation = useRef(0)
  const mic = useRef<Recognition | null>(null)
  const speech = useRef<SpeechSynthesisUtterance | null>(null)
  const timeout = useRef<number | undefined>(undefined)
  const id = useId()
  const Engine = speechInput()
  const voiceOutput = !!(window.speechSynthesis && window.SpeechSynthesisUtterance)
  const last = messages.at(-1)
  const reply = last?.role === 'assistant' && !sending ? last.content : ''

  function silence() {
    if (speech.current) {
      speech.current = null
      window.speechSynthesis.cancel()
    }
    speak(false)
  }
  function abort() {
    const current = mic.current
    mic.current = null
    clearTimeout(timeout.current)
    current?.abort()
    listen(false)
  }
  function close() {
    generation.current++
    setInstalling(false)
    setFallback(false)
    setPack(undefined)
    abort()
    silence()
    announce('')
    expand(false)
  }
  useEffect(() => {
    if (!expanded || !Engine || !window.isSecureContext) return
    let active = true
    void localSpeech(Engine).then((result) => {
      if (active) setPack(result)
    })
    return () => {
      active = false
    }
  }, [expanded, Engine])

  async function installPack() {
    if (!Engine?.install || !pack || installing || mic.current) return
    const current = generation.current
    setInstalling(true)
    announce('Downloading the English speech pack…')
    try {
      const installed = await Engine.install({ langs: [pack.lang], processLocally: true })
      if (current !== generation.current) return
      if (!installed) throw new Error()
      setPack({ ...pack, ready: true })
      announce('English pack ready. Choose Listen on device and repeat your message.')
    } catch {
      if (current !== generation.current) return
      setFallback(true)
      announce('The speech pack could not be installed.')
    } finally {
      if (current === generation.current) setInstalling(false)
    }
  }
  useEffect(() => {
    function visible() {
      if (document.hidden) close()
    }
    function escape(e: KeyboardEvent) {
      if (e.key === 'Escape') close()
    }
    document.addEventListener('visibilitychange', visible)
    window.addEventListener('pagehide', close)
    window.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('visibilitychange', visible)
      window.removeEventListener('pagehide', close)
      window.removeEventListener('keydown', escape)
      close()
    }
  }, [profile?.id, profile?.conversation_id, panel])
  useEffect(() => {
    if (busy) {
      abort()
      silence()
      announce('')
    }
  }, [busy])

  function dictate(local = false) {
    if (!Engine || mic.current || busy || interrupted || installing) return
    if (local && !pack?.ready) return
    setFallback(false)
    silence()
    announce('Listening…')
    listen(true)
    try {
      const engine = new Engine()
      mic.current = engine
      engine.lang = local && pack ? pack.lang : 'en-IN'
      if (local) engine.processLocally = true
      engine.continuous = false
      engine.interimResults = true
      let final = ''
      engine.onresult = ({ results }) => {
        if (mic.current !== engine) return
        const phrases = Array.from(results)
        final = phrases
          .filter((result) => result.isFinal)
          .map((result) => result[0].transcript)
          .join(' ')
        announce('Listening… ' + phrases.map((result) => result[0].transcript).join(' '))
      }
      engine.onerror = ({ error }) => {
        if (mic.current !== engine) return
        mic.current = null
        clearTimeout(timeout.current)
        listen(false)
        announce(speechIssue(error))
        if (['network', 'service-not-allowed', 'language-not-supported'].includes(error)) {
          setFallback(true)
          if (!pack) input.current?.focus()
        }
      }
      engine.onend = () => {
        if (mic.current !== engine) return
        mic.current = null
        clearTimeout(timeout.current)
        listen(false)
        const next = appendDictation(draft, final)
        if (next.value === undefined) return announce(next.error)
        type(next.value)
        announce('Review your draft, then send it when ready.')
        requestAnimationFrame(() => input.current?.focus())
      }
      engine.start()
      timeout.current = window.setTimeout(() => {
        if (mic.current !== engine) return
        abort()
        announce('Listening timed out. Your draft is unchanged.')
      }, 30000)
    } catch {
      abort()
      setFallback(true)
      announce(speechIssue('unavailable'))
    }
  }

  function stop() {
    try {
      mic.current?.stop()
    } catch {
      abort()
      announce('Stopped. Your draft is unchanged.')
    }
  }

  function read() {
    if (speaking) {
      silence()
      announce('Read aloud stopped.')
      return
    }
    if (!reply || !voiceOutput || mic.current) return
    const unavailable = 'Read aloud is unavailable. The reply is still in chat.'
    try {
      const utterance = new SpeechSynthesisUtterance(spokenReply(reply))
      utterance.lang = 'en-IN'
      speech.current = utterance
      utterance.onend = () => {
        if (speech.current !== utterance) return
        speech.current = null
        speak(false)
        announce('')
      }
      utterance.onerror = () => {
        if (speech.current !== utterance) return
        speech.current = null
        speak(false)
        announce(unavailable)
      }
      speak(true)
      announce('Reading the latest reply…')
      window.speechSynthesis.speak(utterance)
    } catch {
      silence()
      announce(unavailable)
    }
  }
  return {
    listening,
    button: (
      <Button
        type="button"
        className="icon voice-toggle"
        aria-label="Voice controls"
        title="Voice controls · Dictate or hear a reply"
        aria-expanded={expanded}
        aria-controls={expanded ? id : undefined}
        onClick={() => (expanded ? close() : expand(true))}
      >
        <Mic aria-hidden="true" />
      </Button>
    ),
    controls: expanded && (
      <section id={id} className="voice-tools" aria-label="Voice ordering">
        <div>
          <strong>Voice ordering</strong>
          <Button className="icon" aria-label="Close voice controls" onClick={close}>
            <X />
          </Button>
        </div>
        <small>
          Your browser may send audio or reply text to its speech service. Genie receives your draft
          only when you send it.
        </small>
        {!window.isSecureContext ? (
          <small>Microphone access requires HTTPS or localhost. You can still type.</small>
        ) : (
          !Engine && <small>This browser doesn’t support dictation. You can still type.</small>
        )}
        {!voiceOutput && <small>Read aloud isn’t available in this browser.</small>}
        <div>
          {!!Engine && window.isSecureContext && (
            <Button
              className={listening ? 'outline danger' : 'primary'}
              onClick={listening ? stop : () => dictate()}
              disabled={!listening && (busy || !!interrupted || installing)}
            >
              {listening ? (
                <>
                  <Square />
                  Stop listening
                </>
              ) : (
                <>
                  <Mic />
                  Start listening
                </>
              )}
            </Button>
          )}
          {pack && !listening && (
            <Button
              className="outline"
              disabled={busy || !!interrupted || installing}
              onClick={() => (pack.ready ? dictate(true) : void installPack())}
            >
              {pack.ready
                ? 'Listen on device'
                : installing
                  ? 'Downloading…'
                  : 'Download English pack'}
            </Button>
          )}
          {voiceOutput && (
            <Button className="outline" onClick={read} disabled={!speaking && (listening || !reply)}>
              {speaking ? (
                <>
                  <Square />
                  Stop reading
                </>
              ) : (
                <>
                  <Volume2 />
                  Read latest reply
                </>
              )}
            </Button>
          )}
        </div>
        <small role="status">{notice}</small>
        {pack && !listening && (
          <small>
            On-device dictation uses an English language pack and keeps audio on this device.
          </small>
        )}
        {(fallback || !Engine) && <small>{keyboardDictation(navigator.platform)}</small>}
      </section>
    ),
  }
}

const stages = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED']

export function ChatOrder() {
  const { order, open } = useApp()
  if (!order) return null
  const { status, order_id, remaining_minutes, lines } = order
  const cancelled = status === 'CANCELLED'
  const done = status === 'DELIVERED'
  const stage = stages.indexOf(status)
  const Icon = cancelled ? CircleX : done ? CheckCircle2 : Truck
  return (
    <section className={'chat-order' + (cancelled ? ' cancelled' : '')} aria-label="Order updates">
      <Icon aria-hidden="true" />
      <div>
        <strong role="status" aria-atomic="true">
          {status.replaceAll('_', ' ').toLowerCase()}
          {!cancelled &&
            !done &&
            remaining_minutes > 0 &&
            ' · about ' + remaining_minutes + ' min left'}
        </strong>
        <small>
          {lines[0]?.restaurant_name} · {order_id}
        </small>
        {!cancelled && (
          <div className="delivery-progress" aria-hidden="true">
            {stages.map((name, i) => (
              <span key={name} className={i <= stage ? 'filled' : ''} />
            ))}
          </div>
        )}
      </div>
      <Button className="link" onClick={() => open('orders')} aria-label="View order timeline">
        Timeline <ArrowUpRight />
      </Button>
    </section>
  )
}
