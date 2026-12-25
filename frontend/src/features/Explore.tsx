import { useEffect, useId, useRef, useState } from 'react'
import { menuGroups, selectedOption } from '../lib/menu'
import Feast from './Feast'
import { ChatOrder, useVoice } from './Voice'
import { draftLimit } from '../lib/voice'
import { cartBlocked, excludedIngredients, listNames, mealBlocked, mealDetails } from '../lib/meal'
import {
  ArrowUp,
  TriangleAlert,
  ChevronDown,
  Clock,
  Flame,
  Plus,
  Search,
  SlidersHorizontal,
  Sparkles,
  Star,
  X,
  RotateCcw,
  ArrowUpRight,
  LoaderCircle,
  Utensils,
  BadgeIndianRupee,
} from 'lucide-react'
import { StatefulButton as Button, Field, Input } from '../components/ui/controls'
import { BackgroundGradient, HeroHighlight, Highlight } from '../components/ui/layout'
import {
  api,
  errorText,
  money,
  pic,
  dietNames,
  type Dish,
  type Place,
  type Results,
} from '../lib/api'
import { useApp } from '../lib/context'

const hints = [
  { label: 'Spicy & veg', text: 'Find spicy vegetarian dishes', icon: <Flame /> },
  { label: 'Under ₹300', text: 'Show me lunch under ₹300', icon: <BadgeIndianRupee /> },
  { label: 'Quick bites', text: 'Find me a snack within 25 minutes', icon: <Clock /> },
]
export function Assistant() {
  const {
    messages,
    send,
    sending,
    busy,
    profile,
    ai,
    open,
    draft,
    type,
    reset,
    cart,
    interrupted,
    progress,
  } = useApp()
  const input = useRef<HTMLTextAreaElement>(null),
    scroll = useRef<HTMLDivElement>(null)
  const active = messages.length > 0
  const voice = useVoice(input)
  useEffect(() => {
    const el = scroll.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages])
  const [short, setShort] = useState(innerWidth < 780)
  useEffect(() => {
    const resize = () => setShort(innerWidth < 780)
    window.addEventListener('resize', resize)
    return () => window.removeEventListener('resize', resize)
  }, [])
  useEffect(() => {
    if (!input.current) return
    input.current.style.height = 'auto'
    if (draft) input.current.style.height = input.current.scrollHeight + 'px'
  }, [draft, active])
  const composer = (
    <>
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault()
          if (!voice.listening) void send(draft)
        }}
      >
        <Sparkles className="magic" />
        <textarea
          ref={input}
          aria-label="Message Genie"
          rows={1}
          maxLength={draftLimit}
          readOnly={voice.listening}
          placeholder={short ? 'Dosa under ₹300' : 'Try “Spicy veg meal under ₹300”'}
          value={draft}
          onChange={(e) => {
            type(e.target.value)
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              if (!e.repeat && !voice.listening) void send(draft)
            }
          }}
        />
        {voice.button}
        <Button
          type="submit"
          className="primary submit"
          disabled={busy || !!interrupted || voice.listening}
          aria-label="Ask Genie"
          onClick={() => {
            if (!draft.trim()) input.current?.focus()
          }}
        >
          {sending ? <LoaderCircle className="spin" /> : <ArrowUp />}
        </Button>
      </form>
      {voice.controls}
    </>
  )
  const { summary, unverified } = mealDetails(cart, profile)
  const blocked = cartBlocked(cart)
  const warning = profile && blocked && (
    <Button className="resolve-cart" onClick={() => open('cart')}>
      <TriangleAlert aria-hidden="true" />
      <span>{unverified ? 'Can’t verify an exclusion' : 'Checkout paused'} · Review cart</span>
      <ArrowUpRight aria-hidden="true" />
    </Button>
  )
  const meta = profile && (
    <div className="meta">
      {summary ? (
        <Button
          className="meal-summary"
          title="Review meal limits in your cart"
          onClick={() => open('cart')}
        >
          <span>{summary}</span>
          <ChevronDown aria-hidden="true" />
        </Button>
      ) : (
        <span>{dietNames[profile.diet]}</span>
      )}
      <Button onClick={() => open('ai')}>
        {ai?.mode === 'personal'
          ? ai.provider
          : ai?.hosted.provider === 'groq'
            ? 'Groq (included)'
            : 'Included'}{' '}
        · {ai?.model || 'Genie'} <ChevronDown />
      </Button>
    </div>
  )
  if (!active)
    return (
      <>
        <HeroHighlight>
          <div className="hero-photo" aria-hidden="true">
            <Feast />
          </div>
          <div className="intro">
            <div className="eyebrow">
              <Sparkles /> Ask Genie
              <span /> <small>Simulated order · no payment</small>
            </div>
            <h1>
              What are you <Highlight>craving?</Highlight>
            </h1>
            {composer}
            <div className="hints">
              {hints.map((h) => (
                <Button
                  key={h.label}
                  disabled={voice.listening}
                  onClick={() => {
                    type(h.text)
                    input.current?.focus()
                  }}
                >
                  {h.icon}
                  {h.label}
                </Button>
              ))}
            </div>
          </div>
        </HeroHighlight>
        {meta}
        {warning}
        <ChatOrder />
      </>
    )
  return (
    <section className="conversation panel">
      <div className="row">
        <h2>
          <Sparkles /> Genie
        </h2>
        <Button className="link" onClick={reset} disabled={busy}>
          <RotateCcw /> New chat
        </Button>
      </div>
      {meta}
      <div className="history" ref={scroll} aria-label="Conversation history">
        {messages.map((m, i) => (
          <div key={i} className={m.role === 'user' ? 'prompt' : 'reply'}>
            {m.content}
            {!!m.tools?.length && (
              <details>
                <summary>Tool activity · {m.tools.length}</summary>
                {m.tools.map((t, j) => (
                  <div key={j}>{t}</div>
                ))}
              </details>
            )}
            {m.dishes?.slice(0, 5).map((d) => (
              <DishRow key={d.id} dish={d} />
            ))}
          </div>
        ))}
        {sending && (
          <small>
            <LoaderCircle className="spin" /> {progress || 'Genie is working…'}
          </small>
        )}
        <span className="sr" role="status">
          {!sending ? messages.at(-1)?.content : ''}
        </span>
      </div>
      <ChatOrder />
      {warning}
      {!blocked && cart.preview && (
        <Button className="link" onClick={() => open('cart')}>
          Review {money(cart.total)} in your cart <ArrowUpRight />
        </Button>
      )}
      {!blocked && cart.proposal && (
        <Button className="link" onClick={() => open('cart')}>
          Review your requested change <ArrowUpRight />
        </Button>
      )}
      {composer}
    </section>
  )
}

