import type { Cart, Dish, Profile } from './api'

const dietLabels: Record<string, string> = {
  eggetarian: 'Eggetarian',
  veg: 'Vegetarian',
  jain: 'Jain',
  nonveg: 'Non-vegetarian only',
  egg: 'Egg dishes only',
}

export function listNames(names: string[]) {
  return names.map((name) => name.replaceAll('_', ' ')).join(', ')
}

// The server returns the effective cap and the union of profile and meal
// exclusions. Use profile defaults only while waiting for the initial cart.
export function mealDetails(cart: Cart, profile: Profile | null) {
  const c = cart.constraints
  const usual = c.profile_diet ?? profile?.diet
  const diets = new Set<string>()
  if (usual && usual !== 'nonveg') diets.add(dietLabels[usual])
  if (c.diet) diets.add(dietLabels[c.diet])
  for (const diet of c.incompatible_diets ?? []) diets.add(dietLabels[diet])
  const excludes = c.exclude_allergens ?? profile?.allergens ?? []
  const limit = c.max_total === undefined ? profile?.budget : c.max_total
  const cap =
    limit == null
      ? ''
      : (c.inclusive === false ? 'Under ₹' : 'Up to ₹') + limit.toLocaleString('en-IN')
  const low = c.min_spice ?? 0,
    high = c.max_spice ?? 5
  const spice =
    low > high
      ? 'Conflicting spice limits'
      : low === 0 && high === 5
        ? ''
        : 'Spice ' + (low === high ? low : low + '–' + high) + '/5'
  const eta = c.max_eta != null ? 'Within ' + c.max_eta + ' min' : ''
  const labels = [...diets, spice, eta].filter(Boolean)
  const exclusions = excludes.length ? 'No ' + listNames(excludes) : ''
  const unverified = !!c.unverified_exclusion
  const temporary = !!(
    mealBlocked(cart) ||
    c.diet ||
    c.max_eta ||
    c.min_spice != null ||
    c.max_spice != null ||
    c.inclusive === false ||
    (limit ?? null) !== (profile?.budget ?? null) ||
    excludes.some((a) => !profile?.allergens.includes(a))
  )
  const summary = [cap, ...labels, exclusions, unverified && 'Unverified exclusion']
    .filter(Boolean)
    .join(' · ')
  return { labels, cap, exclusions, summary, temporary, unverified }
}

export function excludedIngredients(dish: Dish, cart: Cart) {
  return listNames(
    (dish.allergens ?? []).filter((a) => cart.constraints.exclude_allergens?.includes(a)),
  )
}

export function mealBlocked(cart: Cart) {
  const c = cart.constraints
  return !!(
    c.unverified_exclusion ||
    c.incompatible_diets?.length ||
    (c.min_spice ?? 0) > (c.max_spice ?? 5)
  )
}

export function cartBlocked(cart: Cart) {
  return !!(
    cart.warnings.length ||
    mealBlocked(cart) ||
    cart.lines.some((line) => line.available === false)
  )
}

// Never attach authority from a different revision or an expired review.
// A draft is associated with the decision visible when typing began.
export function activeDecision(cart: Cart, now = Date.now()) {
  const d = cart.preview ?? cart.proposal
  if (!d || d.revision !== cart.revision || d.expires_at * 1000 <= now) return
  if (cart.preview && (!cart.lines.length || cartBlocked(cart))) return
  if (mealBlocked(cart)) return
  return d.decision_id
}

// Only a standalone affirmative can be treated as a placement attempt.
// Mixed messages can contain a new restriction that still needs processing.
export function approvalReply(text: string) {
  const phrase = text
    .trim()
    .replace(/\s+/g, ' ')
    .replace(/^[ .,!?]+|[ .,!?]+$/g, '')
  return /^(?:yes(?: please| confirm)?|confirm(?:ed)?|ok|approve|place(?: it| the order| my order)?|go ahead|haan(?: ji)?(?:,? (?:order (?:place )?|confirm )(?:kar do|karo|kardo))?)$/i.test(
    phrase,
  )
}

export function matchingReview(cart: Cart, fresh: Cart) {
  return (
    !!fresh.preview &&
    !!cart.preview &&
    activeDecision(cart) === fresh.preview.decision_id &&
    activeDecision(fresh) === cart.preview.decision_id &&
    cart.revision === fresh.revision &&
    cart.total === fresh.total &&
    cart.preview.status === fresh.preview.status &&
    cart.preview.action_id === fresh.preview.action_id
  )
}
