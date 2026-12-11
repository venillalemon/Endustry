import { useRef, useState, type PointerEvent } from 'react'
import { useViewport } from '@xyflow/react'

export interface Rect {
  x: number
  y: number
  width: number
  height: number
}

/** A frame as drawn. Its rectangle is its own: it does not follow the facilities in it. */
export interface Frame extends Rect {
  name: string
  empty: boolean
}

export const contains = (r: Rect, x: number, y: number) => x >= r.x && x <= r.x + r.width && y >= r.y && y <= r.y + r.height

const MIN = { width: 160, height: 120 }
const GRIPS = ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'] as const
type Grip = (typeof GRIPS)[number]

/** The rectangle after its `grip` side or corner has been pulled by dx, dy. */
function pulled(r: Rect, grip: Grip, dx: number, dy: number): Rect {
  let { x, y, width, height } = r
  if (grip.includes('e')) width = Math.max(MIN.width, r.width + dx)
  if (grip.includes('s')) height = Math.max(MIN.height, r.height + dy)
  if (grip.includes('w')) {
    width = Math.max(MIN.width, r.width - dx)
    x = r.x + r.width - width
  }
  if (grip.includes('n')) {
    height = Math.max(MIN.height, r.height - dy)
    y = r.y + r.height - height
  }
  return { x, y, width, height }
}

interface Props {
  frame: Frame
  /** Moves the frame and what is in it, by this much in canvas units. */
  onMove: (name: string, dx: number, dy: number) => void
  /** Gives the frame this rectangle; what is in it stays where it is. */
  onResize: (name: string, rect: Rect) => void
  /** The frame has been let go of, after a move or a resize, with this rectangle. */
  onDone: (name: string, rect: Rect, how: 'moved' | 'resized') => void
  /** Returns false when the new name is taken. */
  onRename: (name: string, to: string) => boolean
  onRemove: (name: string) => void
}

/** Drag the name to move the frame with its facilities, a side or corner to resize it, double-click the name to rename, × to drop the frame. */
export function FrameBox({ frame, onMove, onResize, onDone, onRename, onRemove }: Props) {
  const { zoom } = useViewport()
  const [editing, setEditing] = useState(false)
  // the drag in progress: where it started, and the rectangle then and now
  const drag = useRef<{ x: number; y: number; from: Rect; now: Rect; grip?: Grip } | null>(null)

  const down = (grip?: Grip) => (e: PointerEvent<HTMLElement>) => {
    if (editing || e.button !== 0 || (!grip && (e.target as HTMLElement).closest('i'))) return
    e.stopPropagation()
    e.currentTarget.setPointerCapture(e.pointerId)
    const from = { x: frame.x, y: frame.y, width: frame.width, height: frame.height }
    drag.current = { x: e.clientX, y: e.clientY, from, now: from, grip }
  }
  const move = (e: PointerEvent<HTMLElement>) => {
    const d = drag.current
    if (!d) return
    const dx = (e.clientX - d.x) / zoom
    const dy = (e.clientY - d.y) / zoom
    if (d.grip) {
      d.now = pulled(d.from, d.grip, dx, dy)
      onResize(frame.name, d.now)
    } else {
      const now = { ...d.from, x: d.from.x + dx, y: d.from.y + dy }
      onMove(frame.name, now.x - d.now.x, now.y - d.now.y)
      d.now = now
    }
  }
  const up = () => {
    const d = drag.current
    drag.current = null
    if (d && (d.now.x !== d.from.x || d.now.y !== d.from.y || d.now.width !== d.from.width || d.now.height !== d.from.height)) onDone(frame.name, d.now, d.grip ? 'resized' : 'moved')
  }
  const commit = (value: string) => {
    const to = value.trim()
    if (!to || to === frame.name || onRename(frame.name, to)) setEditing(false)
  }

  // the grips are as thick on the screen whatever the zoom, but never so thick that they cover a small frame
  const grip = Math.min(12 / zoom, frame.width / 4, frame.height / 4)

  // the name is not inside the box: the box lies under the links, the name has to stay above them to be grabbed
  return (
    <>
      <div
        className={`zone${frame.empty ? ' empty' : ''}`}
        style={{ transform: `translate(${frame.x}px, ${frame.y}px)`, width: frame.width, height: frame.height, ['--grip' as string]: `${grip}px` }}
      >
        {frame.empty && <span>把设施拖进来</span>}
        {GRIPS.map((g) => (
          <u key={g} className={`zone-grip ${g} nodrag nopan`} onPointerDown={down(g)} onPointerMove={move} onPointerUp={up} onPointerCancel={up} title="拖动：调整框的大小" />
        ))}
      </div>
      <b
        className="zone-name nodrag nopan"
        style={{ transform: `translate(${frame.x}px, ${frame.y}px)` }}
        onPointerDown={down()}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={up}
        onDoubleClick={() => setEditing(true)}
        title="拖动：连同里面的设施一起移动。双击：改名"
      >
        {editing ? (
          <input
            autoFocus
            defaultValue={frame.name}
            size={Math.max(4, frame.name.length * 2)}
            onFocus={(e) => e.target.select()}
            onBlur={(e) => commit(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') commit(e.currentTarget.value)
              if (e.key === 'Escape') setEditing(false)
              e.stopPropagation()
            }}
          />
        ) : (
          frame.name
        )}
        <i onClick={() => onRemove(frame.name)} title="去掉这个框，里面的设施留下">
          ×
        </i>
      </b>
    </>
  )
}
