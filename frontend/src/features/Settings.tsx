import { useEffect, useRef, useState } from 'react'
import {
  ArrowUpRight,
  Check,
  KeyRound,
  Link2,
  LocateFixed,
  LogOut,
  RefreshCw,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { api, errorText, when, dietNames, type AI, type Profile, type Params } from '../lib/api'
import { useApp } from '../lib/context'
import {
  StatefulButton as Button,
  Field,
  Input,
  PasswordInput,
  HoverEffect,
  Tabs,
} from '../components/ui/controls'
import { BentoGrid, BentoGridItem, TextGenerateEffect } from '../components/ui/layout'
import { AccountAccess, ForgotPassword, startGoogle, type AccountProps } from './AccountAccess'

export function Account({ options, onOrderEmailsChange }: AccountProps) {
  const { profile: p, account, cities, city, changeCity, panel, open, notify, busy, cart } = useApp()
  const [register, signup] = useState(false),
    [saving, wait] = useState(false),
    [error, fail] = useState('')
  const [where, move] = useState(city),
    [lat, y] = useState(String(p?.lat ?? '')),
    [lng, x] = useState(String(p?.lng ?? ''))
  const [address, edit] = useState(p?.address || '')
  const [email, changeEmail] = useState('')
  const [forgot, recover] = useState(false)
  const [dirty, markDirty] = useState(false)
  const [accessBusy, onWorking] = useState(false)
  const [redirecting, redirect] = useState(false)
  const locked = saving || busy || accessBusy || redirecting
  const guestCity = panel === 'location' && !p
  const signIn = !p && !guestCity && !register
  const full = !!p || register
  const target = cities.find((c) => c.city === where)
  async function google() {
    if (locked) return
    fail('')
    redirect(true)
    try {
      await startGoogle(false, where)
    } catch (e) {
      fail(errorText(e))
      redirect(false)
    }
  }
  async function logout(all: boolean) {
    if (locked) return
    if (
      all &&
      !window.confirm(
        'Sign out on all devices? This will also revoke linked assistants and group invites.',
      )
    )
      return
    fail('')
    onWorking(true)
    try {
      await api(all ? '/auth/logout-all' : '/auth/logout', 'POST', {})
      account(null)
    } catch (e) {
      fail(errorText(e))
    } finally {
      onWorking(false)
    }
  }
  function location() {
    if (!navigator.geolocation) return fail('Choose the delivery point manually.')
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        if (
          target &&
          (Math.abs(pos.coords.latitude - target.lat) > 0.8 ||
            Math.abs(pos.coords.longitude - target.lng) > 0.8)
        ) {
          fail('Outside this delivery city. Select a supported city and set a point manually.')
          return
        }
        markDirty(true)
        y(pos.coords.latitude.toFixed(6))
        x(pos.coords.longitude.toFixed(6))
        fail('')
      },
      () => fail('Location access denied. Enter coordinates or use the suggested city point.'),
    )
  }
  async function save(form: HTMLFormElement) {
    if (guestCity) {
      changeCity(where)
      open('')
      return
    }
    if (locked) return
    fail('')
    wait(true)
    const f = new FormData(form)
    const fields = full
      ? {
          city: where,
          address: address.trim(),
          diet: f.get('diet'),
          allergens: f.getAll('allergens'),
          budget: f.get('budget') ? Number(f.get('budget')) : null,
          lat: Number(lat || target?.lat),
          lng: Number(lng || target?.lng),
        }
      : {}
    try {
      const result = await api<Profile>(
        p ? '/profile' : register ? '/auth/register' : '/auth/login',
        p ? 'PATCH' : 'POST',
        p ? fields : { ...fields, email: f.get('email'), password: f.get('password') },
      )
      account(result)
      notify(
        p
          ? 'Preferences saved. Review your cart again.'
          : register && options?.mail
            ? 'Signed in. Check your inbox to verify your email.'
            : 'Signed in. You can now chat and add dishes.',
      )
    } catch (e) {
      fail(errorText(e))
    } finally {
      wait(false)
    }
  }
  if (signIn && forgot) {
    return (
      <ForgotPassword
        email={email}
        change={changeEmail}
        back={() => recover(false)}
        google={!!options?.google}
      />
    )
  }
  return (
    <>
      {!p && !guestCity && (
        <Tabs
          values={['Sign in', 'Create account']}
          current={register ? 'Create account' : 'Sign in'}
          choose={(s) => {
            if (locked) return
            signup(s !== 'Sign in')
            fail('')
          }}
          label="Account access"
        />
      )}
      {signIn && options?.google && (
        <>
          <Button
            className="outline block"
            disabled={locked}
            status={redirecting ? 'loading' : 'idle'}
            onClick={google}
          >
            Continue with Google <ArrowUpRight aria-hidden="true" />
          </Button>
          <div className="login-divider">or use email</div>
        </>
      )}
      {p &&
        (panel === 'account' ? (
          <>
            <AccountAccess
              profile={p}
              dirty={dirty}
              options={options}
              disabled={locked}
              onWorking={onWorking}
              onOrderEmailsChange={onOrderEmailsChange}
            />
            <h3 className="preferences-heading">Delivery &amp; preferences</h3>
          </>
        ) : (
          <p>{p.email}</p>
        ))}
      <form
        className="form"
        onChangeCapture={() => {
          if (p) markDirty(true)
        }}
        onSubmit={(e) => {
          e.preventDefault()
          void save(e.currentTarget)
        }}
      >
        {!p && !guestCity && (
          <>
            <Input
              label="Email address"
              type="email"
              name="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => changeEmail(e.target.value)}
              maxLength={254}
            />
            <PasswordInput
              key={register ? 'new' : 'existing'}
              label="Password"
              name="password"
              autoComplete={register ? 'new-password' : 'current-password'}
              required
              minLength={register ? 8 : 1}
              placeholder={register ? 'At least 8 characters' : ''}
            />
            {signIn && options?.mail && (
              <Button
                className="link forgot-password"
                disabled={locked}
                onClick={() => {
                  fail('')
                  recover(true)
                }}
              >
                Forgot password?
              </Button>
            )}
            {register && options?.mail && (
              <small>We’ll send you a verification link for order emails.</small>
            )}
          </>
        )}
        {(full || guestCity) && (
          <Field label="Delivery city">
            <select
              value={where}
              onChange={(e) => {
                move(e.target.value)
                x('')
                y('')
                edit('')
              }}
            >
              {cities.map((c) => (
                <option key={c.city}>{c.city}</option>
              ))}
            </select>
          </Field>
        )}
        {full && (
          <>
            <Input
              label="Delivery address"
              name="address"
              value={address}
              onChange={(e) => edit(e.target.value)}
              placeholder="Street, building or landmark"
              required
              minLength={3}
              maxLength={200}
            />
            <details>
              <summary>
                Delivery point · {lat || target?.lat}, {lng || target?.lng}
              </summary>
              <p>
                We estimate delivery times from this point. The default is a suggested location near
                the city centre.
              </p>
              <div className="pair">
                <Input
                  label="Latitude"
                  type="number"
                  step="any"
                  min="-90"
                  max="90"
                  value={lat || target?.lat || ''}
                  onChange={(e) => y(e.target.value)}
                  required
                />
                <Input
                  label="Longitude"
                  type="number"
                  step="any"
                  min="-180"
                  max="180"
                  value={lng || target?.lng || ''}
                  onChange={(e) => x(e.target.value)}
                  required
                />
              </div>
              <Button className="link" onClick={location}>
                <LocateFixed />
                Use my location
              </Button>
              <Button
                className="link"
                onClick={() => {
                  markDirty(true)
                  y('')
                  x('')
                  fail('')
                }}
              >
                Use city centre
              </Button>
            </details>
            <small>Saving confirms the point used for your ETA. Expand to edit.</small>
            <div className="pair">
              <Field label="Diet">
                <select name="diet" defaultValue={p?.diet || 'nonveg'}>
                  {Object.entries(dietNames).map(([k, v]) => (
                    <option value={k} key={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </Field>
              <Input
                label="Budget (₹)"
                type="number"
                name="budget"
                min="0"
                defaultValue={p?.budget ?? ''}
                placeholder="No limit"
              />
            </div>
            <fieldset>
              <legend>Exclude allergens</legend>
              {['peanut', 'tree_nut', 'dairy', 'egg', 'soy', 'gluten', 'shellfish'].map((a) => (
                <label key={a}>
                  <input
                    type="checkbox"
                    name="allergens"
                    value={a}
                    defaultChecked={p?.allergens.includes(a)}
                  />
                  {a.replace('_', ' ')}
                </label>
              ))}
            </fieldset>
            {p && (cart.lines.length > 0 || cart.preview || cart.proposal) && (
              <small>
                Changing preferences cancels pending approvals. We’ll recheck the items in your cart.
                Exclusions added in chat stay active for this meal.
              </small>
            )}
          </>
        )}
        {error && (
          <p role="alert" className="problem">
            {error}
          </p>
        )}
        <Button
          className="primary block"
          type="submit"
          disabled={locked}
          status={saving ? 'loading' : 'idle'}
        >
          {guestCity
            ? 'Explore ' + where
            : p
              ? 'Save preferences'
              : register
                ? 'Create account'
                : 'Sign in'}
        </Button>
      </form>
      {signIn && options && !options.mail && (
        <small className="login-hint">
          Password recovery by email is unavailable on this server.
        </small>
      )}
      {p && (
        <div className="accountLinks">
          <Button className="link" disabled={locked} onClick={() => open('tokens')}>
            <Link2 />
            Connected assistants
          </Button>
          <Button className="link" disabled={locked} onClick={() => open('ai')}>
            <Sparkles />
            AI settings
          </Button>
          <Button className="link danger" disabled={locked} onClick={() => void logout(false)}>
            <LogOut />
            Sign out
          </Button>
          <Button className="link danger" disabled={locked} onClick={() => void logout(true)}>
            Sign out all devices
          </Button>
        </div>
      )}
    </>
  )
}

type Token = { id: string; created_at: string; expires_at: string }
export function Tokens() {
  const [list, set] = useState<Token[]>(),
    [error, fail] = useState(''),
    [fresh, reveal] = useState(''),
    [busy, wait] = useState(false),
    [copied, copy] = useState(false)
  const path = '/me/mcp-tokens'
  async function run(method: string, id = '') {
    wait(true)
    fail('')
    reveal('')
    copy(false)
    try {
      if (method === 'POST') {
        const r = await api<{ token: string }>(path, method, {})
        reveal(r.token)
      }
      if (method === 'DELETE') await api(path + '/' + id, method)
      set((await api<{ tokens: Token[] }>(path)).tokens)
    } catch (e) {
      fail(errorText(e) + ' Refresh before retrying. Revoke any token whose secret was lost.')
    } finally {
      wait(false)
    }
  }
  useEffect(() => {
    void run('GET')
  }, [])
  return (
    <>
      <p>
        Link a trusted assistant to your own cart. This grants access to menus, cart edits, simulated
        orders and cancellations. Use the token as a Bearer credential at{' '}
        <code>{location.origin}/mcp</code>.
      </p>
      <Button className="primary" disabled={busy} onClick={() => run('POST')}>
        <KeyRound />
        Create token
      </Button>
      <Button className="link" disabled={busy} onClick={() => run('GET')}>
        Refresh
      </Button>
      {error && <p className="problem">{error}</p>}
      {fresh && (
        <div className="problem">
          <strong>Copy this token now. It appears only once.</strong>
          <Input
            label="Private token"
            type="password"
            value={fresh}
            readOnly
            onFocus={(e) => e.target.select()}
          />
          <Button
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(fresh)
                copy(true)
              } catch {
                fail('Select the token field and copy manually.')
              }
            }}
          >
            {copied ? 'Copied' : 'Copy token'}
          </Button>
        </div>
      )}
      {list?.map((t) => (
        <div className="row token" key={t.id}>
          <div>
            {t.id.slice(0, 10)}
            <small>
              Created {when(t.created_at)} · Expires {when(t.expires_at)}
            </small>
          </div>
          <Button
            className="danger"
            disabled={busy}
            onClick={() => {
              if (confirm('Revoke this assistant’s access immediately?')) void run('DELETE', t.id)
            }}
          >
            Revoke
          </Button>
        </div>
      ))}
      {!list?.length && !busy && !error && <p>No assistants connected.</p>}
    </>
  )
}

