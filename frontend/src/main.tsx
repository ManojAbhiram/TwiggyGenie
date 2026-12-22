import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ChefHat,
  CircleUser,
  History,
  MapPin,
  Moon,
  ShoppingBag,
  Menu,
  Sun,
  X,
  ChevronDown,
  Sparkles,
  CheckCircle,
  Utensils,
} from 'lucide-react'
import '@fontsource-variable/dm-sans'
import '@fontsource/instrument-serif/latin-400-italic.css'
import './style.css'
import './responsive.css'
import { AppContext, useApp, type Panel, type Selection } from './lib/context'
import {
  api,
  events,
  errorText,
  Failure,
  session,
  dietNames,
  type AI,
  type Cart,
  type Dish,
  type Order,
  type Profile,
  type Message,
  type Point,
  type Params,
} from './lib/api'
import { AnimatedModal, StatefulButton as Button } from './components/ui/controls'
import { Navbar } from './components/ui/layout'
import { Gallery, SelectionView, Assistant } from './features/Explore'
import { Bag, HistoryView, Receipt } from './features/Checkout'
import { Account, Preferences, Tokens } from './features/Settings'
import { Group } from './features/Group'
import { Recommendations } from './features/Recommendations'
import { activeDecision, approvalReply, matchingReview } from './lib/meal'
import { SessionGuard, endSession } from './features/SessionGuard'
import { AccountCallback, type AccountLink, type AuthOptions } from './features/AccountAccess'

