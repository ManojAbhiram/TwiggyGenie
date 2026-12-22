export type Point = { city: string; lat: number; lng: number }
export type Session = { id: string; remaining_ms: number }
export type Profile = Point & {
  session: Session
  email_verified: boolean
  google_linked: boolean
  has_password: boolean
  order_emails: boolean
  email: string
  id: string
  address: string
  diet: string
  budget: number | null
  allergens: string[]
  csrf: string
  conversation_id: string
}
export type Dish = {
  constraints?: Params
  quantity?: number
  id: string
  name: string
  restaurant_id: string
  restaurant_name: string
  price: number
  eta_minutes: number
  allergens: string[]
  veg_type: string
  jain_friendly: boolean
  spice_level: number
  rating: number
  available: boolean
  reason?: string
  prep_minutes: number
}
export type Place = {
  id: string
  name: string
  rating: number
  cuisine: string
  is_open: boolean
  open_hours: string
  dishes: Dish[]
}
export type Results = { restaurants: Place[]; total: number; has_more: boolean }
export type Line = Dish & { dish_id: string; quantity: number; subtotal: number }
type Preview = {
  revision: number
  confirmation_id: string
  decision_id: string
  action_id: string
  challenge_id?: string
  status: string
  expires_at: number
  address: string
}
type Proposal = {
  operation: 'approve_budget' | 'replace_restaurant'
  decision_id: string
  expires_at: number
  revision: number
  amount?: number
  lines?: { dish_id: string; quantity: number }[]
}
export type Cart = {
  revision: number
  total: number
  eta_minutes: number
  lines: Line[]
  preview?: Preview | null
  proposal?: Proposal | null
  budget?: number | null
  address?: string
  constraints: {
    profile_diet?: string
    diet?: string
    max_total?: number | null
    inclusive?: boolean
    min_spice?: number
    max_spice?: number
    max_eta?: number
    exclude_allergens?: string[]
    unverified_exclusion?: boolean
    incompatible_diets?: string[]
  }
  warnings: string[]
}
export type Order = {
  order_id: string
  total: number
  lines: Line[]
  address: string
  eta_minutes: number
  remaining_minutes: number
  can_cancel: boolean
  timeline: { status: string; at: number }[]
  created_at: number
  status: string
}
export type Message = { role: string; content: string; tools?: string[]; dishes?: Dish[] }
export type AI = {
  revision: number
  mode: 'hosted' | 'personal'
  provider: string
  model: string
  style: string
  language: string
  hosted: { provider: string; model: string }
  providers: { id: string; name: string; models: string[]; enabled: boolean; reason?: string }[]
  connections: {
    id: string
    provider: string
    suffix: string
    status: string
    verified_model?: string
    active_suffix?: string
    last_test?: number
  }[]
  usage: { provider: string; model: string; calls: number; tokens: number; operation: string }[]
  conversation_id?: string
}
export type StreamEvent = {
  type: string
  cart?: Cart
  text?: string
  name?: string
  code?: string
  message?: string
  summary?: string
  dishes?: Dish[]
  constraints?: Params
  quantity?: number
  order?: Order
  provider?: string
  model?: string
}
export type Params = Record<string, unknown>
export class Failure extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly status = 0,
  ) {
    super(message)
  }
}
let token = ''
let sessionId = ''
export function session(p: Profile | null) {
  token = p?.csrf || ''
  sessionId = p?.session?.id || ''
}
export async function http(path: string, method = 'GET', params?: Params) {
  const sent = token
  const response = await fetch('/api' + path, {
    method,
    credentials: 'same-origin',
    signal: AbortSignal.timeout(44000),
    headers: {
      ...(params ? { 'Content-Type': 'application/json' } : {}),
      ...(sessionId ? { 'X-Session-ID': sessionId } : {}),
      ...(token && method !== 'GET' ? { 'X-CSRF-Token': token } : {}),
    },
    body: params ? JSON.stringify(params) : undefined,
  })
  if (!response.ok) {
    const e = await response.json().catch(() => ({}))
    if (response.status === 401 && e.code === 'UNAUTHORIZED' && sent && sent === token)
      window.dispatchEvent(new Event('expired'))
    throw new Failure(
      e.message ||
        e.detail?.message ||
        (typeof e.detail === 'string' ? e.detail : 'Please check your details and try again.'),
      e.code || 'ERROR',
      response.status,
    )
  }
  return response
}
export async function api<T = unknown>(path: string, method = 'GET', params?: Params): Promise<T> {
  const r = await http(path, method, params)
  return r.status === 204 ? (undefined as T) : await r.json()
}
export async function* events(params: Params) {
  const response = await http('/chat', 'POST', params)
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let rest = ''
  try {
    while (true) {
      const { value, done } = await reader.read()
      const lines = (rest + (value || '') + (done ? '\n' : '')).split('\n')
      rest = lines.pop()!
      for (const line of lines) if (line.trim()) yield JSON.parse(line) as StreamEvent
      if (done) break
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}
export const errorText = (e: unknown) =>
  e instanceof Failure ? e.message : 'Connection interrupted. Check your network and refresh.'
export const money = (v: number) => '₹' + v.toLocaleString('en-IN')
export const when = (t: number | string) =>
  new Date(typeof t === 'number' ? 1000 * t : t).toLocaleString('en-IN', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
export const dietNames: Record<string, string> = {
  nonveg: 'All diets',
  veg: 'Vegetarian',
  jain: 'Jain',
  eggetarian: 'Eggetarian',
}
export const pic = (name: string) => {
  const foods: Record<string, string> = {
    dosa: 'dosa|south indian|idli|vada$|upma',
    noodles: 'chinese|noodle|manchurian|kung pao',
    dessert: 'dessert|jamun|custard|chikki|brownie|rasmalai',
    paneer: 'chilli paneer|paneer butter|kadai paneer',
    paratha: 'paratha|bhature',
    egg: 'fried rice|jeera rice|lemon rice',
    biryani: 'biryani',
    chicken: 'chicken',
    salad: 'salad|healthy|sprout|khichdi',
    chaat: 'puri|chaat|street food|pav|dabeli|bhaji',
    thali: 'thali|north indian',
  }
  return (
    '/food/' +
    (Object.entries(foods).find(([, pattern]) => new RegExp(pattern, 'i').test(name))?.[0] ||
      'curry') +
    '.webp'
  )
}
