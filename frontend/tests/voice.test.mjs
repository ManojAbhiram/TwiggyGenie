import test from 'node:test'
import assert from 'node:assert/strict'
import { appendDictation, draftLimit, speechIssue, spokenReply } from '../src/lib/voice.ts'

test('dictation appends a draft, including dictated approval words, without interpreting it', () => {
  assert.deepEqual(appendDictation('', ' yes  '), { value: 'yes' })
  assert.deepEqual(appendDictation('no nuts,', '  veg only'), { value: 'no nuts, veg only' })
  assert.deepEqual(appendDictation('₹300\n', 'or less'), { value: '₹300\nor less' })
})
test('empty and oversized phrases never replace drafts or silently lose restrictions', () => {
  for (const phrase of ['', ' '.repeat(4), 'a'.repeat(draftLimit) + ' no nuts']) {
    const result = appendDictation('Dosa', phrase)
    assert.ok(result.error)
    assert.equal(result.value, undefined)
  }
  assert.equal(appendDictation('', 'a'.repeat(draftLimit)).value.length, draftLimit)
})
test('voice errors are actionable and prices and quantities are pronounceable', () => {
  assert.match(speechIssue('not-allowed'), /permissions/)
  assert.match(speechIssue('audio-capture'), /microphone/)
  assert.match(speechIssue('network'), /speech service/)
  assert.equal(spokenReply('2 × Dosa for ₹1,210?'), '2 times Dosa for 1,210 rupees?')
})
