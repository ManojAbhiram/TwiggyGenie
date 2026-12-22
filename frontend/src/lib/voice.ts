// Web Speech recognition is still prefixed in some browsers.
export interface Recognition {
  processLocally?: boolean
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

type PackOptions = { langs: string[]; processLocally: true }
type Constructor = {
  new (): Recognition
  available?(options: PackOptions): Promise<string>
  install?(options: PackOptions): Promise<boolean>
}

export function speechInput() {
  const browser = window as Window & {
    SpeechRecognition?: Constructor
    webkitSpeechRecognition?: Constructor
  }
  return browser.SpeechRecognition ?? browser.webkitSpeechRecognition
}

export async function localSpeech(engine: Constructor) {
  if (!engine.available || !('processLocally' in engine.prototype)) return
  let download: string | undefined
  for (const lang of ['en-IN', 'en-US']) {
    try {
      const status = await engine.available({ langs: [lang], processLocally: true })
      if (status === 'available') return { lang, ready: true }
      if (engine.install && ['downloadable', 'downloading'].includes(status)) download ??= lang
    } catch {
      // Some browsers expose the API but disable language packs.
    }
  }
  if (download) return { lang: download, ready: false }
}

export function keyboardDictation(platform: string) {
  if (/^Win/i.test(platform)) return 'Click the message field and press Windows + H for voice typing.'
  if (/^Mac/i.test(platform)) return 'Click the message field and use Dictation from the Edit menu.'
  return 'Select the message field and use the microphone on your keyboard if available.'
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
      return 'Microphone access is blocked. Check browser permissions or type instead.'
    case 'audio-capture':
      return 'No microphone is available. Check your device or type instead.'
    case 'network':
    case 'service-not-allowed':
    case 'language-not-supported':
      return 'The browser speech service is unavailable. Your draft is unchanged.'
    case 'no-speech':
      return 'No speech detected. Try again or type your message.'
    default:
      return 'Dictation is unavailable. You can still type your message.'
  }
}

export function spokenReply(text: string) {
  return text.replace(/₹([\d,]+)/g, '$1 rupees').replace(/(\d+) × /g, '$1 times ')
}
