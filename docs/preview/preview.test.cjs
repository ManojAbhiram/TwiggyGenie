const fs = require('node:fs')
const path = require('node:path')
const { test } = require('node:test')
const { JSDOM, VirtualConsole } = require('jsdom')
const assert = require('node:assert/strict')
const html = fs.readFileSync(path.join(__dirname, '../agent-settings.html'), 'utf8')

function render(t, reduced = false) {
  let errors = [],
    network = []
  const log = new VirtualConsole()
  log.on('jsdomError', (e) => errors.push(String(e)))
  log.on('error', (e) => errors.push(String(e)))

  const page = new JSDOM(html, {
    url: 'https://example.test/preview',
    runScripts: 'dangerously',
    pretendToBeVisual: true,
    virtualConsole: log,
    beforeParse(win) {
      win.matchMedia = (query) => ({
        matches: reduced && query.includes('prefers-reduced-motion'),
        addListener() {},
        removeListener() {},
        addEventListener() {},
        removeEventListener() {},
      })
      win.ResizeObserver = class {
        observe() {}
        unobserve() {}
        disconnect() {}
      }
      win.HTMLDialogElement.prototype.showModal = function () {
        this.open = true
      }
      win.HTMLDialogElement.prototype.close = function () {
        this.open = false
      }
      win.fetch = (url) => {
        network.push(url)
        throw Error('network')
      }
      win.XMLHttpRequest = class {
        constructor() {
          network.push('xhr')
        }
      }
      win.WebSocket = class {
        constructor() {
          network.push('websocket')
        }
      }
    },
  })
  t.after(() => page.window.close())
  const { document: doc } = page.window
  const wait = (t = 24) => new Promise((r) => setTimeout(r, t))
  function find(label) {
    const btn = Array.from(doc.querySelectorAll('button')).find(
      (b) => b.textContent.trim() === label || b.getAttribute('aria-label') === label,
    )
    assert.ok(btn, 'Missing ' + label + ' ' + doc.body.innerText + ' ' + errors)
    return btn
  }
  async function click(label) {
    const btn = find(label)
    assert.ok(!btn.disabled, 'disabled: ' + label)
    btn.click()
    await wait()
  }
  async function select(label, value) {
    let s = doc.querySelector('select[aria-label="' + label + '"]')
    s.value = value
    s.dispatchEvent(new page.window.Event('change', { bubbles: true }))
    await wait()
  }
  function current() {
    return doc.querySelector('.active strong').textContent
  }
  return { page, doc, network, errors, wait, find, click, select, current }
}

test('Hosted and personal providers, test outcomes and preview isolation', async (t) => {
  const { page, doc, network, errors, wait, find, click, select, current } = render(t)
  await wait(80)
  assert.deepEqual(errors, [])
  assert.match(current(), /Included with Genie/)
  assert.ok(find('Apply settings').disabled)
  assert.ok(!doc.querySelector('input[type=password],form,script[src],link[rel=stylesheet],img[src]'))
  assert.match(doc.querySelector('meta[http-equiv]').content, /connect-src 'none'/)
  await click('Use dark theme')
  assert.ok(doc.querySelector('.night'))
  await click('Use light theme')
  assert.ok(!doc.querySelector('.night'))
  await click('Hinglish')
  await click('Detailed')
  assert.match(doc.querySelector('.answer').textContent, /favourite|12 minute/)
  assert.match(doc.querySelector('.question').textContent, /karun/)
  await click('Apply settings')
  for (const name of ['OpenAI', 'Google Gemini', 'Groq', 'Anthropic Claude', 'OpenRouter', 'DeepSeek']) {
    await click(name)
    assert.ok(find('Apply settings').disabled)
    await click('Use sample key')
    assert.ok(doc.querySelector('option[disabled]'))
    await select('Ordering model', 'Reasoning')
    await select('Fast model', 'Quick')
    assert.ok(find('Apply settings').disabled)
    await click('Test model')
    await wait(590)
    assert.ok(!find('Apply settings').disabled)
    await click('Apply settings')
    assert.ok(current().startsWith(name))
    assert.match(current(), /Reasoning/)
  }
  await click('OpenAI')
  await select('Ordering model', 'Balanced')
  doc.querySelector('.check input').click()
  await wait()
  await click('Test model')
  await wait(600)
  assert.ok(find('Apply settings').disabled)
  assert.match(doc.querySelector('[role=status]').textContent, /quota/)
  assert.match(current(), /DeepSeek/)
  await click('Test model')
  await wait(600)
  await click('Apply settings')
  assert.match(current(), /OpenAI/)
  await click('Disconnect')
  await click('Keep connection')
  await click('Disconnect')
  await click('Remove connection')
  assert.match(current(), /Included with Genie/)
  await click('OpenRouter')
  await click('Test model')
  await click('Reset preview')
  await wait(620)
  assert.ok(!doc.querySelector('.connection'))
  assert.equal(doc.querySelector('.usage b').textContent, '0')
  assert.equal(page.window.localStorage.length, 0)
  assert.equal(page.window.sessionStorage.length, 0)
  assert.deepEqual(errors, [])
  assert.deepEqual(network, [])
})

test('Reduced motion, model search and safe dismissal', async (t) => {
  const { page, doc, wait, find, click, errors } = render(t, true)
  await wait(90)
  assert.deepEqual(errors, [])
  assert.equal(doc.querySelectorAll('.answer p span').length, 0)
  await click('Anthropic Claude')
  await click('Use sample key')
  const search = doc.querySelector('input[type=search]')
  const change = Object.getOwnPropertyDescriptor(page.window.HTMLInputElement.prototype, 'value').set
  for (const term of ['xyz', 'rea']) {
    change.call(search, term)
    search.dispatchEvent(new page.window.Event('input', { bubbles: true }))
    await wait()
    const choices = Array.from(doc.querySelector('select').options, (o) => o.textContent)
    assert.deepEqual(choices, term === 'xyz' ? ['Balanced'] : ['Balanced', 'Reasoning'])
    assert.equal(doc.querySelector('.hint').textContent.includes('No matches'), term === 'xyz')
  }
  await click('Disconnect')
  const modal = doc.querySelector('dialog[open]')
  assert.ok(modal)
  assert.ok(modal.contains(find('Keep connection')))
  modal.dispatchEvent(new page.window.Event('cancel', { cancelable: true }))
  await wait()
  assert.ok(!doc.querySelector('dialog'))
  assert.ok(find('Disconnect'))
  await click('Test model')
  assert.ok(find('Checking…').disabled)
  assert.ok(find('Google Gemini').disabled)
  await wait(600)
  assert.ok(!find('Apply settings').disabled)
  assert.deepEqual(errors, [])
})