export function Preferences() {
  const { ai, settings, notify, busy } = useApp()
  const [choice, choose] = useState(ai?.mode === 'personal' ? ai.provider : 'hosted')
  const [model, pick] = useState(ai?.model || ''),
    [style, format] = useState(ai?.style || 'balanced'),
    [lang, language] = useState(ai?.language || 'english')
  const [pending, wait] = useState(''),
    [error, fail] = useState(''),
    [note, feedback] = useState('')
  const secret = useRef<HTMLInputElement>(null)
  const provider = ai?.providers.find((p) => p.id === choice),
    personal = choice !== 'hosted'
  const connection = ai?.connections.find((c) => c.provider === choice)
  const path = '/me/ai',
    link = path + '/connections/' + choice
  const ready =
    !personal ||
    (provider?.enabled && connection?.verified_model === model && connection?.status === 'verified')
  const blocked = busy || !!pending
  async function request(name: string, url = path, method = 'GET', params?: Params) {
    if (secret.current) secret.current.value = ''
    wait(name)
    fail('')
    feedback('')
    try {
      const next = await api<AI>(url, method, params)
      settings(next)
      if (name === 'apply')
        notify('Settings applied. The new chat starts without the previous history.')
      if (name === 'test') feedback('Model verified. Apply settings to use it.')
      if (name === 'save') feedback('Saved. Test the key before switching.')
      if (name === 'delete') feedback('Disconnected. Revoke the key at the provider if necessary.')
    } catch (e) {
      fail(errorText(e))
      if (method !== 'GET')
        await api<AI>(path)
          .then(settings)
          .catch(() => {})
    } finally {
      wait('')
    }
  }
  useEffect(() => {
    void request('load')
  }, [])
  if (!ai)
    return (
      <p>
        {error || 'Loading settings…'}
        <Button className="link" onClick={() => request('load')}>
          Retry
        </Button>
      </p>
    )
  function select(id: string) {
    choose(id)
    pick(
      ai?.connections.find((c) => c.provider === id)?.verified_model ||
        ai?.providers.find((p) => p.id === id)?.models[0] ||
        '',
    )
    if (secret.current) secret.current.value = ''
    fail('')
    feedback('')
  }
  const revision = ai.revision
  return (
    <BentoGrid>
      <BentoGridItem className="preferences">
        <div className="row">
          <h3>Connection</h3>
          <Button className="link" disabled={blocked} onClick={() => request('refresh')}>
            <RefreshCw />
            Refresh
          </Button>
        </div>
        <HoverEffect
          label="AI provider"
          current={choice}
          choose={select}
          disabled={blocked}
          items={[
            {
              value: 'hosted',
              content: (
                <>
                  <strong>Included with Genie</strong>
                  <small>
                    {ai.hosted.provider === 'groq' ? 'Groq · ' : ''}
                    {ai.hosted.model} · Hosted
                  </small>
                </>
              ),
            },
            ...ai.providers.map((p) => ({
              value: p.id,
              content: (
                <>
                  <strong>{p.name}</strong>
                  <small>
                    {p.reason ||
                      ai.connections.find((c) => c.provider === p.id)?.status ||
                      'Personal key'}
                  </small>
                </>
              ),
            })),
          ]}
        />
        {personal && provider?.enabled && (
          <>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                void request('save', link, 'PUT', { key: secret.current?.value.trim(), revision })
              }}
            >
              <Field label={connection ? 'Replace API key' : 'Personal API key'}>
                <input
                  ref={secret}
                  type="password"
                  autoComplete="off"
                  minLength={8}
                  maxLength={1024}
                  required
                  placeholder="Paste a key to save it privately"
                />
              </Field>
              <small>
                Saving a key makes no model call. {provider.name} receives relevant messages and tool
                results when used. Your provider may charge for tests and chats.
              </small>
              <Button
                type="submit"
                disabled={blocked}
                status={pending === 'save' ? 'loading' : 'idle'}
                className="outline"
              >
                Save key
              </Button>
            </form>
            {connection && (
              <>
                <p>
                  Key ••••{connection.suffix} · {connection.status}
                  {connection.last_test ? ' · ' + when(connection.last_test) : ''}
                </p>
                <Input
                  label="Ordering model"
                  value={model}
                  onChange={(e) => pick(e.target.value)}
                  placeholder="Enter a model ID"
                  list="models"
                />
                <datalist id="models">
                  {provider.models.map((m) => (
                    <option key={m} value={m} />
                  ))}
                </datalist>
                <small>
                  Checks tool support and streaming using sample data. This can incur a real charge.
                </small>
                <Button
                  className="outline"
                  disabled={blocked || !model}
                  status={pending === 'test' ? 'loading' : 'idle'}
                  onClick={() => request('test', link + '/test', 'POST', { revision, model })}
                >
                  Test model
                </Button>
                <Button
                  className="link danger"
                  disabled={blocked}
                  onClick={() => {
                    if (
                      confirm(
                        'Forget this connection? Any active chat using it stops. Provider-side revocation is separate.',
                      )
                    )
                      void request('delete', link + '?revision=' + revision, 'DELETE')
                  }}
                >
                  <Trash2 />
                  Disconnect
                </Button>
              </>
            )}
          </>
        )}
        <h3>Reply style</h3>
        <Tabs
          values={['concise', 'balanced', 'detailed']}
          choose={format}
          current={style}
          label="Reply style"
        />
        <Tabs values={['english', 'hinglish']} choose={language} current={lang} label="Language" />
        {error && (
          <p className="problem" role="alert">
            {error}
          </p>
        )}
        {note && <p role="status">{note}</p>}
        <p>
          Applying starts a fresh chat without sharing prior messages. Your meal stays, and any
          approval expires.
        </p>
        <Button
          className="primary block"
          disabled={blocked || !ready}
          status={pending === 'apply' ? 'loading' : 'idle'}
          onClick={() =>
            request('apply', path, 'PATCH', {
              revision,
              mode: personal ? 'personal' : 'hosted',
              ...(personal ? { provider: choice, model } : {}),
              style,
              language: lang,
            })
          }
        >
          <Check />
          Apply settings
        </Button>
      </BentoGridItem>
      <BentoGridItem className="summary">
        <h3>This chat</h3>
        <p>
          {ai.provider} · {ai.model}
        </p>
        <small>
          {ai.mode === 'personal'
            ? ai.connections.find((c) => c.provider === ai.provider)?.active_suffix
              ? 'Billed to your provider account'
              : 'Disconnected · choose a new connection'
            : 'Included with Genie'}
        </small>
        <h3>New chats after applying</h3>
        <p>
          {provider?.name || ai.hosted.provider} · {personal ? model : ai.hosted.model}
        </p>
        <small>
          {personal ? 'Your key' : 'Hosted'} · {ready ? 'Ready' : 'Needs test'}
        </small>
        <details>
          <summary>Sample response</summary>
          <TextGenerateEffect
            words={
              lang === 'hinglish'
                ? 'Dosa ₹272 ka hai. Order confirm karein?'
                : style === 'concise'
                  ? 'Place this order for ₹272?'
                  : 'One Mysore Masala Dosa for ₹272, ready in about 17 minutes. Place this order?'
            }
          />
        </details>
        <h3>Account usage</h3>
        {!ai.usage.length && <small>No measured model calls.</small>}
        {ai.usage.map((u, i) => (
          <p key={i}>
            {u.provider} · {u.model}
            <small>
              {u.operation} · {u.calls} calls · {u.tokens} tokens
            </small>
          </p>
        ))}
        <small>Model charges are separate from simulated meal totals.</small>
      </BentoGridItem>
    </BentoGrid>
  )
}
