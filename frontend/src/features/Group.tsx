import { useEffect, useRef, useState } from 'react'
import { Check, Clock, Copy, Link2, Link2Off, Plus, ShieldCheck, Users } from 'lucide-react'
import { Input, StatefulButton as Button } from '../components/ui/controls'
import { api, errorText, Failure, money, pic, when, type Dish } from '../lib/api'
import { useApp } from '../lib/context'
import '../group.css'

type Added = { dish_id: string; name: string; quantity: number; subtotal: number }
type LinkInfo = {
  active: true
  id: string
  restaurant: string
  expires_at: number
  additions: (Added & { nickname: string })[]
}
type Offer = Pick<Dish, 'id' | 'price' | 'spice_level' | 'prep_minutes' | 'rating'>
type Item = Pick<Dish, 'name' | 'allergens' | 'veg_type' | 'jain_friendly'> & { offers: Offer[] }
type Menu = { restaurant: string; dishes: Item[]; expires_at: number }
type Attempt = { request_id: string; nickname: string; dish_id: string; quantity: number }

function Heading({ restaurant, ends }: { restaurant: string; ends?: number }) {
  return (
    <div className="group-heading">
      <Users />
      <div>
        <h3>{restaurant}</h3>
        {ends && (
          <small>
            <Clock /> Link expires {when(ends)}
          </small>
        )}
      </div>
    </div>
  )
}

function Additions({ added, title }: { added: (Added & { nickname?: string })[]; title: string }) {
  if (!added.length) return null
  return (
    <section className="group-added" aria-label={title}>
      <div className="row">
        <strong>{title}</strong>
        <strong>{money(added.reduce((n, a) => n + a.subtotal, 0))}</strong>
      </div>
      {added.map((a, i) => (
        <div className="row" key={i}>
          <span>
            {a.nickname && <bdi>{a.nickname} · </bdi>}
            {a.quantity} × {a.name} ({a.dish_id})
          </span>
          <span>{money(a.subtotal)}</span>
        </div>
      ))}
    </section>
  )
}

function Host() {
  const { cart, open, reload, busy, interrupted } = useApp()
  const [group, setGroup] = useState<LinkInfo>()
  const [link, setLink] = useState<{ id: string; url: string }>()
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [ready, setReady] = useState(false)
  const version = useRef(0)

  // The main cart poll observes guest edits. Stop sharing also needs to be
  // visible across tabs even if no dishes changed.
  useEffect(() => {
    if (pending) return
    let open = true
    async function refresh() {
      const read = ++version.current
      try {
        const r = await api<LinkInfo | { active: false }>('/groups')
        if (!open || read !== version.current) return
        setGroup(r.active ? r : undefined)
        if (!r.active) setLink(undefined)
        setReady(true)
      } catch (e) {
        if (open && read === version.current) {
          setReady(false)
          setError(errorText(e))
        }
      }
    }
    void refresh()
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void refresh()
    }, 8000)
    return () => {
      open = false
      clearInterval(timer)
    }
  }, [cart.revision, cart.preview?.decision_id, cart.proposal?.decision_id, pending])

  async function toggle() {
    setPending(true)
    setError('')
    setCopied(false)
    version.current++
    try {
      if (group) {
        await api('/groups', 'DELETE', { id: group.id })
        setLink(undefined)
        setGroup(undefined)
        await reload()
      } else {
        const { invite, ...details } = await api<LinkInfo & { invite: string }>('/groups', 'POST', {
          expected_revision: cart.revision,
        })
        setGroup(details)
        setLink({ id: details.id, url: window.location.origin + '/#group=' + invite })
      }
    } catch (e) {
      setReady(false)
      setError(errorText(e))
    } finally {
      setPending(false)
    }
  }

  async function copy(url: string) {
    try {
      await navigator.clipboard.writeText(url)
      setCopied(true)
      setError('')
    } catch {
      setError('Select the invite link and copy it manually.')
    }
  }
  const canStart = !!cart.lines.length && !cart.preview && !cart.proposal && !cart.warnings.length
  return (
    <section className="group-order">
      <Heading
        restaurant={group?.restaurant || cart.lines[0]?.restaurant_name || 'Shared cart'}
        ends={group?.expires_at}
      />
      <p>
        Anyone with the link can add dishes from this restaurant. Only you can edit the cart, review
        it and place the order.
      </p>
      <small className="group-note">
        <ShieldCheck /> Your delivery details and preferences stay private. Your meal limits apply to
        every addition.
      </small>
      {error && (
        <p className="problem" role="alert">
          {error}
        </p>
      )}
      {!ready && !error && <p role="status">Checking invitation…</p>}
      {group ? (
        <>
          {link?.id === group.id ? (
            <>
              <Input
                label="Invite link"
                readOnly
                value={link.url}
                onFocus={(e) => e.target.select()}
              />
              <Button
                accent
                className="primary block"
                onClick={() => copy(link.url)}
                disabled={!ready || pending}
              >
                {copied ? (
                  <>
                    <Check /> Link copied
                  </>
                ) : (
                  <>
                    <Copy /> Copy link
                  </>
                )}
              </Button>
              <small>Copy it before closing this window. Share it only with people you trust.</small>
            </>
          ) : (
            <p>Sharing is active. To get a new link, stop sharing and create a new invite.</p>
          )}
          {group.additions.length ? (
            <Additions added={group.additions} title="Guest additions" />
          ) : (
            <p role="status">Waiting for guests to add dishes…</p>
          )}
          <Button
            className="outline block danger"
            status={pending ? 'loading' : 'idle'}
            onClick={toggle}
          >
            <Link2Off /> Stop sharing
          </Button>
        </>
      ) : canStart ? (
        <Button
          accent
          className="primary block"
          disabled={!ready || busy || !!interrupted}
          status={pending ? 'loading' : 'idle'}
          onClick={toggle}
        >
          <Link2 /> Create invite link
        </Button>
      ) : (
        <p>Add a dish and resolve any pending review or meal limits before inviting guests.</p>
      )}
      <small>
        Sharing ends after 30 minutes, when you edit or review the cart, or when you stop sharing.
        Dishes already added stay in your cart.
      </small>
      <Button className="link block" onClick={() => open('cart')}>
        Back to cart
      </Button>
    </section>
  )
}

