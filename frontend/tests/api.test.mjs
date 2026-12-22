import './menu.test.mjs'
import './meal.test.mjs'
import './voice.test.mjs'
import test from 'node:test'
import assert from 'node:assert/strict'
import { events, api, session, Failure, money, pic } from '../src/lib/api.ts'

test('reads UTF-8 and JSON across any split, including the last unterminated event', async () => {
  const expected = [{ type: 'TextDelta', text: '₹272' }, { type: 'Done' }]
  const utf = new TextEncoder().encode(expected.map((e) => JSON.stringify(e)).join('\n'))
  const stream = new ReadableStream({
    start(controller) {
      for (const byte of utf) controller.enqueue(Uint8Array.of(byte))
      controller.close()
    },
  })
  global.fetch = async () => new Response(stream)
  assert.deepEqual(await Array.fromAsync(events({ text: 'dosa' })), expected)
})

test('a partial event never becomes an assistant result', async () => {
  global.fetch = async () => new Response('{"type":"ToolStarted","name":"place_ord')
  await assert.rejects(Array.fromAsync(events({ text: 'menu' })), SyntaxError)
})

test('session CSRF stays on first-party writes, logout clears it', async () => {
  let headers = []
  global.fetch = async (path, options) => {
    assert.match(path, /^\/api\//)
    assert.equal(options.credentials, 'same-origin')
    headers.push(options.headers['X-CSRF-Token'])
    return Response.json({ ok: true })
  }
  session({ csrf: 'test-placeholder' })
  await api('/cart')
  await api('/auth/logout', 'POST', {})
  session(null)
  await api('/auth/register', 'POST', {})
  assert.deepEqual(headers, [undefined, 'test-placeholder', undefined])
})

test('provider failures leave the user signed in', async () => {
  session({ csrf: 'test-placeholder' })
  global.fetch = async () =>
    Response.json({ code: 'PROVIDER_AUTH', message: 'Check connection' }, { status: 401 })
  await assert.rejects(
    api('/me/ai/connections/openai/test', 'POST', {}),
    (e) => e instanceof Failure && e.code === 'PROVIDER_AUTH',
  )
  session(null)
})

test('meal and image presentation are local and deterministic', () => {
  assert.equal(money(2001), '₹2,001')
  assert.equal(pic('Mysore Masala Dosa (Regular)'), '/food/dosa.webp')
  assert.match(pic('https://example.com'), /^\/food\//)
})
