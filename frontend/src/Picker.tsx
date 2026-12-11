import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

export interface Option {
  key: string
  label: string
  /** Shown smaller, after the label. */
  detail?: string
  icon?: string
  /** Extra text the search box matches. */
  search?: string
}

/** A button that opens a searchable list. The list is drawn on top of the page, outside the canvas. */
export function Picker(props: {
  options: Option[]
  value?: string
  placeholder: string
  onChange: (key: string) => void
  /** Draws the button's content. */
  render: () => ReactNode
}) {
  const { options, value, placeholder, onChange, render } = props
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [at, setAt] = useState({ left: 0, top: 0, width: 0 })
  const button = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const pressedAt = useRef({ x: 0, y: 0 })
  const selected = options.find((o) => o.key === value)

  useLayoutEffect(() => {
    if (!open || !button.current) return
    const r = button.current.getBoundingClientRect()
    const width = Math.max(r.width, 260)
    const height = 340
    setAt({
      left: Math.min(r.left, window.innerWidth - width - 8),
      top: r.bottom + height > window.innerHeight ? Math.max(8, r.top - height - 4) : r.bottom + 4,
      width,
    })
  }, [open])

  useEffect(() => {
    if (!open) return
    const close = (e: Event) => {
      const t = e.target as globalThis.Node
      if (!panel.current?.contains(t) && !button.current?.contains(t)) setOpen(false)
    }
    const key = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    window.addEventListener('pointerdown', close, true)
    window.addEventListener('wheel', close, true)
    window.addEventListener('keydown', key)
    return () => {
      window.removeEventListener('pointerdown', close, true)
      window.removeEventListener('wheel', close, true)
      window.removeEventListener('keydown', key)
    }
  }, [open])

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return options
    return options.filter((o) => `${o.label} ${o.detail ?? ''} ${o.search ?? ''}`.toLowerCase().includes(q))
  }, [options, query])

  const pick = (key: string) => {
    onChange(key)
    setOpen(false)
    setQuery('')
  }

  return (
    <>
      {/* the button fills its node, so it must not block dragging the node: a press that moves is a drag, not a click */}
      <button
        ref={button}
        type="button"
        className="picker"
        onPointerDown={(e) => (pressedAt.current = { x: e.clientX, y: e.clientY })}
        onClick={(e) => {
          const moved = Math.hypot(e.clientX - pressedAt.current.x, e.clientY - pressedAt.current.y)
          if (moved < 5) setOpen((o) => !o)
        }}
        title={selected?.label ?? placeholder}
      >
        {render()}
      </button>
      {open &&
        createPortal(
          <div ref={panel} className="picker-panel" style={{ left: at.left, top: at.top, width: at.width }}>
            <input
              autoFocus
              value={query}
              placeholder="搜索"
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && shown.length > 0 && pick(shown[0].key)}
            />
            <ul>
              {shown.map((o) => (
                <li key={o.key} className={o.key === value ? 'on' : ''} onClick={() => pick(o.key)}>
                  {o.icon && <img src={o.icon} alt="" loading="lazy" />}
                  <span>{o.label}</span>
                  {o.detail && <small>{o.detail}</small>}
                </li>
              ))}
              {shown.length === 0 && <li className="none">没有匹配的</li>}
            </ul>
          </div>,
          document.body,
        )}
    </>
  )
}
