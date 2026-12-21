import { useEffect, useRef, useState } from 'react'
import {
  CircleCheck,
  Clock,
  MapPin,
  Minus,
  Plus,
  RefreshCw,
  ShoppingBag,
  Trash2,
  Truck,
  Users,
} from 'lucide-react'
import { StatefulButton as Button } from '../components/ui/controls'
import { BentoGridItem } from '../components/ui/layout'
import { api, errorText, money, when, pic, type Order, type Cart } from '../lib/api'
import { useApp } from '../lib/context'

const status = (s: string) =>
  s
    .toLowerCase()
    .replaceAll('_', ' ')
    .replace(/^./, (a) => a.toUpperCase())
const recap = (c: Cart) =>
  c.lines.map((l) => l.quantity + ' × ' + l.name + ' (' + l.dish_id + ')').join(', ') +
  ' · ' +
  money(c.total) +
  (c.eta_minutes ? ' · ' + c.eta_minutes + ' min' : '')
export function Bag() {
  const {
    cart,
    old,
    profile,
    mutate,
    open,
    reload,
    interrupted,
    busy,
    notify,
    send,
    type,
    panel,
    selected,
  } = useApp()
  const review = cart.preview,
    proposal = cart.proposal
  const decision = review || proposal
  const heading = useRef<HTMLHeadingElement>(null)
  const [time, tick] = useState(() => Date.now())
  const [locked, protect] = useState(true)
  const expired = !!decision && decision.expires_at * 1000 < time
  const second = review?.status === 'awaiting_second_approval'
  const pending = busy || !!interrupted
  useEffect(() => {
    if (!decision) return
    tick(Date.now())
    const timer = setInterval(() => tick(Date.now()), 1000)
    const delay = window.setTimeout(() => protect(false), 650)
    if (
      heading.current?.offsetParent &&
      (!panel || (panel === 'cart' && heading.current.closest('dialog')))
    )
      heading.current.focus()
    return () => {
      clearInterval(timer)
      clearTimeout(delay)
      protect(true)
    }
  }, [decision?.decision_id])
  function approve() {
    if (!review || locked || pending || expired || old) return
    void send('Yes', 'approve')
  }
  function decline() {
    if (review) void send('No', 'decline')
  }
  const preview = () => mutate({ tool: 'preview_order', expected_revision: cart.revision })
  const rows = Object.entries(cart.constraints).filter(([k, v]) => {
    if (v == null || k === 'inclusive' || k === 'profile_diet') return false
    if (k === 'max_total' && v === profile?.budget && cart.constraints.inclusive !== false)
      return false
    if (Array.isArray(v)) return v.some((a) => !profile?.allergens.includes(a))
    return true
  })
  return (
    <BentoGridItem className="bag">
      <div className="row">
        <h2>
          <ShoppingBag />
          Your cart
        </h2>
        {profile && (
          <Button
            className="icon"
            aria-label="Refresh cart"
            disabled={pending}
            onClick={() => reload().catch((e) => notify(errorText(e)))}
          >
            <RefreshCw />
          </Button>
        )}
      </div>
      {profile && (
        <small>Usual budget · {profile.budget != null ? money(profile.budget) : 'No limit'}</small>
      )}
      {!!rows.length && (
        <details>
          <summary>Meal limits{cart.budget != null ? ' · ' + money(cart.budget) : ''}</summary>
          {rows.map(([k, v]) => (
            <small key={k}>
              {k === 'max_total'
                ? (cart.constraints.inclusive ? 'Up to ' : 'Under ') + money(Number(v))
                : status(k) + ' · ' + String(v)}
            </small>
          ))}
        </details>
      )}
      {old && (
        <div className="problem" role="alert">
          <strong>Cart changed elsewhere</strong>
          <small>Previous · {recap(old)}</small>
          <small>Current · {recap(cart)}</small>
        </div>
      )}
      {!cart.lines.length && (
        <div className="empty">
          <ShoppingBag />
          <h3>Your bag is empty</h3>
          <p>Ask Genie for a suggestion or add a dish from a menu.</p>
          <Button
            className="outline"
            onClick={() => {
              open('')
              document.querySelector('.gallery')?.scrollIntoView()
            }}
          >
            Explore restaurants
          </Button>
        </div>
      )}
      {cart.lines.length > 0 && <h3>{cart.lines[0].restaurant_name}</h3>}
      {cart.lines.map((l) => (
        <div className="line" key={l.dish_id}>
          <img alt="" src={pic(l.name)} />
          <div>
            <strong>{l.name}</strong>
            <small>
              {l.dish_id} · {money(l.price)} each · Spice {l.spice_level}/5
            </small>
            <small>
              {l.allergens?.length ? 'Contains ' + l.allergens.join(', ') : 'No allergens listed'}
            </small>
            <div className="row">
              <div className="stepper">
                <Button
                  aria-label={'Reduce ' + l.dish_id}
                  disabled={pending}
                  onClick={() =>
                    mutate({
                      operation: l.quantity === 1 ? 'remove' : 'set',
                      dish_id: l.dish_id,
                      ...(l.quantity > 1 ? { quantity: l.quantity - 1 } : {}),
                    })
                  }
                >
                  {l.quantity > 1 ? <Minus /> : <Trash2 />}
                </Button>
                {l.quantity}
                <Button
                  aria-label={'Increase ' + l.dish_id}
                  disabled={pending || l.quantity >= 100}
                  onClick={() =>
                    mutate({ operation: 'set', dish_id: l.dish_id, quantity: l.quantity + 1 })
                  }
                >
                  <Plus />
                </Button>
              </div>
              <strong>{money(l.subtotal)}</strong>
            </div>
          </div>
        </div>
      ))}
      {!!cart.warnings.length && <p className="problem">{cart.warnings.join(' · ')}</p>}
      {profile && cart.lines.length > 0 && (
        <>
          {!decision && (
            <Button
              className="outline block"
              disabled={pending || !!cart.warnings.length}
              onClick={() => open('group')}
            >
              <Users size={17} /> Group order
            </Button>
          )}
          <div className="compact">
            <MapPin />
            {review?.address || profile.address || 'Select delivery point'}
          </div>
          {cart.eta_minutes && (
            <div className="compact">
              <Clock /> Approx. {cart.eta_minutes} min
            </div>
          )}
        </>
      )}
      <div className="checkoutActions">
        {cart.lines.length > 0 && (
          <div className="row bill">
            <strong>Total</strong>
            <strong>{money(cart.total)}</strong>
          </div>
        )}
        <small>Simulated order · no payment</small>
        {proposal && !expired && (
          <div className="proposal">
            <h3 tabIndex={-1} ref={heading}>
              {proposal.amount != null ? 'Change this meal’s limit?' : 'Switch restaurants?'}
            </h3>
            {proposal.amount != null ? (
              <>
                <p>
                  The proposed meal is {money(proposal.amount)}. Your cart stays at{' '}
                  {money(cart.total)}. Approve the new limit, then retry your edit.
                </p>
                <Button
                  className="primary block"
                  disabled={pending || locked}
                  onClick={() =>
                    mutate({
                      operation: 'approve_budget',
                      amount: proposal.amount,
                      decision_id: proposal.decision_id,
                    })
                  }
                >
                  Allow {money(proposal.amount)} for this meal
                </Button>
              </>
            ) : (
              <>
                <p>
                  Replace the entire cart above with{' '}
                  {proposal.lines
                    ?.map(
                      (l) =>
                        l.quantity +
                        ' × ' +
                        (selected.dish?.id === l.dish_id
                          ? selected.dish.name +
                            ' · ' +
                            selected.dish.restaurant_name +
                            ' · ' +
                            money(l.quantity * selected.dish.price) +
                            ' · '
                          : '') +
                        l.dish_id,
                    )
                    .join(', ')}
                  ? Your meal limits will stay.
                </p>
                <Button
                  className="primary block"
                  disabled={pending || locked}
                  onClick={() =>
                    mutate({
                      operation: 'replace_restaurant',
                      lines: proposal.lines,
                      decision_id: proposal.decision_id,
                    })
                  }
                >
                  Replace all items
                </Button>
              </>
            )}
            <Button
              className="link"
              onClick={() => {
                open('')
                type('Find a cheaper option')
                document.querySelector('textarea')?.focus()
              }}
            >
              Find a cheaper option
            </Button>
          </div>
        )}
        {review && !expired && !old ? (
          <div key={review.decision_id} className="decision">
            <h3 ref={heading} tabIndex={-1}>
              {second ? 'No order placed yet · final confirmation' : 'Review your order'}
            </h3>
            <p>
              {second && 'Confirm the amount a second time. '}Review expires in{' '}
              {Math.max(1, Math.ceil(review.expires_at - time / 1000))} seconds.
            </p>
            <Button
              className="primary block"
              status={busy ? 'loading' : 'idle'}
              disabled={pending || locked}
              onKeyDown={(e) => {
                if (e.repeat) e.preventDefault()
              }}
              onClick={approve}
            >
              {cart.total > 2000 && !second
                ? 'Review high-value order'
                : 'Place order · ' + money(cart.total)}
            </Button>
            <Button className="link" disabled={pending} onClick={decline}>
              Decline
            </Button>
          </div>
        ) : (
          cart.lines.length > 0 && (
            <>
              {expired && <p>This review expired. Request a fresh total.</p>}
              <Button
                className="primary block"
                disabled={pending || !!cart.warnings.length}
                status={busy ? 'loading' : 'idle'}
                onClick={preview}
              >
                {proposal && !expired
                  ? 'Keep current items & review'
                  : old
                    ? 'Review updated cart'
                    : 'Review order'}
              </Button>
            </>
          )
        )}
      </div>
      {profile && (cart.lines.length > 0 || !!rows.length || !!proposal) && (
        <Button
          className="link"
          disabled={pending}
          onClick={() => {
            if (
              confirm(
                'Clear ' +
                  (cart.lines.length ? recap(cart) : 'this cart') +
                  ' and all temporary limits? Your profile will stay.',
              )
            )
              void mutate({ operation: 'start_new_order' })
          }}
        >
          Start new order
        </Button>
      )}
    </BentoGridItem>
  )
}

