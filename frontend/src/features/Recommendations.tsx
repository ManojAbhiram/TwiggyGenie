import { useEffect, useState } from 'react'
import { ArrowUpRight, CloudRain, CloudSun, Sunrise, Moon, Sun, Utensils } from 'lucide-react'
import { api, money, pic, type Dish } from '../lib/api'
import { useApp } from '../lib/context'
import { StatefulButton as Button } from '../components/ui/controls'
import '../recommendations.css'

type Picks = {
  slot: string
  city: string
  weather_enabled: boolean
  weather: { condition: string; celsius: number } | null
  picks: { dish: Dish; reason?: string }[]
}
export function Recommendations() {
  const { city, profile, cart, order, open, messages, busy } = useApp()
  const [useWeather, enableWeather] = useState(false)
  const [result, set] = useState<Picks>()
  const [refresh, tick] = useState(0)
  const [waiting, wait] = useState(false)
  const hidden = !!(cart.preview || cart.proposal || messages.length || cart.warnings.length)
  useEffect(() => {
    const id = setInterval(() => tick((n) => n + 1), 15 * 60 * 1000)
    return () => clearInterval(id)
  }, [])
  useEffect(() => {
    let active = true
    set(undefined)
    if (hidden) return
    wait(true)
    api<Picks>('/recommendations?' + new URLSearchParams({ city, weather: String(useWeather) }))
      .then((data) => {
        if (active && data.city === city) set(data)
      })
      .catch(() => {})
      .finally(() => {
        if (active) wait(false)
      })
    return () => {
      active = false
    }
  }, [profile?.id, city, useWeather, cart.revision, hidden, order?.status, refresh])
  if (hidden || (!result?.picks.length && !waiting)) return null
  const forecast = result?.weather
  const Icon =
    forecast?.condition === 'Rain'
      ? CloudRain
      : result?.slot === 'Breakfast'
        ? Sunrise
        : result?.slot === 'Lunch' || result?.slot === 'Afternoon'
          ? Sun
          : result?.slot
            ? Moon
            : Utensils
  return (
    <section className="picks" aria-label="Meal recommendations" aria-busy={waiting}>
      <div className="picks-head">
        <h2>
          <Icon size={17} />
          {result ? result.slot + ' picks' : 'Finding a match…'}
        </h2>
        {(result?.weather_enabled || useWeather) && (
          <Button
            className="weather-action"
            aria-pressed={useWeather}
            title="Use city-level weather from Open-Meteo. Your address stays private."
            onClick={() => enableWeather(!useWeather)}
          >
            <CloudSun size={16} />
            {useWeather ? 'Turn weather off' : 'Use city weather'}
          </Button>
        )}
      </div>
      {useWeather && result && (
        <small role="status">
          {forecast ? (
            <>
              {city} · {forecast.celsius}°C · {forecast.condition} ·{' '}
              <a href="https://open-meteo.com/" rel="noreferrer" target="_blank">
                Open-Meteo
              </a>
            </>
          ) : (
            'City weather unavailable. Showing mealtime picks.'
          )}
        </small>
      )}
      <div className="picks-list">
        {result?.picks.map(({ dish: d, reason }) => (
          <Button
            className="pick"
            key={d.id}
            disabled={busy}
            onClick={() => open('dish', { dish: d })}
          >
            <img alt="" src={pic(d.name)} />
            <span>
              <strong>{d.name}</strong>
              <small>{reason || d.restaurant_name}</small>
              <small>
                {money(d.price)} · {d.eta_minutes} min
              </small>
            </span>
            <ArrowUpRight size={14} />
          </Button>
        ))}
      </div>
    </section>
  )
}
