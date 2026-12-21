/** Aceternity UI registry adaptations for React. Source links in ../../../README.md. */
import { type MouseEvent, type ReactNode, useState } from 'react'
import {
  motion,
  useMotionTemplate,
  useMotionValue,
  useMotionValueEvent,
  useReducedMotion,
  useScroll,
} from 'motion/react'

type Content = { children: ReactNode; className?: string }
const layer = 'tw-absolute tw-inset-0 tw-pointer-events-none'

export function Navbar({ children }: Content) {
  const { scrollY } = useScroll()
  const [compact, setCompact] = useState(false)
  const reduce = useReducedMotion()
  useMotionValueEvent(scrollY, 'change', (y) => setCompact(y > 80))
  return (
    <header className="tw-sticky tw-top-0 tw-z-40">
      <motion.div
        initial={false}
        className={compact ? 'nav compact' : 'nav'}
        animate={{
          width: compact ? '96%' : '100%',
          y: compact ? 8 : 0,
          borderRadius: compact ? 20 : 0,
        }}
        transition={reduce ? { duration: 0 } : { type: 'spring', stiffness: 240, damping: 32 }}
      >
        <div className="wrap toolbar">{children}</div>
      </motion.div>
    </header>
  )
}

// Share pointer coordinates between the dotted header and the form input treatment.
export function usePointerGlow() {
  const x = useMotionValue(-300)
  const y = useMotionValue(-300)
  const reduce = useReducedMotion()
  function move({ currentTarget, clientX, clientY }: MouseEvent<HTMLElement>) {
    if (reduce) return
    const { left, top } = currentTarget.getBoundingClientRect()
    x.set(clientX - left)
    y.set(clientY - top)
  }
  const maskImage = useMotionTemplate`radial-gradient(190px circle at ${x}px ${y}px,black,transparent)`
  const background = useMotionTemplate`radial-gradient(110px circle at ${x}px ${y}px,var(--teal),transparent)`
  return { maskImage, background, move }
}

export function HeroHighlight({ children }: Content) {
  const { maskImage, move } = usePointerGlow()
  return (
    <div className="heading tw-relative tw-isolate" onMouseMove={move}>
      <span aria-hidden="true" className={layer + ' dots'} />
      <motion.span
        aria-hidden="true"
        className={layer + ' dots dots-active'}
        style={{ maskImage, WebkitMaskImage: maskImage }}
      />
      {children}
    </div>
  )
}

export function Highlight({ children }: Content) {
  const reduce = useReducedMotion()
  return (
    <motion.span
      className="highlight"
      initial={reduce ? false : { backgroundSize: '0% 100%' }}
      animate={{ backgroundSize: '100% 100%' }}
      transition={{ duration: 0.52, ease: 'easeOut' }}
    >
      {children}
    </motion.span>
  )
}

export function BentoGrid({ children }: Content) {
  return <div className="layout tw-grid tw-items-start">{children}</div>
}

export function BentoGridItem({ children, className = '' }: Content) {
  return <section className={'panel tw-min-w-0 tw-relative ' + className}>{children}</section>
}

export function BackgroundGradient({ children, className = '' }: Content) {
  const reduce = useReducedMotion()
  const [hovered, setHovered] = useState(false)
  return (
    <div
      className={'tw-relative tw-isolate gradient-frame ' + className}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      {['gradient-halo', 'gradient-edge'].map((name) => (
        <motion.div
          key={name}
          aria-hidden="true"
          className={layer + ' gradient ' + name}
          initial={false}
          animate={{ backgroundPosition: hovered ? '100% 50%' : '0% 50%' }}
          transition={{ duration: reduce ? 0 : 0.75, ease: 'easeInOut' }}
        />
      ))}
      <div className="gradient-content tw-relative">{children}</div>
    </div>
  )
}

export function TextGenerateEffect({ words }: { words: string }) {
  const reduce = useReducedMotion()
  // Reveal only the incoming answer. Keep price, ETA and confirmation stationary.
  return (
    <p aria-live="polite" aria-atomic="true">
      {reduce ? (
        words
      ) : (
        <span key={words}>
          {words.split(' ').map((word, index) => (
            <motion.span
              key={index}
              initial={{ opacity: 0.28 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.16, delay: Math.min(0.28, index * 0.012) }}
            >
              {index > 0 && ' '}
              {word}
            </motion.span>
          ))}
        </span>
      )}
    </p>
  )
}