function Guest({ invite }: { invite: string }) {
  const [menu, setMenu] = useState<Menu>()
  const [nickname, setNickname] = useState('')
  const [query, setQuery] = useState('')
  const [counts, setCounts] = useState<Record<string, number>>({})
  const [choices, choose] = useState<Record<string, string>>({})
  const [added, setAdded] = useState<Added[]>([])
  const [pending, setPending] = useState('')
  const [retry, setRetry] = useState<Attempt>()
  const [error, setError] = useState('')
  const [closed, setClosed] = useState(false)
  const [refresh, reload] = useState(0)
  const [feedback, setFeedback] = useState({ id: '', text: '' })
  const lock = useRef(false)
  useEffect(() => {
    let active = true
    setError('')
    api<Menu>('/groups/menu', 'POST', { invite })
      .then((r) => {
        if (active) setMenu(r)
      })
      .catch((e) => {
        if (!active) return
        if (e instanceof Failure && [410, 422].includes(e.status)) setClosed(true)
        else setError(errorText(e))
      })
    return () => {
      active = false
    }
  }, [invite, refresh])
  useEffect(() => {
    if (!menu) return
    const timer = window.setTimeout(
      () => setClosed(true),
      Math.max(0, menu.expires_at * 1000 - Date.now()),
    )
    return () => clearTimeout(timer)
  }, [menu])

  async function add(attempt: Attempt) {
    if (lock.current) return
    lock.current = true
    setFeedback({ id: '', text: '' })
    setError('')
    setPending(attempt.dish_id)
    try {
      const item = await api<Added>('/groups/add', 'POST', { ...attempt, invite })
      setRetry(undefined)
      setAdded((old) => [...old, item])
      setFeedback({
        id: item.dish_id,
        text: 'Added ' + item.quantity + ' × ' + item.name + ' to the shared cart.',
      })
    } catch (e) {
      if (e instanceof Failure && e.status === 410) setClosed(true)
      else if (e instanceof Failure && e.status < 500 && e.status !== 429) {
        setRetry(undefined)
        setFeedback({ id: attempt.dish_id, text: errorText(e) })
      } else {
        // The response may have been lost after the host's cart changed.
        // Keep the original payload and operation ID until a replay resolves it.
        setRetry(attempt)
      }
    } finally {
      lock.current = false
      setPending('')
    }
  }

  if (closed)
    return (
      <div className="group-order">
        <Heading restaurant="Sharing has ended" />
        <p role="status">This invite is no longer active. Ask the host for a new link.</p>
        {retry && <p>Ask the host to check your last addition before trying again.</p>}
        <Additions added={added} title="Your additions this visit" />
      </div>
    )
  if (!menu)
    return error ? (
      <div>
        <p role="alert">{error}</p>
        <Button className="outline" onClick={() => reload(refresh + 1)}>
          Retry
        </Button>
      </div>
    ) : (
      <p role="status">Opening the shared menu…</p>
    )
  const term = query.trim().toLowerCase()
  const dishes = menu.dishes.flatMap((item) => {
    const offers = item.offers.filter(
      (o) => item.name.toLowerCase().includes(term) || o.id.toLowerCase().includes(term),
    )
    if (!offers.length) return []
    const selected = offers.find((o) => o.id === choices[item.name]) || offers[0]
    return [{ ...item, ...selected, offers }]
  })
  const disabled = !!pending || !!retry
  return (
    <section className="group-order">
      <Heading restaurant={menu.restaurant} ends={menu.expires_at} />
      <p>
        Choose dishes for the shared cart. Only the host can remove items and place the order. Check
        the listed allergens yourself before adding.
      </p>
      <Input
        label="Your name for the host (optional)"
        maxLength={32}
        placeholder="Guest"
        autoComplete="off"
        value={nickname}
        disabled={disabled}
        onChange={(e) => setNickname(e.target.value)}
      />
      <Additions added={added} title="Your additions this visit" />
      <Input
        label="Search the menu"
        type="search"
        placeholder="Dish name or ID"
        value={query}
        disabled={disabled}
        onChange={(e) => setQuery(e.target.value)}
      />
      {!dishes.length && <p role="status">No matching dishes. Try a different name.</p>}
      {dishes.map((d) => (
        <article className="group-item" key={d.name}>
          <div className="group-dish">
            <img loading="lazy" width={58} height={58} src={pic(d.name)} alt="" />
            <div>
              <strong>{d.name}</strong>
              <small>
                {d.veg_type === 'veg' ? 'Veg' : d.veg_type === 'egg' ? 'Egg' : 'Non-veg'}
                {d.jain_friendly ? ' · Jain' : ''}
              </small>
              <small>
                {d.allergens.length
                  ? 'Contains ' + d.allergens.join(', ').replaceAll('_', ' ')
                  : 'No listed allergens'}
              </small>
              {d.offers.length === 1 && (
                <small>
                  {d.id} · Spice {d.spice_level}/5 · ★ {d.rating} · Prep {d.prep_minutes} min
                </small>
              )}
            </div>
          </div>
          {d.offers.length > 1 && (
            <fieldset className="dish-options" disabled={disabled}>
              <legend className="sr">Choose an option for {d.name}</legend>
              {d.offers.map((o) => (
                <label key={o.id} className={o.id === d.id ? 'chosen' : ''}>
                  <input
                    type="radio"
                    name={'group-' + d.name}
                    value={o.id}
                    checked={o.id === d.id}
                    onChange={() => choose({ ...choices, [d.name]: o.id })}
                  />
                  <span>
                    <strong>{money(o.price)}</strong> · {o.id}
                    <small>
                      Spice {o.spice_level}/5 · ★ {o.rating} · Prep {o.prep_minutes} min
                    </small>
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          <div className="group-controls">
            <select
              aria-label={'Portions of ' + d.name + ' ' + d.id}
              value={counts[d.id] || 1}
              disabled={disabled}
              onChange={(e) => setCounts({ ...counts, [d.id]: Number(e.target.value) })}
            >
              {[1, 2, 3, 4, 5].map((n) => (
                <option key={n} value={n}>
                  {n} × {money(d.price)}
                </option>
              ))}
            </select>
            <Button
              className="outline"
              aria-label={'Add ' + d.name + ' ' + d.id}
              disabled={disabled}
              status={pending === d.id ? 'loading' : 'idle'}
              onClick={() =>
                add({
                  nickname: nickname.trim(),
                  request_id: crypto.randomUUID(),
                  dish_id: d.id,
                  quantity: counts[d.id] || 1,
                })
              }
            >
              <Plus /> Add · {money(d.price * (counts[d.id] || 1))}
            </Button>
          </div>
          {feedback.id === d.id && (
            <p className="group-note" role="status">
              {feedback.text}
            </p>
          )}
          {retry?.dish_id === d.id && (
            <div className="problem" role="alert">
              The response was interrupted. Retry this same addition to check its status.
              <Button className="outline block" disabled={!!pending} onClick={() => add(retry)}>
                Retry safely
              </Button>
            </div>
          )}
        </article>
      ))}
    </section>
  )
}

export function Group({ invite }: { invite: string }) {
  return invite ? <Guest key={invite} invite={invite} /> : <Host />
}
