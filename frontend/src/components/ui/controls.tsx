/** Aceternity UI registry adaptations. See ../../../README.md. Native keyboard controls are preserved. */
import { type ComponentProps, type ReactNode, useId, useLayoutEffect, useRef, useState } from 'react'
import {
  AnimatePresence,
  LayoutGroup,
  motion,
  useReducedMotion,
  type HTMLMotionProps,
} from 'motion/react'
import { Check, Eye, EyeOff, LoaderCircle, TriangleAlert } from 'lucide-react'
import { usePointerGlow } from './layout'

const layer = 'tw-pointer-events-none tw-absolute tw-inset-0'
const spring = { type: 'spring' as const, bounce: 0.18, duration: 0.34 }

function HoverBorderGradient() {
  const reduce = useReducedMotion()
  const edge = 'radial-gradient(40% 90% at 50% 0%, #9cffd6, transparent)'
  const highlight = 'radial-gradient(90% 130% at 50% 100%, #ffcd7c, transparent)'
  return (
    <motion.span
      aria-hidden="true"
      className={layer + ' border-highlight'}
      variants={{ idle: { background: edge }, hot: { background: highlight } }}
      transition={{ duration: reduce ? 0 : 0.35 }}
    />
  )
}

type ButtonProps = HTMLMotionProps<'button'> & {
  children: ReactNode
  accent?: boolean
  status?: 'idle' | 'loading' | 'success' | 'error'
}

export function StatefulButton({
  children,
  accent,
  status = 'idle',
  disabled,
  ...props
}: ButtonProps) {
  const reduce = useReducedMotion()
  const busy = status === 'loading'
  const content = (
    <>
      {status !== 'idle' && (
        <motion.span
          key={status}
          aria-hidden="true"
          initial={reduce ? false : { scale: 0.45, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
        >
          {busy ? (
            <LoaderCircle size={16} className="spin" />
          ) : status === 'success' ? (
            <Check size={16} />
          ) : (
            <TriangleAlert size={16} />
          )}
        </motion.span>
      )}
      {children}
    </>
  )
  return (
    <motion.button
      type="button"
      disabled={disabled || busy}
      aria-busy={busy}
      initial="idle"
      animate="idle"
      whileHover="hot"
      whileFocus="hot"
      whileTap={reduce || disabled || busy ? undefined : { scale: 0.985 }}
      {...props}
    >
      {accent ? (
        <>
          <HoverBorderGradient />
          <span className="action-content tw-relative">{content}</span>
        </>
      ) : (
        content
      )}
    </motion.button>
  )
}

type Card = { value: string; content: ReactNode; className?: string; description?: string }
type Selection = { label: string; current: string; choose: (value: string) => void }

export function HoverEffect({
  items,
  label,
  current,
  choose,
  disabled,
}: Selection & {
  items: Card[]
  disabled?: boolean
}) {
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null)
  const reduce = useReducedMotion()
  const group = useId()
  return (
    <LayoutGroup id={group}>
      <div className="provider-grid tw-grid" role="group" aria-label={label}>
        {items.map(({ value, content, className = '', description }, index) => (
          <StatefulButton
            key={value}
            className={'option tw-relative tw-isolate ' + className}
            aria-label={value}
            aria-description={description}
            aria-pressed={value === current}
            disabled={disabled}
            onMouseEnter={() => setHoveredIndex(index)}
            onMouseLeave={() => setHoveredIndex(null)}
            onFocus={() => setHoveredIndex(index)}
            onBlur={() => setHoveredIndex(null)}
            onClick={() => choose(value)}
          >
            <AnimatePresence>
              {hoveredIndex === index && !disabled && (
                <motion.span
                  aria-hidden="true"
                  className={layer + ' hover-bg'}
                  layoutId={reduce ? undefined : 'hoverBackground'}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: reduce ? 0 : 0.14, layout: spring }}
                />
              )}
            </AnimatePresence>
            {content}
          </StatefulButton>
        ))}
      </div>
    </LayoutGroup>
  )
}

// These are exclusive choices, so keep pressed buttons instead of tab panels.
export function Tabs({ values, current, choose, label }: Selection & { values: string[] }) {
  const group = useId()
  const reduce = useReducedMotion()
  return (
    <LayoutGroup id={group}>
      <div className="segments" role="group" aria-label={label}>
        {values.map((value) => (
          <StatefulButton
            key={value}
            className="tw-relative tw-isolate"
            aria-pressed={value === current}
            onClick={() => choose(value)}
          >
            {value === current && (
              <motion.span
                className={layer + ' selection'}
                aria-hidden="true"
                layoutId={reduce ? undefined : 'clickedbutton'}
                transition={spring}
              />
            )}
            {value}
          </StatefulButton>
        ))}
      </div>
    </LayoutGroup>
  )
}

export function Label(props: ComponentProps<'label'>) {
  return <label {...props} />
}

function InputFrame({ children }: { children: ReactNode }) {
  const { move, background } = usePointerGlow()
  return (
    <motion.span className="input-frame tw-relative tw-block tw-min-w-0" onMouseMove={move}>
      <motion.span aria-hidden="true" className={layer + ' input-glow'} style={{ background }} />
      {children}
    </motion.span>
  )
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Label className="field">
      {label}
      <InputFrame>{children}</InputFrame>
    </Label>
  )
}

export function PasswordInput({
  label,
  id: providedId,
  toggleLabel = label.toLowerCase(),
  ...props
}: Omit<ComponentProps<'input'>, 'type'> & { label: string; toggleLabel?: string }) {
  const generatedId = useId()
  const id = providedId ?? generatedId
  const [visible, setVisible] = useState(false)
  const action = (visible ? 'Hide ' : 'Show ') + toggleLabel
  const Icon = visible ? EyeOff : Eye
  return (
    <div className="field password-field">
      <Label htmlFor={id}>{label}</Label>
      <InputFrame>
        <input
          id={id}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          {...props}
          type={visible ? 'text' : 'password'}
        />
        <StatefulButton
          type="button"
          className="password-toggle"
          aria-label={action}
          title={action}
          aria-controls={id}
          disabled={props.disabled}
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => setVisible((shown) => !shown)}
        >
          <Icon aria-hidden="true" />
        </StatefulButton>
      </InputFrame>
    </div>
  )
}

export function Input({ label, ...props }: ComponentProps<'input'> & { label: string }) {
  return (
    <Field label={label}>
      <input className="tw-relative" {...props} />
    </Field>
  )
}

// The browser handles trapping focus, restoring focus, and making the page inert.
export function AnimatedModal({
  title,
  children,
  onDismiss,
}: {
  title: string
  children: ReactNode
  onDismiss: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const reduce = useReducedMotion()
  useLayoutEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])
  return (
    <dialog
      ref={dialog}
      className="modal"
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault()
        onDismiss()
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onDismiss()
      }}
    >
      <motion.div
        className="panel"
        initial={reduce ? false : { opacity: 0, scale: 0.96, rotateX: 8, y: 12 }}
        animate={{ opacity: 1, scale: 1, rotateX: 0, y: 0 }}
        transition={spring}
      >
        <h2 id={titleId}>{title}</h2>
        {children}
      </motion.div>
    </dialog>
  )
}
