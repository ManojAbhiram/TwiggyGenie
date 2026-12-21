import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowRight,
  BadgeCheck,
  Check,
  ChevronDown,
  CircleCheck,
  CircleDashed,
  Cloud,
  CookingPot,
  Cpu,
  Diamond,
  FlaskConical,
  Flower,
  KeyRound,
  Languages,
  Lock,
  Moon,
  Network,
  RotateCcw,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Star,
  Sun,
  SunMedium,
  TriangleAlert,
  Waves,
  X,
} from 'lucide-react'
import { MotionConfig } from 'motion/react'
import {
  BackgroundGradient,
  BentoGrid,
  BentoGridItem,
  HeroHighlight,
  Highlight,
  Navbar,
  TextGenerateEffect,
} from './ui/layout'
import {
  AnimatedModal,
  Field,
  HoverEffect,
  Input,
  Label,
  StatefulButton as Button,
  Tabs,
} from './ui/controls'
import './preview.css'

const providers = [
  { name: 'Google Gemini', icon: Diamond, color: '#4e79d9' },
  { name: 'OpenAI', icon: Flower, color: '#168365' },
  { name: 'Anthropic Claude', icon: SunMedium, color: '#c16139' },
  { name: 'Groq', icon: Cpu, color: '#d34d38' },
  { name: 'OpenRouter', icon: Network, color: '#795ccf' },
  { name: 'DeepSeek', icon: Waves, color: '#3774c8' },
]
const hosted = 'Included with Genie'
const models = ['Balanced', 'Quick', 'Reasoning']
type Status = 'key' | 'testing' | 'ready' | 'failed'
type Connection = { model: string; fast: string; status: Status; checks: number }
type Choice = { provider: string; model: string; fast: string; language: string; length: string }
const initial: Choice = {
  provider: hosted,
  model: 'Balanced',
  fast: '',
  language: 'English',
  length: 'Short',
}
const fresh: Connection = { model: 'Balanced', fast: '', status: 'key', checks: 0 }

function Dosa() {
  return (
    <svg aria-hidden="true" viewBox="0 0 340 168" className="dish" fill="none">
      <defs>
        <linearGradient id="pan" x1="0" y1="0" x2=".7" y2=".9">
          <stop stopColor="#fcffea" />
          <stop offset="1" stopColor="#f8e8c8" />
        </linearGradient>
        <linearGradient id="gold" x1="0" y1="0" x2="0" y2="1">
          <stop stopColor="#c5641d" />
          <stop offset=".22" stopColor="#ffc96b" />
          <stop offset=".48" stopColor="#ffdf91" />
          <stop offset=".84" stopColor="#ef9c39" />
          <stop offset="1" stopColor="#ad4a19" />
        </linearGradient>
        <pattern id="speckle" width="17" height="12" patternUnits="userSpaceOnUse">
          <circle cx="3" cy="3" r="1.3" fill="#ae4a12" />
          <circle cx="11" cy="9" r="1.8" fill="#f5a139" />
          <path d="M11 2h3M5 9l2 -1" stroke="#bd6521" strokeWidth="1.2" strokeLinecap="round" />
        </pattern>
      </defs>
      <g transform="rotate(-9 172 90)">
        <ellipse cx="170" cy="96" rx="123" ry="63" fill="#274f39" opacity=".12" />
        <ellipse cx="170" cy="88" rx="124" ry="63" fill="url(#pan)" stroke="#fffdfa" strokeWidth="4" />
        <ellipse cx="170" cy="88" rx="113" ry="55" stroke="#e6ca93" strokeWidth="1.5" />
        <path d="M69 66Q105 53 236 48Q265 53 276 98L246 125L97 127Q68 95 69 66" fill="#3f7952" />
        <path
          d="M78 73L265 96M93 83L86 115M111 86L110 121M132 86L130 124M243 75L228 120M258 75L242 115"
          stroke="#86aa64"
          strokeWidth="2"
        />
        {[
          ['#e67926', 121, 56],
          ['#fff2c8', 169, 51],
          ['#94bc5f', 218, 55],
        ].map(([c, x, y], i) => (
          <g key={i} transform={'translate(' + x + ' ' + y + ')'}>
            <ellipse cy="4" rx="23" ry="15" fill="#be995c" />
            <ellipse rx="23" ry="15" fill="white" />
            <ellipse cy="1" rx="19" ry="11" fill={String(c)} />
            <path d="M-8 -2Q0 -7 4 1Q-2 4 -8 -2M3 0Q8 -7 11 -5Q11 0 3 0" fill="#41724b" />
            <circle cx="-7" cy="5" r="1.2" fill="#623817" />
            <circle cx="2" cy="5" r="1" fill="#623817" />
          </g>
        ))}
        <path d="M60 90L253 77L274 111L60 121Z" fill="#1c3625" opacity=".3" />
        <path
          d="M69 75L257 72Q278 78 266 111L68 117Q50 103 69 75Z"
          fill="url(#gold)"
          stroke="#ae5620"
          strokeWidth="1.5"
        />
        <path d="M69 75L257 72Q278 78 266 111L68 117Q50 103 69 75Z" fill="url(#speckle)" opacity=".55" />
        <path d="M81 108Q147 90 256 101L258 105Q125 99 81 111" fill="#ad5517" opacity=".6" />
        <ellipse cx="69" cy="96" rx="14" ry="21" fill="#ffe0a0" stroke="#b45d1e" strokeWidth="1.5" />
        <ellipse cx="69" cy="96" rx="10" ry="17" fill="#893915" />
        <path d="M60 100L64 89L70 95L75 91L78 104L69 112Z" fill="#f5b825" />
        <circle cx="67" cy="101" r="3" fill="#578144" />
      </g>
      <g stroke="#ae6737" strokeWidth="2" strokeLinecap="round">
        <path d="M47 39v12M41 45h12M291 111v16M283 119h16M303 105v8M299 109h8" />
      </g>
    </svg>
  )
}

