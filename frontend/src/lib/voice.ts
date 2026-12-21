// Web Speech recognition is still prefixed in some browsers.
export interface Recognition {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: (event: { results: ArrayLike<{ 0: { transcript: string }; isFinal: boolean }> }) => void
  onerror: (event: { error: string }) => void
  onend: () => void
  start(): void
  stop(): void
  abort(): void
}

export function speechInput() {
  type Constructor = new () => Recognition
  const browser = window as Window & {
    SpeechRecognition?: Constructor
    webkitSpeechRecognition?: Constructor
  }
  return browser.SpeechRecognition ?? browser.webkitSpeechRecognition
}

export const draftLimit = 1800

export function appendDictation(draft: string, phrase: string) {
  const text = phrase.trim()
  const space = draft && !/\s$/.test(draft) ? ' ' : ''
  const next = draft + space + text
  // Never truncate dictated amounts or restrictions to make them fit.
  if (!text) return { error: 'No speech detected. Try again or type your message.' }
  if (next.length > draftLimit)
    return { error: 'That exceeds the message limit. Shorten the draft and try again.' }
  return { value: next }
}

export function speechIssue(code: string) {
  switch (code) {
    case 'not-allowed':
    case 'service-not-allowed':
      return 'Microphone access is blocked. Check browser permissions or type instead.'
    case 'audio-capture':
      return 'No microphone is available. Check your device or type instead.'
    case 'network':
      return 'The browser could not reach its speech service. Try typing instead.'
    case 'no-speech':
      return 'No speech detected. Try again or type your message.'
    default:
      return 'Dictation is unavailable. You can still type your message.'
  }
}

export function spokenReply(text: string) {
  return text.replace(/₹([\d,]+)/g, '$1 rupees').replace(/(\d+) × /g, '$1 times ')
}
