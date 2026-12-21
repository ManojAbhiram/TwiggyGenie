import type { Dish } from './api'

type Group = { key: string; options: Dish[] }

// Preserve catalogue IDs for checkout. Two IDs can describe the same choice.
function signature(d: Dish) {
  return JSON.stringify([
    d.price,
    d.spice_level,
    d.prep_minutes,
    d.eta_minutes,
    d.rating,
    d.veg_type,
    d.jain_friendly,
    [...new Set(d.allergens)].sort(),
    d.available,
    d.reason ?? null,
  ])
}

const clean = (text: string) => text.trim().toLowerCase().replace(/\s+/g, ' ')

export function menuGroups(dishes: Dish[], query = ''): Group[] {
  const term = clean(query)
  const exact = term && dishes.find((d) => clean(d.id) === term)
  // Lookup by exact ID can retrieve an alias hidden in normal browsing.
  const groups = new Map<string, Map<string, Dish>>()
  for (const dish of exact ? [exact] : dishes) {
    const key = JSON.stringify([dish.restaurant_id, clean(dish.name)])
    const choices = groups.get(key) ?? new Map<string, Dish>()
    const value = signature(dish)
    if (!choices.has(value)) choices.set(value, dish)
    groups.set(key, choices)
  }

  const result: Group[] = []
  for (const [key, choices] of groups) {
    const options = [...choices.values()].filter(
      (d) => clean(d.name).includes(term) || clean(d.id).includes(term),
    )
    if (options.length) result.push({ key, options })
  }
  return result
}

export function selectedOption(options: Dish[], selected?: string) {
  return options.find((d) => d.id === selected) ?? options.find((d) => d.available) ?? options[0]
}