export function Receipt({ order: o, full = false }: { order: Order; full?: boolean }) {
  const { mutate, open, busy } = useApp()
  return (
    <section className="panel receipt">
      <div className="row">
        <h3>
          <Truck />
          {status(o.status)}
        </h3>
        <strong>{money(o.total)}</strong>
      </div>
      <small>
        {o.order_id} · {when(o.created_at)}
      </small>
      {!!o.remaining_minutes && <p>Approx. {o.remaining_minutes} min remaining</p>}
      {full ? (
        <>
          <p>{o.address}</p>
          {o.lines.map((l) => (
            <small key={l.dish_id}>
              {l.quantity} × {l.name} · {l.dish_id} · {l.restaurant_name} · {money(l.subtotal)}
            </small>
          ))}
          <ol className="timeline">
            {o.timeline.map((t) => (
              <li key={t.status}>
                <CircleCheck />
                {status(t.status)}
                <small>{when(t.at)}</small>
              </li>
            ))}
          </ol>
          {o.can_cancel && (
            <Button
              className="outline danger"
              disabled={busy}
              onClick={() => {
                if (confirm('Cancel simulated order ' + o.order_id + ' for ' + money(o.total) + '?'))
                  void mutate({ tool: 'cancel_order', order_id: o.order_id })
              }}
            >
              Cancel order
            </Button>
          )}
        </>
      ) : (
        <Button className="link" onClick={() => open('orders')}>
          View receipt
        </Button>
      )}
    </section>
  )
}
export function HistoryView() {
  const { order } = useApp()
  const [list, set] = useState<Order[]>(),
    [error, fail] = useState(''),
    [updated, stamp] = useState(0)
  async function fetchOrders() {
    try {
      const r = await api<{ orders: Order[] }>('/orders')
      set(r.orders)
      stamp(Date.now())
      fail('')
    } catch (e) {
      fail(errorText(e))
    }
  }
  useEffect(() => {
    void fetchOrders()
  }, [order?.order_id, order?.status])
  return (
    <>
      <div className="row">
        <small>{updated ? 'Updated ' + when(updated / 1000) : 'Simulated orders'}</small>
        <Button className="link" onClick={fetchOrders}>
          <RefreshCw /> Refresh
        </Button>
      </div>
      {error && (
        <p className="problem" role="alert">
          {error}
        </p>
      )}
      {!list && !error ? (
        'Loading orders…'
      ) : !list?.length && !error ? (
        <p>No orders yet. Review your first meal in the cart.</p>
      ) : (
        list?.map((o) => (
          <Receipt key={o.order_id} order={o.order_id === order?.order_id ? order : o} full />
        ))
      )}
    </>
  )
}
