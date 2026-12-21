import test from 'node:test'
import assert from 'node:assert/strict'
import { menuGroups, selectedOption } from '../src/lib/menu.ts'

const dish = (id, fields = {}) => ({
  id,
  name: 'Upma',
  restaurant_id: 'shop',
  price: 217,
  spice_level: 0,
  prep_minutes: 10,
  eta_minutes: 23,
  rating: 4,
  veg_type: 'veg',
  jain_friendly: false,
  allergens: ['soy', 'gluten'],
  available: true,
  ...fields,
})

test('groups only matching restaurant and full name, including explicit size labels', () => {
  const dishes = [
    dish('base'),
    dish('duplicate name', { name: '  UPMA ', price: 219 }),
    dish('other shop', { restaurant_id: 'another' }),
    ...['Regular', 'Large', 'Combo'].map((size) => dish(size, { name: 'Upma (' + size + ')' })),
  ]
  const groups = menuGroups(dishes)
  assert.deepEqual(
    groups.map((g) => g.options.length),
    [2, 1, 1, 1, 1],
  )
  assert.deepEqual(menuGroups(dishes, ' LarGe ')[0].options, [dishes[4]])
  assert.deepEqual(menuGroups([], ''), [])
  assert.deepEqual(menuGroups(dishes, 'missing'), [])
})

test('keeps every distinguishable choice and returns its exact original ID for checkout', () => {
  const changes = [
    { price: 202 },
    { spice_level: 3 },
    { prep_minutes: 16 },
    { eta_minutes: 26 },
    { rating: 4.1 },
    { allergens: ['soy'] },
    { veg_type: 'egg' },
    { jain_friendly: true },
    { available: false, reason: 'DIET_CONFLICT' },
  ]
  const data = [dish('first'), ...changes.map((fields, n) => dish(String(n), fields))]
  const [group] = menuGroups(data)
  assert.deepEqual(group.options, data)
  for (const option of data) assert.equal(selectedOption(group.options, option.id), option)
  assert.equal(selectedOption([data.at(-1), data[1]]), data[1])
  assert.equal(selectedOption([data.at(-1)]), data.at(-1))
})

test('aliases stay hidden for name and prefix queries, but exact ID searches find them', () => {
  const data = [dish('alias-A'), dish('alias-B', { allergens: ['gluten', 'soy'] })]
  const original = structuredClone(data)
  for (const query of ['', 'upma', 'alias-'])
    assert.deepEqual(menuGroups(data, query)[0].options, [data[0]])
  assert.deepEqual(menuGroups(data, ' Alias-b ')[0].options, [data[1]])
  assert.deepEqual(data, original)
})