const cuisines = [
  'South Indian',
  'North Indian',
  'Chinese',
  'Street Food',
  'Desserts',
  'Biryani',
  'Healthy',
  'Seafood',
]
const initial = { diet: '', max_price: '', max_eta: '', min_rating: '', min_spice: '' }
export function Gallery() {
  const { city, profile, cart, open } = useApp()
  const [search, query] = useState(''),
    [cuisine, pick] = useState(''),
    [filters, configure] = useState(initial)
  const [result, set] = useState<Results>(),
    [loading, load] = useState(true),
    [error, fail] = useState(''),
    [page, next] = useState(8),
    [key, retry] = useState(0)
  const [show, toggle] = useState(false),
    [sort, sortBy] = useState('')
  const count = Object.values(filters).filter(Boolean).length
  useEffect(() => {
    let current = true
    const timer = setTimeout(
      async () => {
        load(true)
        fail('')
        next(8)
        const p = new URLSearchParams({ city, limit: '20', dish_limit: '25' })
        for (const [k, v] of Object.entries({ ...filters, cuisine, query: search.trim() }))
          if (v) p.set(k, v)
        try {
          const data = await api<Results>('/restaurants?' + p)
          if (current) set(data)
        } catch (e) {
          if (current) fail(errorText(e))
        } finally {
          if (current) load(false)
        }
      },
      search ? 220 : 0,
    )
    return () => {
      current = false
      clearTimeout(timer)
    }
  }, [city, profile, search, cuisine, filters, key, cart.revision])
  const restaurants = [...(result?.restaurants || [])]
  const eta = (r: Place) => Math.min(...r.dishes.map((d) => d.eta_minutes))
  const price = (r: Place) => Math.min(...r.dishes.map((d) => d.price))
  if (sort)
    restaurants.sort((a, b) =>
      sort === 'fast'
        ? eta(a) - eta(b)
        : sort === 'rating'
          ? b.rating - a.rating
          : price(a) - price(b),
    )
  function clear() {
    configure(initial)
    query('')
    pick('')
    sortBy('')
  }
  // Rotate representative covers as multiple places serve the same cuisine.
  const sets: Record<string, string[]> = {
    'North Indian': ['paneer', 'paratha', 'chicken', 'curry', 'thali'],
    'South Indian': ['dosa', 'thali', 'chicken', 'curry'],
    Chinese: ['noodles', 'egg', 'paneer', 'chicken'],
    'Street Food': ['chaat', 'streetfood', 'paratha', 'salad'],
    Biryani: ['biryani', 'egg', 'chicken'],
    Desserts: ['dessert', 'coffee'],
    Seafood: ['curry', 'thali'],
    Healthy: ['salad', 'paneer'],
  }
  const counts: Record<string, number> = {}
  const choices = [...new Set([...cuisines, ...restaurants.map((r) => r.cuisine)])]
  return (
    <section className="gallery" aria-label="Explore restaurants">
      <div className="row toolbar2">
        <h2>Restaurants near you</h2>
        <div className="tools">
          <div className="search">
            <Search />
            <input
              maxLength={150}
              aria-label="Search dishes or restaurants"
              placeholder="Dish or restaurant"
              value={search}
              onChange={(e) => query(e.target.value)}
            />
            {search && (
              <Button className="icon" aria-label="Clear search" onClick={() => query('')}>
                <X />
              </Button>
            )}
          </div>
          <Button
            className="outline"
            aria-expanded={show}
            aria-pressed={!!count || !!sort}
            onClick={() => toggle(!show)}
          >
            <SlidersHorizontal /> Filters {count || ''}
          </Button>
        </div>
      </div>
      {show && (
        <div className="filters panel">
          <Field label="Sort by">
            <select value={sort} onChange={(e) => sortBy(e.target.value)}>
              <option value="">Recommended</option>
              <option value="rating">Top rated</option>
              <option value="fast">Fast delivery</option>
              <option value="low">Lowest price</option>
            </select>
          </Field>
          <Field label="Diet">
            <select
              value={filters.diet}
              onChange={(e) => configure({ ...filters, diet: e.target.value })}
            >
              <option value="">My usual diet</option>
              <option value="veg">Vegetarian</option>
              <option value="jain">Jain</option>
              <option value="egg">Egg</option>
              <option value="nonveg">Non-veg</option>
            </select>
          </Field>
          {(['max_price', 'max_eta', 'min_rating', 'min_spice'] as const).map((k, i) => (
            <Input
              key={k}
              label={['Max ₹', 'Max minutes', 'Min rating', 'Min spice'][i]}
              type="number"
              min="0"
              max={i > 1 ? 5 : undefined}
              step={i === 2 ? 0.1 : 1}
              value={filters[k]}
              onChange={(e) => configure({ ...filters, [k]: e.target.value })}
            />
          ))}
          <Button className="link" onClick={clear}>
            Clear all
          </Button>
        </div>
      )}
      <div className="cuisines" role="group" aria-label="Cuisine">
        <Button aria-pressed={!cuisine} onClick={() => pick('')}>
          <Utensils />
          All
        </Button>
        {choices.map((name) => (
          <Button
            key={name}
            aria-pressed={name === cuisine}
            onClick={() => pick(name === cuisine ? '' : name)}
          >
            <img src={pic(name)} alt="" />
            {name}
          </Button>
        ))}
      </div>
      {error && (
        <div className="problem">
          {error} <Button onClick={() => retry(key + 1)}>Retry</Button>
        </div>
      )}
      <div className="restaurants" aria-busy={loading}>
        {loading && !result && [1, 2, 3, 4].map((i) => <div className="skeleton" key={i} />)}
        {restaurants.slice(0, page).map((r, i) => {
          const best = r.dishes[0]
          const pool = sets[r.cuisine]
          const pos = counts[r.cuisine] || 0
          counts[r.cuisine] = pos + 1
          const picture =
            search && best
              ? pic(best.name)
              : pool
                ? '/food/' + pool[pos % pool.length] + '.webp'
                : pic(r.cuisine)
          return (
            <BackgroundGradient key={r.id} className="restaurant">
              <Button
                className="place"
                onClick={() =>
                  open('menu', {
                    menu: r.id,
                    term:
                      r.name.toLowerCase().includes(search.trim().toLowerCase()) ||
                      r.cuisine.toLowerCase().includes(search.trim().toLowerCase()) ||
                      r.id.toLowerCase() === search.trim().toLowerCase()
                        ? ''
                        : search.trim(),
                  })
                }
              >
                <span className="photo">
                  <img loading={i < 4 ? 'eager' : 'lazy'} alt="" src={picture} />
                  <span className="time">
                    <Clock />
                    {r.is_open ? eta(r) + ' min' : 'Closed'}
                  </span>
                </span>
                <span className="locationInfo">
                  <span className="row">
                    <strong>{r.name}</strong>
                    <span className="stars">
                      <Star />
                      {r.rating.toFixed(1)}
                    </span>
                  </span>
                  <span className="row">
                    {r.cuisine} <span>From {money(price(r))}</span>
                  </span>
                  {search && best && (
                    <small>
                      {best.name} · {best.id}
                    </small>
                  )}
                </span>
              </Button>
            </BackgroundGradient>
          )
        })}
      </div>
      {!loading && !error && !restaurants.length && (
        <div className="empty">
          <h3>No matches in {city}</h3>
          <p>Try a different cuisine or price. Your profile restrictions always apply.</p>
          <Button className="outline" onClick={clear}>
            Clear filters
          </Button>
        </div>
      )}
      {page < restaurants.length && (
        <Button className="outline center" onClick={() => next(page + 8)}>
          More restaurants <ChevronDown />
        </Button>
      )}
      {result?.has_more && <p>Showing part of the catalogue. Narrow your search for more results.</p>}
    </section>
  )
}