const empty: Cart = {
  lines: [],
  revision: 0,
  warnings: [],
  constraints: {},
  total: 0,
  eta_minutes: 0,
}
const route: Record<string, Panel> = {
  '/login': 'login',
  '/profile': 'account',
  '/settings/ai': 'ai',
  '/orders': 'orders',
  '/cart': 'cart',
}
const captions: Record<Panel, string> = {
  '': '',
  account: 'Your profile',
  location: 'Delivery location',
  login: 'Welcome to Twiggy Genie',
  ai: 'AI assistant',
  cart: 'Your cart',
  dish: 'Dish details',
  menu: 'Restaurant menu',
  tokens: 'Connected assistants',
  orders: 'Orders',
  nav: 'Menu',
  filter: 'Filters',
  group: 'Group order',
}
function readAccountLink(): AccountLink | null {
  const params = new URLSearchParams(location.hash.slice(1))
  for (const kind of ['reset', 'verify', 'google'] as const) {
    if (params.has(kind)) {
      history.replaceState(null, '', location.pathname + location.search)
      return { kind, value: params.get(kind)!.slice(0, 256) }
    }
  }
  return null
}
function App() {
  const [link, setLink] = useState(readAccountLink)
  const [authOptions, setAuthOptions] = useState<AuthOptions>({
    google: false,
    mail: false,
    idle_seconds: 600,
  })
  const [invite, setInvite] = useState('')
  const [progress, setProgress] = useState('')
  const [profile, setProfile] = useState<Profile | null>(null),
    [cities, setCities] = useState<Point[]>([]),
    [guest, setGuest] = useState('Bengaluru')
  const [cart, setCart] = useState(empty),
    [old, setOld] = useState<Cart>(),
    [ai, setAI] = useState<AI>()
  const [panel, setPanel] = useState<Panel>(''),
    [selected, select] = useState<Selection>({}),
    [notice, notify] = useState('')
  const [draft, setDraft] = useState(''),
    [messages, setMessages] = useState<Message[]>([]),
    [order, receipt] = useState<Order>()
  const [busy, working] = useState(false),
    [sending, stream] = useState(false),
    [interrupted, hold] = useState('')
  // A response for an earlier owner or cart read must never replace a newer one.
  const lock = useRef(false),
    version = useRef(0),
    turnEpoch = useRef(0),
    current = useRef<Profile | null>(null),
    after = useRef<Panel>('')
  const [ready, init] = useState(false)
  const [canInspect, offerInspection] = useState(false)
  const draftFor = useRef<string | undefined>(undefined)
  function type(value: string) {
    if (!draft || !value) draftFor.current = activeDecision(cart)
    setDraft(value)
  }
  const city = profile?.city || guest
  function open(to: Panel, selection?: Selection) {
    if (to !== 'group') setInvite('')
    if (selection) select(selection)
    if (!current.current && ['orders', 'ai', 'tokens', 'account'].includes(to)) {
      after.current = to
      to = 'login'
    }
    if (!to) after.current = ''
    setPanel(to)
  }
  function account(p: Profile | null, external = false) {
    const prev = current.current
    if (prev && !p) endSession(prev.session.id)
    version.current++
    session(p)
    current.current = p
    setProfile(p)
    if (prev?.id !== p?.id) {
      turnEpoch.current++
      if (prev) select({})
      setMessages([])
      type('')
      setProgress('')
      setCart(empty)
      setOld(undefined)
      setAI(undefined)
      receipt(undefined)
      hold('')
    } else if (external && p && p.conversation_id === prev?.conversation_id) {
      // Keep the external-change review gate until the user checks this cart.
      return
    } else if (p && prev && p !== prev) {
      // A profile edit or a new conversation can invalidate the review even
      // when item quantities and prices are unchanged.
      setCart((c) => ({ ...c, preview: null, proposal: null }))
      setOld(undefined)
    }
    if (!p) {
      setMessages([])
      type('')
      open('')
      return
    }
    if (prev?.conversation_id !== p.conversation_id) {
      setMessages([])
      const target = p,
        epoch = turnEpoch.current
      api<{ messages: Message[] }>('/conversations/' + p.conversation_id)
        .then((r) => {
          if (target === current.current && epoch === turnEpoch.current && !lock.current)
            setMessages(r.messages || [])
        })
        .catch(() => {})
    }
    const target = after.current
    after.current = ''
    open(target)
  }
  function settings(a: AI) {
    setAI(a)
    const p = current.current
    if (p && a.conversation_id && a.conversation_id !== p.conversation_id)
      account({ ...p, conversation_id: a.conversation_id })
  }
  async function reload(external = true) {
    const id = ++version.current
    if (!current.current) return
    const c = await api<Cart>('/cart')
    if (id !== version.current) return
    if (
      external &&
      (cart.revision !== c.revision ||
        cart.preview?.decision_id !== c.preview?.decision_id ||
        cart.proposal?.decision_id !== c.proposal?.decision_id)
    ) {
      setOld(cart)
      notify('Cart changed elsewhere. Review the updated items before approving.')
    }
    setCart(c)
    if (external && cart.revision !== c.revision) {
      // A second tab may have changed profile exclusions or delivery city.
      const latest = await api<Profile>('/profile')
      if (
        id === version.current &&
        !lock.current &&
        JSON.stringify({ ...latest, session: null }) !==
          JSON.stringify({ ...current.current, session: null })
      )
        account(latest, true)
    }
  }
  const recoveryKey = (p: Profile) => 'twiggy-pending-' + p.id
  async function recover(key = interrupted) {
    const p = current.current
    if (!key || !p || lock.current || !/^\/(requests|order-actions)\/[\w-]+$/.test(key)) return
    offerInspection(false)
    for (let i = 0; i < 3; i++) {
      if (current.current !== p || lock.current) return
      try {
        const status = await api<{
          status: string
          order_id?: string
          result?: Order & { order?: Order }
        }>(key)
        if (!['unknown', 'pending'].includes(status.status)) {
          const result = status.result?.order || status.result
          const oid = status.order_id || result?.order_id
          const restored = oid ? await api<Order>('/orders/' + oid) : undefined
          await reload(false)
          if (current.current !== p) return
          if (restored) {
            receipt(restored)
            open('orders')
          }
          sessionStorage.removeItem(recoveryKey(p))
          hold('')
          notify(
            restored
              ? 'Your receipt has been recovered.'
              : 'Cart refreshed. Check its current state before continuing.',
          )
          return
        }
      } catch {}
      await new Promise((r) => setTimeout(r, 900 * (i + 1)))
    }
    if (current.current === p) {
      notify('A response is still missing. Check status before continuing.')
      offerInspection(key.startsWith('/requests/'))
    }
  }
  async function inspect() {
    const owner = current.current
    if (!owner || !canInspect || !interrupted.startsWith('/requests/')) return
    try {
      const fresh = await api<Cart>('/cart')
      if (current.current !== owner) return
      setCart(fresh)
      setOld(cart)
      sessionStorage.removeItem(recoveryKey(owner))
      hold('')
      offerInspection(false)
      open('cart')
      notify('Cart refreshed without retrying. Review all items and totals before continuing.')
    } catch (e) {
      notify(errorText(e))
    }
  }
  useEffect(() => {
    const expire = () => {
      if (!current.current) return
      account(null)
      notify('Session expired. Please sign in again.')
    }
    const joinGroup = () => {
      const incoming = readAccountLink()
      if (incoming) {
        open('')
        setLink(incoming)
        return true
      }
      if (!window.location.hash.startsWith('#group=')) return false
      const value = window.location.hash.slice(7)
      history.replaceState(null, '', '/')
      if (!/^[\w-]{48}$/.test(value)) {
        notify('This group invite looks incomplete. Ask the host for a new link.')
        return true
      }
      setInvite(value)
      setPanel('group')
      return true
    }
    window.addEventListener('expired', expire)
    api<AuthOptions>('/auth/options')
      .then(setAuthOptions)
      .catch(() => notify('Could not load all sign-in options. Refresh to try again.'))
    api<{ cities: Point[] }>('/cities')
      .then((r) => setCities(r.cities))
      .catch(() => notify('Unable to load delivery cities. Refresh the page.'))
    api<Profile>('/profile')
      .then(account)
      .catch((e) => {
        if (e.status !== 401) notify(errorText(e))
      })
      .finally(() => {
        init(true)
        window.addEventListener('hashchange', joinGroup)
        if (joinGroup() || link) return
        const path = window.location.pathname
        if (route[path] || path.startsWith('/orders/')) open(route[path] || 'orders')
        if (path !== '/') history.replaceState(null, '', '/')
      })
    return () => {
      window.removeEventListener('expired', expire)
      window.removeEventListener('hashchange', joinGroup)
    }
  }, [])
  useEffect(() => {
    if (!profile) return
    let active = true
    reload(false).catch((e) => notify(errorText(e)))
    api<AI>('/me/ai')
      .then((a) => {
        if (active) setAI(a)
      })
      .catch(() => {})
    api<{ orders: Order[] }>('/orders')
      .then((r) => {
        if (active) receipt(r.orders.find((o) => !['DELIVERED', 'CANCELLED'].includes(o.status)))
      })
      .catch(() => {})
    const pending = sessionStorage.getItem(recoveryKey(profile))
    if (pending) {
      hold(pending)
      void recover(pending)
    }
    return () => {
      active = false
    }
  }, [profile])
  useEffect(() => {
    if (!profile) return
    const poll = () => {
      if (!lock.current && document.visibilityState === 'visible')
        reload().catch((e) => notify(errorText(e)))
    }
    const timer = setInterval(poll, panel === 'group' ? 4000 : 18000)
    window.addEventListener('focus', poll)
    return () => {
      window.removeEventListener('focus', poll)
      clearInterval(timer)
    }
  }, [profile, cart, panel])
  useEffect(() => {
    if (!order || ['CANCELLED', 'DELIVERED'].includes(order.status)) return
    const s = new EventSource('/api/orders/' + order.order_id + '/events')
    s.onmessage = (e) => {
      const o = JSON.parse(e.data)
      if (o.order_id === order.order_id) receipt(o)
    }
    s.onerror = () => {
      if (s.readyState === EventSource.CLOSED) notify('Tracking paused. Open Orders to refresh.')
    }
    return () => s.close()
  }, [order?.order_id, order?.status])
  function reset() {
    if (!profile || lock.current || interrupted) return
    if (
      !window.confirm(
        'Start a new chat? This retires any approval but keeps your cart and meal limits.',
      )
    )
      return
    api<{ conversation_id: string }>('/conversations', 'POST', {})
      .then((r) => {
        account({ ...profile, ...r })
        type('')
        notify('New chat started. Your cart is saved.')
      })
      .catch((e) => notify(errorText(e)))
  }
  function add(d: Dish) {
    select({ dish: d })
    if (!profile) {
      after.current = 'dish'
      open('login')
      return
    }
    void mutate({
      operation: 'add',
      dish_id: d.id,
      quantity: d.quantity || 1,
      ...(d.constraints && Object.keys(d.constraints).length ? { constraints: d.constraints } : {}),
    })
  }
  // Persist only an owner-checked read path. Never retry writes after a lost acknowledgement.
  async function transact(task: (id: string) => Promise<void>, approval = false, chat = false) {
    if (!profile || lock.current || interrupted) return
    lock.current = true
    working(true)
    notify('')
    version.current++
    const id = crypto.randomUUID(),
      store = recoveryKey(profile)
    const lookup =
      approval && cart.preview ? '/order-actions/' + cart.preview.action_id : '/requests/' + id
    let lost = false,
      started = false
    try {
      if (approval) {
        const fresh = await api<Cart>('/cart')
        if (!matchingReview(cart, fresh) || old) {
          setOld(cart)
          setCart(fresh)
          notify('Cart changed elsewhere. Review the updated cart.')
          return
        }
      }
      if (current.current !== profile) return
      sessionStorage.setItem(store, lookup)
      started = true
      await task(id)
      sessionStorage.removeItem(store)
      if (!old || !chat) setOld(undefined)
    } catch (e) {
      if (!started) {
        notify(errorText(e))
        return
      }
      if (e instanceof Failure && e.status > 0 && e.status < 500) {
        sessionStorage.removeItem(store)
        if (e.code.startsWith('STALE')) setOld(cart)
        notify(e.message)
      } else {
        lost = true
        hold(lookup)
        open('')
        notify('Connection interrupted. Checking the result…')
      }
    } finally {
      if (current.current === profile) await reload(false).catch((e) => notify(errorText(e)))
      lock.current = false
      working(false)
      if (lost && current.current === profile) void recover(lookup)
    }
  }
  async function mutate(args: Params) {
    if (!profile) return open('login')
    if (interrupted) {
      open('')
      notify('Check the interrupted request first.')
      window.scrollTo({ top: 0 })
      return
    }
    if (args.tool !== 'cancel_order') open(window.innerWidth < 1024 ? 'cart' : '')
    await transact(async (id) => {
      const tool = args.tool || 'add_to_cart'
      const path = tool === 'cancel_order' ? '/orders/' + args.order_id + '/cancel' : '/cart/actions'
      const payload =
        tool === 'cancel_order'
          ? { request_id: id }
          : {
              tool,
              ...(tool === 'add_to_cart' ? { expected_revision: cart.revision } : {}),
              ...args,
              request_id: id,
            }
      const r = await api<Order | Cart>(path, 'POST', payload)
      if (current.current !== profile) return
      if ('order_id' in r) {
        receipt(r)
        open('orders')
      } else if ('constraints' in r) setCart(r)
    }, args.tool === 'place_order')
  }
  async function send(text: string, action?: 'approve' | 'decline') {
    text = text.trim()
    if (!text || lock.current || interrupted) return
    if (!profile) {
      type(text)
      open('login')
      return
    }
    if (action === 'approve' && draft.trim()) return
    const approving = action === 'approve' || approvalReply(text)
    const decision = activeDecision(cart)
    const bound = !!action || draftFor.current === decision
    if (approving && (old || !bound || (!!cart.preview && !decision))) {
      type('')
      open('cart')
      notify('Review the current cart before approving. No order was placed.')
      return
    }
    // Do not send an approval token on a stale draft, even for consent
    // phrasing the server understands but the UI has never seen.
    const decision_id = old || !bound ? undefined : decision
    const approval = !!cart.preview && approving
    const from = messages.concat({ role: 'user', content: text })
    await transact(
      async (turn_id) => {
        turnEpoch.current++
        stream(true)
        setProgress('')
        if (action !== 'decline') type('')
        setMessages(from)
        let reply: Message = { role: 'assistant', content: '' }
        let done = false
        try {
          for await (const e of events({
            text,
            action,
            conversation_id: profile.conversation_id,
            turn_id,
            decision_id,
          })) {
            if (current.current !== profile) break
            if (e.type === 'Done') {
              done = true
              break
            }
            if (e.type === 'ProgressDelta') {
              setProgress(e.text || '')
              continue
            }
            if (e.type === 'TextDelta') {
              setProgress('')
              reply = { ...reply, content: reply.content + (e.text || '') }
            }
            if (e.type === 'ToolFinished')
              reply = {
                ...reply,
                tools: [...(reply.tools || []), [e.name, e.summary].filter(Boolean).join(' · ')],
              }
            if (e.type === 'Results')
              reply = {
                ...reply,
                dishes: e.dishes?.map((d) => ({
                  ...d,
                  quantity: e.quantity,
                  constraints: e.constraints,
                })),
              }
            if (e.type === 'Error') {
              done = true
              if (approval) throw new Error('Check approval outcome')
              reply = {
                ...reply,
                content:
                  e.message || 'Assistant unavailable. Use the menu and cart controls to continue.',
              }
            }
            if (e.type === 'CartUpdated' && e.cart) {
              setCart(e.cart)
              if (
                e.cart.revision !== cart.revision ||
                e.cart.preview?.decision_id !== cart.preview?.decision_id
              )
                setOld(undefined)
            }
            if (e.type === 'OrderUpdated' && e.order) {
              receipt(e.order)
              open(action === 'approve' ? 'orders' : '')
            }
            if (e.type === 'PreviewReady' && innerWidth < 1024) open('cart')
            setMessages([...from, reply].slice(-20))
          }
          if (!done) throw new Error('Incomplete stream')
        } finally {
          setProgress('')
          stream(false)
        }
      },
      approval,
      true,
    )
  }
  useEffect(() => {
    if (!notice || interrupted) return
    const timer = setTimeout(() => notify(''), 6500)
    return () => clearTimeout(timer)
  }, [notice, interrupted])
  const ctx = {
    profile,
    cities,
    city,
    changeCity: setGuest,
    cart,
    old,
    account,
    ai,
    settings,
    order,
    receipt,
    reload,
    busy,
    interrupted,
    recover,
    notice,
    notify,
    panel,
    open,
    selected,
    mutate,
    add,
    sending,
    progress,
    messages,
    draft,
    type,
    send,
    reset,
  }
  return (
    <AppContext.Provider value={ctx}>
      <Navigation />
      {profile && <SessionGuard key={profile.session.id} session={profile.session} />}
      <main className="wrap">
        {interrupted && (
          <div className="problem" role="alert">
            Checking whether your {interrupted.startsWith('/order-actions/') ? 'order' : 'action'}{' '}
            went through. Reference {interrupted.split('/').pop()}{' '}
            <Button onClick={() => recover()}>Refresh status</Button>
            {canInspect && interrupted.startsWith('/requests/') && (
              <>
                <p>
                  No action will be retried. Compare the current cart and order history before
                  requesting a new change.
                </p>
                <Button className="outline" onClick={inspect}>
                  Review current cart
                </Button>
              </>
            )}
          </div>
        )}
        <div className={profile ? 'workspace' : 'workspace wide'}>
          <div className="content">
            <Assistant />
            <Recommendations />
            <Gallery />
          </div>
          {profile && (
            <aside className="side">
              {order && <Receipt order={order} />}
              {panel !== 'cart' && <Bag />}
            </aside>
          )}
        </div>
        <footer>
          <ChefHat size={18} /> Twiggy Genie <span>Simulated orders · No payment</span>
        </footer>
      </main>
      {ready && panel && (
        <AnimatedModal key={panel} title={captions[panel]} onDismiss={() => open('')}>
          <Button className="icon close" aria-label="Close" onClick={() => open('')}>
            <X />
          </Button>
          {notice && (
            <div className="notice inline" role="alert">
              {notice}
              <Button className="icon" aria-label="Dismiss" onClick={() => notify('')}>
                <X />
              </Button>
            </div>
          )}
          {panel === 'cart' ? (
            <Bag />
          ) : panel === 'group' ? (
            <Group invite={invite} />
          ) : panel === 'orders' ? (
            <HistoryView />
          ) : panel === 'nav' ? (
            <NavLinks />
          ) : panel === 'ai' ? (
            <Preferences />
          ) : panel === 'tokens' ? (
            <Tokens />
          ) : ['menu', 'dish'].includes(panel) ? (
            <SelectionView />
          ) : (
            <Account
              options={authOptions}
              onOrderEmailsChange={(enabled) => {
                const p = current.current
                if (p) account({ ...p, order_emails: enabled }, true)
              }}
            />
          )}
        </AnimatedModal>
      )}
      {ready && link && (
        <AccountCallback key={link.kind + link.value} link={link} onClose={() => setLink(null)} />
      )}
      {notice && !panel && (
        <div className="notice toast" role="status">
          {notice}
          <Button className="icon" aria-label="Dismiss" onClick={() => notify('')}>
            <X />
          </Button>
        </div>
      )}
    </AppContext.Provider>
  )
}
function NavLinks() {
  const { open } = useApp()
  return (
    <nav>
      <Button
        className="navlink active"
        onClick={() => {
          open('')
          window.scrollTo({ top: 0, behavior: 'smooth' })
        }}
      >
        <Utensils />
        Explore
      </Button>
      <Button className="navlink" onClick={() => open('orders')}>
        <History />
        Orders
      </Button>
      <Button className="navlink" onClick={() => open('ai')}>
        <Sparkles />
        AI settings
      </Button>
    </nav>
  )
}
function Navigation() {
  const { city, profile, open, cart, order } = useApp()
  const [dark, theme] = useState(localStorage.getItem('theme') === 'dark')
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    localStorage.setItem('theme', dark ? 'dark' : 'light')
  }, [dark])
  const count = cart.lines.reduce((n, l) => n + l.quantity, 0)
  return (
    <Navbar>
      <a href="/" className="brand">
        <img src="/genie.svg" alt="" />
        Twiggy<span>Genie</span>
      </a>
      <Button className="location" onClick={() => open('location')}>
        <MapPin />
        {city}
        <ChevronDown />
      </Button>
      <NavLinks />
      <Button
        className="icon theme"
        aria-label={dark ? 'Light mode' : 'Dark mode'}
        onClick={() => theme(!dark)}
      >
        {dark ? <Sun /> : <Moon />}
      </Button>
      {order && (
        <Button className="icon track" aria-label="Track order" onClick={() => open('orders')}>
          <CheckCircle />
        </Button>
      )}
      <Button
        className="icon bagButton"
        aria-label={'Cart, ' + count + ' items'}
        onClick={() => open('cart')}
      >
        <ShoppingBag />
        {count > 0 && <b>{count}</b>}
      </Button>
      <Button
        className={profile ? 'avatar' : 'primary signin'}
        aria-label={profile ? 'Your profile' : 'Sign in'}
        onClick={() => open(profile ? 'account' : 'login')}
      >
        {profile ? (
          profile.email.slice(0, 1).toUpperCase()
        ) : (
          <>
            <CircleUser />
            <span>Sign in</span>
          </>
        )}
      </Button>
      <Button className="icon mobile" aria-label="Open menu" onClick={() => open('nav')}>
        <Menu />
      </Button>
    </Navbar>
  )
}
createRoot(document.getElementById('root')!).render(<App />)
