import { useMemo, useState, type DragEvent } from 'react'
import { KIND_NAME, fmt, usePack } from './pack'
import type { NodeKind } from './types'

/** What a palette entry creates: a logistics piece, or a machine running `recipe`. */
export interface Spec {
  kind: NodeKind | 'frame'
  recipe?: string
}

export const DRAG_TYPE = 'application/x-ark-facility'
const LOGISTICS: Exclude<NodeKind, 'machine'>[] = ['depot_out', 'depot_in', 'splitter', 'converger', 'limiter']

export function Palette({ onAdd }: { onAdd: (spec: Spec) => void }) {
  const pack = usePack()
  const [query, setQuery] = useState('')

  const recipes = useMemo(
    () =>
      pack.pack.recipes.map((r) => {
        const ins = r.inputs.map((q) => pack.itemName(q.item))
        const outs = r.outputs.map((q) => pack.itemName(q.item))
        const machine = pack.machineName(r.machine)
        return {
          id: r.id,
          icon: pack.itemIcon((r.outputs[0] ?? r.inputs[0]).item),
          title: outs.join(' + ') || `消耗 ${ins.join(' + ')}`,
          from: outs.length > 0 && ins.length > 0 ? ins.join(' + ') : '',
          machine,
          time: `${fmt(r.time_s)} s`,
          search: `${ins.join(' ')} ${outs.join(' ')} ${machine}`.toLowerCase(),
        }
      }),
    [pack],
  )
  const q = query.trim().toLowerCase()
  const shown = q ? recipes.filter((r) => r.search.includes(q)) : recipes

  const start = (e: DragEvent, spec: Spec) => {
    e.dataTransfer.setData(DRAG_TYPE, JSON.stringify(spec))
    e.dataTransfer.effectAllowed = 'copy'
  }

  return (
    <aside className="palette">
      <h3>物流</h3>
      <div className="chips">
        {LOGISTICS.map((kind) => (
          <div key={kind} className="chip" draggable onDragStart={(e) => start(e, { kind })} onDoubleClick={() => onAdd({ kind })} title="拖到画布上，或双击添加">
            {KIND_NAME[kind]}
          </div>
        ))}
        <div className="chip" draggable onDragStart={(e) => start(e, { kind: 'frame' })} onDoubleClick={() => onAdd({ kind: 'frame' })} title="一个框：设施拖进去就属于它，拖出来就不属于；拖边或角调整大小。拖到画布上，或双击添加">
          框
        </div>
      </div>
      <h3>配方</h3>
      <input value={query} placeholder="搜索原料或产物" onChange={(e) => setQuery(e.target.value)} />
      <div className="scroll">
        {shown.map((r) => (
          <div
            key={r.id}
            className="entry"
            draggable
            onDragStart={(e) => start(e, { kind: 'machine', recipe: r.id })}
            onDoubleClick={() => onAdd({ kind: 'machine', recipe: r.id })}
            title={`${r.machine}，${r.time}\n拖到画布上，或双击添加`}
          >
            <img src={r.icon} alt="" draggable={false} loading="lazy" />
            <div>
              <strong>{r.title}</strong>
              <small>{r.from ? `← ${r.from}` : r.machine}</small>
            </div>
          </div>
        ))}
        {shown.length === 0 && <p className="muted">没有匹配的配方</p>}
      </div>
    </aside>
  )
}
