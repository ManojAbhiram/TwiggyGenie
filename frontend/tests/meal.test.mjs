import test from 'node:test'
import assert from 'node:assert/strict'
import {
  activeDecision,
  approvalReply,
  cartBlocked,
  mealDetails,
  matchingReview,
  excludedIngredients,
} from '../src/lib/meal.ts'

test('mixed replies are processed as requests, including new exclusions', () => {
  for (const message of ['YES please!', 'haan ji, order place kar do', 'place my order', 'go ahead.'])
    assert.ok(approvalReply(message))
  for (const message of [
    'Yes, but I am allergic to gluten',
    'place my order without dairy',
    'no',
    'haan but make it two',
  ])
    assert.equal(approvalReply(message), false)
})

test('incompatible limits require a restart even without items', () => {
  for (const constraints of [
    { incompatible_diets: ['veg', 'nonveg'] },
    { min_spice: 4, max_spice: 2 },
  ]) {
    const empty = { lines: [], warnings: [], constraints }
    assert.ok(cartBlocked(empty))
    assert.ok(mealDetails(empty, null).temporary)
    assert.doesNotMatch(mealDetails(empty, null).summary, /4–2/)
  }
})

const profile = { diet: 'nonveg', allergens: ['tree_nut'], budget: 900 }
const cart = {
  lines: [{ dish_id: 'meal', allergens: ['tree_nut', 'gluten'], available: true }],
  revision: 8,
  total: 250,
  warnings: [],
  constraints: {},
  preview: {
    decision_id: 'approved',
    revision: 8,
    action_id: 'place',
    status: 'pending',
    expires_at: Date.now() / 1000 + 60,
  },
}

test('shows effective limits on an empty cart and distinguishes exclusive caps and zero spice', () => {
  const empty = { ...cart, lines: [], preview: null }
  assert.equal(mealDetails(empty, profile).summary, 'Up to ₹900 · No tree nut')
  assert.equal(mealDetails(empty, profile).temporary, false)
  const constraints = {
    profile_diet: 'nonveg',
    diet: 'veg',
    max_total: 300,
    inclusive: false,
    max_eta: 25,
    max_spice: 0,
    exclude_allergens: ['gluten', 'tree_nut'],
  }
  const details = mealDetails({ ...empty, constraints }, profile)
  assert.equal(
    details.summary,
    'Under ₹300 · Vegetarian · Spice 0/5 · Within 25 min · No gluten, tree nut',
  )
  assert.ok(details.temporary)
  assert.equal(mealDetails({ ...empty, constraints: { max_total: 0 } }, profile).cap, 'Up to ₹0')
  assert.equal(
    mealDetails({ ...empty, constraints: { diet: 'nonveg' } }, profile).labels[0],
    'Non-vegetarian only',
  )
})

test('unverified limits keep a reset path and prevent checkout even without a warning string', () => {
  const changed = {
    ...cart,
    constraints: { unverified_exclusion: true, exclude_allergens: ['gluten'] },
  }
  assert.equal(excludedIngredients(changed.lines[0], changed), 'gluten')
  assert.ok(cartBlocked(changed))
  assert.ok(mealDetails({ ...changed, lines: [] }, profile).temporary)
  assert.equal(activeDecision(changed), undefined)
})

test('a second approval, changed cart or expired review cannot inherit consent', () => {
  assert.ok(matchingReview(cart, structuredClone(cart)))
  for (const change of [
    { lines: [] },
    { warnings: ['Blocked'] },
    { revision: 9 },
    { total: 275 },
    { preview: null },
    ...[
      { decision_id: 'new' },
      { status: 'awaiting_second_approval' },
      { expires_at: 0 },
      { action_id: 'changed' },
    ].map((fields) => ({ preview: { ...cart.preview, ...fields } })),
  ])
    assert.equal(matchingReview(cart, { ...cart, ...change }), false)
})