function App() {
  const [dark, setDark] = useState(false)
  const [saved, setSaved] = useState(initial)
  const [draft, setDraft] = useState(initial)
  const [connections, setConnections] = useState<Record<string, Connection>>({})
  const [notice, setNotice] = useState('')
  const [fail, setFail] = useState(false)
  const [search, setSearch] = useState('')
  const [removing, setRemoving] = useState(false)
  const cancel = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(cancel.current), [])
  const name = draft.provider
  const current = connections[name]
  const personal = name !== hosted
  const busy = current?.status === 'testing'
  const ready = !personal || current?.status === 'ready'
  const changed = Object.keys(initial).some((k) => saved[k as keyof Choice] !== draft[k as keyof Choice])
  const compatible = models.filter((m) => m.toLowerCase().includes(search.toLowerCase().trim()))
  const choice = (delta: Partial<Choice>) => {
    setDraft((d) => ({ ...d, ...delta }))
    setNotice('')
  }
  const pick = (s: string) => {
    if (s === name || busy) return
    const conf = connections[s] || fresh
    choice({ provider: s, model: conf.model, fast: conf.fast })
    setSearch('')
    setFail(false)
    setRemoving(false)
  }
  const setConnection = (value: Connection) => setConnections((cs) => ({ ...cs, [name]: value }))
  const modelChange = (model: string, fast: string) => {
    const alt = fast === model ? '' : fast
    choice({ model, fast: alt })
    setConnection({ ...current, model, fast: alt, status: 'key' })
  }
  const test = () => {
    setConnection({ ...current, status: 'testing' })
    setNotice('')
    cancel.current = window.setTimeout(() => {
      setConnection({ ...current, status: fail ? 'failed' : 'ready', checks: current.checks + 1 })
      setNotice(
        fail
          ? 'Simulated quota limit. Keep the active setup or try again.'
          : 'Sample test passed. Your choices are ready to apply.',
      )
      setFail(false)
    }, 550)
  }
  const reset = () => {
    window.clearTimeout(cancel.current)
    setDraft(initial)
    setSaved(initial)
    setConnections({})
    setRemoving(false)
    setSearch('')
    setFail(false)
    setNotice('Preview reset.')
  }
  const disconnect = () => {
    setConnections((c) => {
      const next = { ...c }
      delete next[name]
      return next
    })
    if (saved.provider === name) setSaved(initial)
    setDraft(saved.provider === name ? initial : saved)
    setSearch('')
    setFail(false)
    setRemoving(false)
    setNotice('Sample connection removed.')
  }
  const hinglish = draft.language === 'Hinglish'
  const extra = draft.length === 'Detailed'
  const checks = Object.values(connections).reduce((total, c) => total + c.checks, 0)
  const excerpt = hinglish
    ? 'Mysore Masala Dosa kaisa rahega? Veg hai, aur menu mein peanuts listed nahi hain.'
    : 'Try the Mysore Masala Dosa. It’s vegetarian, and the menu lists no peanuts.'
  const detail = hinglish
    ? 'Spice level 4/5 hai. Prep mein 12 minute aur delivery mein lagbhag 5 minute lagenge.'
    : 'Spice level is 4/5. Allow 12 minutes for preparation and about 5 minutes for delivery.'
  return (
    <div className={dark ? 'scene night' : 'scene'}>
      <Navbar>
        <span className="brand">
          <b>
            <CookingPot size={23} strokeWidth={2} />
          </b>
          Twiggy <em>Genie</em>
        </span>
        <span className="tag">
          <FlaskConical size={14} />
          Offline preview
        </span>
        <Button className="quiet reset" onClick={reset} aria-label="Reset preview">
          <RotateCcw size={15} />
          <span>Reset</span>
        </Button>
        <Button
          className="square"
          onClick={() => setDark((x) => !x)}
          aria-label={dark ? 'Use light theme' : 'Use dark theme'}
        >
          {dark ? <Sun size={17} /> : <Moon size={17} />}
        </Button>
      </Navbar>
      <main className="wrap">
        <HeroHighlight>
          <div>
            <div className="eyebrow">Account settings</div>
            <h1>
              AI <Highlight>assistant</Highlight>
            </h1>
            <p>Choose the model behind Genie and how it replies.</p>
          </div>
          <div className="active" aria-live="polite">
            <span className="indicator">
              <CircleCheck size={15} />
              Active in preview
            </span>
            <strong>
              {saved.provider}
              <span> · {saved.model}</span>
            </strong>
          </div>
        </HeroHighlight>
        <BentoGrid>
          <BentoGridItem className="controls">
            <div className="section-title">
              <i>
                <SlidersHorizontal size={19} />
              </i>
              <div>
                <h2>AI provider</h2>
                <p>Use the included option or connect your own account.</p>
              </div>
            </div>
            <HoverEffect
              label="AI provider"
              current={name}
              choose={pick}
              disabled={busy}
              items={[
                {
                  value: hosted,
                  className: 'default',
                  description: 'No API key needed',
                  content: (
                    <>
                      <Cloud size={21} />
                      <span>
                        {hosted}
                        <small>No API key needed</small>
                      </span>
                      {!personal ? <CircleCheck size={19} /> : <CircleDashed size={18} />}
                    </>
                  ),
                },
                ...providers.map(({ name: s, icon: Icon, color }) => ({
                  value: s,
                  description: connections[s]?.status === 'ready' ? 'Sample model tested' : undefined,
                  content: (
                    <>
                      <Icon size={19} style={{ color }} />
                      <span>{s}</span>
                      {s === name ? (
                        <Check size={15} />
                      ) : connections[s]?.status === 'ready' ? (
                        <BadgeCheck size={14} aria-label="Tested" />
                      ) : null}
                    </>
                  ),
                })),
              ]}
            />
            {personal ? (
              <div className="connection">
                <div className="line">
                  <strong>
                    <KeyRound size={15} /> {name}
                  </strong>
                  <span
                    aria-live="polite"
                    className={
                      'flag ' + (busy ? '' : ready ? 'ok' : current?.status === 'failed' ? 'bad' : '')
                    }
                  >
                    {busy
                      ? 'Checking…'
                      : ready
                        ? 'Model tested'
                        : !current
                          ? 'No key'
                          : current.status === 'failed'
                            ? 'Test failed'
                            : 'Needs test'}
                  </span>
                </div>
                {!current ? (
                  <>
                    <p>Try a sample connection. No real API key or provider credits are used.</p>
                    <Button
                      className="outlined"
                      onClick={() => {
                        setConnection(fresh)
                        setNotice('Sample key added. Choose a model to test.')
                      }}
                    >
                      Use sample key <ArrowRight size={15} />
                    </Button>
                  </>
                ) : (
                  <>
                    <div className="line">
                      <code>
                        <Lock size={13} /> •••• demo
                      </code>
                      <Button className="link danger" disabled={busy} onClick={() => setRemoving(true)}>
                        Disconnect
                      </Button>
                    </div>
                    {removing && (
                      <AnimatedModal
                        title={'Disconnect ' + name + '?'}
                        onDismiss={() => setRemoving(false)}
                      >
                        <p>
                          Remove this sample connection?{' '}
                          {saved.provider === name
                            ? 'This resets the active preview to Genie.'
                            : 'Other connections will stay available.'}
                        </p>
                        <div className="modal-actions">
                          <Button className="outlined" onClick={() => setRemoving(false)}>
                            Keep connection
                          </Button>
                          <Button className="outlined danger" onClick={disconnect}>
                            <X size={15} />
                            Remove connection
                          </Button>
                        </div>
                      </AnimatedModal>
                    )}
                    <Input
                      label="Find a model"
                      type="search"
                      disabled={busy}
                      placeholder="Search example models"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                    />
                    <div className="two">
                      <Field label="Ordering model">
                        <span className="select tw-block">
                          <select
                            aria-label="Ordering model"
                            disabled={busy}
                            value={draft.model}
                            onChange={(e) => modelChange(e.target.value, draft.fast)}
                          >
                            {Array.from(new Set([draft.model, ...compatible])).map((m) => (
                              <option key={m}>{m}</option>
                            ))}
                            {!search && <option disabled>Text only · no tools</option>}
                          </select>
                          <ChevronDown size={15} />
                        </span>
                      </Field>
                      <Field label="Fast model (optional)">
                        <span className="select tw-block">
                          <select
                            aria-label="Fast model"
                            disabled={busy}
                            value={draft.fast}
                            onChange={(e) => modelChange(draft.model, e.target.value)}
                          >
                            <option value="">Use ordering model</option>
                            {models
                              .filter((m) => m !== draft.model)
                              .map((m) => (
                                <option key={m}>{m}</option>
                              ))}
                          </select>
                          <ChevronDown size={15} />
                        </span>
                      </Field>
                    </div>
                    <p className="hint">
                      {!compatible.length
                        ? 'No matches. Current model retained.'
                        : 'Sample models only. The fast model handles summaries.'}
                    </p>
                    <div className="test">
                      <Button
                        className="outlined"
                        onClick={test}
                        status={
                          busy
                            ? 'loading'
                            : ready
                              ? 'success'
                              : current.status === 'failed'
                                ? 'error'
                                : 'idle'
                        }
                      >
                        {current.status === 'key' && <FlaskConical size={15} />}
                        {busy ? 'Checking…' : 'Test model'}
                      </Button>
                      <Label className="check">
                        <input
                          disabled={busy}
                          type="checkbox"
                          checked={fail}
                          onChange={(e) => setFail(e.target.checked)}
                        />
                        Simulate quota error
                      </Label>
                    </div>
                  </>
                )}
              </div>
            ) : null}
            <div className="rule" />
            <div className="section-title">
              <i>
                <Languages size={19} />
              </i>
              <h2>Reply preferences</h2>
            </div>
            <div className="pref">
              <strong>Language</strong>
              <Tabs
                label="Language"
                values={['English', 'Hinglish']}
                current={draft.language}
                choose={(language) => choice({ language })}
              />
            </div>
            <div className="pref">
              <strong>Answer length</strong>
              <Tabs
                label="Answer length"
                values={['Short', 'Detailed']}
                current={draft.length}
                choose={(length) => choice({ length })}
              />
            </div>
            {notice && (
              <div role="status" className={'feedback ' + (current?.status === 'failed' ? 'warn' : '')}>
                {current?.status === 'failed' ? <TriangleAlert size={16} /> : <Check size={16} />}
                {notice}
              </div>
            )}
            <footer>
              <p>
                {busy
                  ? 'Checking the sample…'
                  : removing
                    ? 'Confirm removal or keep this connection.'
                    : !ready
                      ? 'Connect and test the model to apply.'
                      : !changed
                        ? 'No pending changes.'
                        : 'Applies to new chats in this preview.'}
              </p>
              <Button
                accent
                className="primary"
                disabled={!ready || !changed || removing}
                onClick={() => {
                  setSaved(draft)
                  setNotice('Settings applied to this preview.')
                }}
              >
                Apply settings <Check size={16} />
              </Button>
            </footer>
          </BentoGridItem>
          <aside>
            <BentoGridItem className="sample">
              <div className="line">
                <strong>
                  <Sparkles size={17} /> Sample reply
                </strong>
                <span className="caption">
                  {draft.language} · {draft.length}
                </span>
              </div>
              <div className="bubble">Something spicy and veg under ₹300. No peanuts.</div>
              <div className="answer">
                <span className="mini">
                  <CookingPot size={16} />
                </span>
                <div>
                  <strong>Genie</strong>
                  <TextGenerateEffect words={extra ? excerpt + ' ' + detail : excerpt} />
                </div>
              </div>
              <BackgroundGradient className="dish-card">
                <div className="art">
                  <Dosa />
                  <span>
                    <Star size={12} fill="currentColor" />
                    4.7
                  </span>
                </div>
                <div className="dish-info">
                  <div className="line">
                    <b>Mysore Masala Dosa</b>
                    <b>₹272</b>
                  </div>
                  <div className="line">
                    <span>Sweet Corner 85</span>
                    <span>~17 min</span>
                  </div>
                </div>
              </BackgroundGradient>
              <p className="question">
                {hinglish ? '₹272 ka order confirm karun?' : 'Shall I place this order for ₹272?'}
              </p>
              <p className="guard">
                <ShieldCheck size={17} />
                Diet checks and order confirmation stay on for every model.
              </p>
            </BentoGridItem>
            <BentoGridItem className="usage">
              <h3>Preview activity</h3>
              <div className="two">
                <div>
                  <small>Sample checks</small>
                  <b>{checks}</b>
                </div>
                <div>
                  <small>Real API calls</small>
                  <b>0</b>
                </div>
              </div>
              <p>Nothing leaves this page. Reload to clear the demo.</p>
            </BentoGridItem>
          </aside>
        </BentoGrid>
      </main>
    </div>
  )
}

createRoot(document.getElementById('root')!).render(
  <MotionConfig reducedMotion="user">
    <App />
  </MotionConfig>,
)