function DishRow({
  dish,
  options = [dish],
  expanded = false,
}: {
  dish: Dish
  options?: Dish[]
  expanded?: boolean
}) {
  const { open, add, busy, cart, mutate } = useApp()
  const [chosen, choose] = useState<string>()
  const group = useId()
  const d = selectedOption(options, chosen)
  if (!d?.name) return null
  const multiple = options.length > 1
  const excluded = excludedIngredients(d, cart)
  const restricted = !!(excluded || mealBlocked(cart) || d.available === false)
  return (
    <div className="dish" role="group" aria-label={d.name}>
      <img alt="" loading="lazy" src={pic(d.name)} />
      <div>
        <Button className="dish-title" disabled={expanded} onClick={() => open('dish', { dish: d })}>
          <i className={d.veg_type} />
          {d.name}
        </Button>
        <small>
          {d.restaurant_name} · {!multiple && d.id + ' · '}
          {d.veg_type}
          {d.jain_friendly ? ' · Jain' : ''}
        </small>
        {multiple ? (
          <fieldset className="dish-options">
            <legend className="sr">Choose an option for {d.name}</legend>
            {options.map((option) => (
              <label key={option.id} className={option.id === d.id ? 'chosen' : ''}>
                <input
                  type="radio"
                  name={group}
                  value={option.id}
                  checked={option.id === d.id}
                  onChange={() => choose(option.id)}
                />
                <span>
                  <strong>{money(option.price)}</strong> · {option.id} ·{' '}
                  {option.eta_minutes == null ? 'ETA pending' : option.eta_minutes + ' min'}
                  <small>
                    Spice {option.spice_level}/5 · ★ {option.rating} · Prep {option.prep_minutes} min
                    {option.available === false ? ' · Unavailable' : ''}
                  </small>
                </span>
              </label>
            ))}
          </fieldset>
        ) : (
          <small>
            {money(d.price)} · {d.eta_minutes == null ? 'ETA pending' : d.eta_minutes + ' min'} ·
            Spice {d.spice_level}/5 · ★ {d.rating}
          </small>
        )}
        <small>
          {d.allergens?.length ? 'Contains ' + listNames(d.allergens) : 'No allergens listed'}
        </small>
        {expanded && <small>{d.prep_minutes} min preparation</small>}
        {restricted && (
          <small className="line-warning">
            {excluded
              ? 'Excluded · ' + excluded
              : cart.constraints.unverified_exclusion
                ? 'Check the exclusion in your cart'
                : d.reason?.replaceAll('_', ' ').toLowerCase() || 'Unavailable'}
          </small>
        )}
      </div>
      <div className="actions">
        <Button
          className="outline"
          aria-description={d.name + ' · ' + d.id + ' · ' + money(d.price)}
          disabled={busy || restricted}
          onClick={() => add(d)}
        >
          <Plus />
          Add{d.quantity && d.quantity > 1 ? ' × ' + d.quantity : ''}
        </Button>
        {expanded &&
          cart.lines
            .filter((l) => l.restaurant_id === d.restaurant_id && l.dish_id !== d.id)
            .map((l) => (
              <Button
                key={l.dish_id}
                className="link"
                onClick={() =>
                  mutate({
                    operation: 'swap',
                    dish_id: d.id,
                    previous_dish_id: l.dish_id,
                    quantity: l.quantity,
                  })
                }
                disabled={busy || restricted}
              >
                Replace {l.dish_id}
              </Button>
            ))}
      </div>
    </div>
  )
}
export function SelectionView() {
  const { selected, open, city } = useApp()
  const [menu, set] = useState<{ restaurant: Place; dishes: Dish[] }>(),
    [error, fail] = useState(''),
    [term, query] = useState(selected.term || ''),
    [retry, refresh] = useState(0)
  useEffect(() => {
    if (!selected.menu) return
    fail('')
    api<{ restaurant: Place; dishes: Dish[] }>(
      '/restaurants/' + selected.menu + '/menu?city=' + encodeURIComponent(city),
    )
      .then(set)
      .catch((e) => fail(errorText(e)))
  }, [selected, city, retry])
  if (selected.dish)
    return (
      <>
        <DishRow dish={selected.dish} expanded />
        <Button className="link" onClick={() => open('menu', { menu: selected.dish!.restaurant_id })}>
          See full menu
        </Button>
      </>
    )
  if (error)
    return (
      <p>
        {error}
        <Button onClick={() => refresh(retry + 1)}>Retry</Button>
      </p>
    )
  if (!menu) return <p>Loading menu…</p>
  const r = menu.restaurant
  const matches = menuGroups(menu.dishes, term)
  return (
    <>
      <h3>
        {r.name} · {r.cuisine}
      </h3>
      <p>
        {r.is_open ? 'Open' : 'Closed'} · {r.open_hours} · {r.id}
      </p>
      <small>Photos illustrate cuisine styles. Check the listed details for each dish.</small>
      <Input
        label="Search this menu"
        value={term}
        onChange={(e) => query(e.target.value)}
        placeholder="Dish name or ID"
      />
      {matches.map(({ key, options }) => (
        <DishRow dish={options[0]} key={key} options={options} />
      ))}
      {!matches.length && <p>No matching dishes.</p>}
    </>
  )
}
