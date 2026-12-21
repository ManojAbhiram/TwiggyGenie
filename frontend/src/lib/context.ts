import { createContext, useContext } from 'react'
import type { AI, Cart, Dish, Message, Order, Params, Point, Profile } from './api'
export type Panel =
  | ''
  | 'login'
  | 'account'
  | 'ai'
  | 'orders'
  | 'cart'
  | 'location'
  | 'dish'
  | 'menu'
  | 'nav'
  | 'tokens'
  | 'filter'
  | 'group'
export type Selection = { dish?: Dish; menu?: string; term?: string }
type Workspace = {
  cities: Point[]
  profile: Profile | null
  city: string
  changeCity: (city: string) => void
  cart: Cart
  old?: Cart
  account: (p: Profile | null) => void
  ai?: AI
  settings: (a: AI) => void
  order?: Order
  receipt: (o: Order) => void
  reload: () => Promise<void>
  busy: boolean
  interrupted: string
  recover: () => void
  notice: string
  notify: (s: string) => void
  panel: Panel
  open: (panel: Panel, selection?: Selection) => void
  selected: Selection
  mutate: (params: Params) => Promise<void>
  add: (d: Dish) => void
  sending: boolean
  progress: string
  messages: Message[]
  draft: string
  type: (s: string) => void
  send: (text: string, action?: 'approve' | 'decline') => Promise<void>
  reset: () => void
}
export const AppContext = createContext<Workspace>(null!)
export const useApp = () => useContext(AppContext)
