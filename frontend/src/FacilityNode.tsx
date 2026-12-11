import { Handle, Position, useUpdateNodeInternals, type NodeProps } from '@xyflow/react'
import { Fragment, useEffect, useMemo } from 'react'
import { inHandle, outHandle, slotHandle, SLOTS, type FNode } from './graph'
import { fmt, KIND_NAME, usePack } from './pack'
import { Picker, type Option } from './Picker'
import { useActions, useResults } from './state'

type Mark = 'starved' | 'blocked' | undefined

/** One substance: picture on top, amount and name below. Inside a machine it is also the port links plug into. */
function Tile(props: { item: string; qty?: number; side?: 'in' | 'out'; mark?: Mark; hint?: string }) {
  const pack = usePack()
  const { item, qty, side, mark, hint } = props
  const name = pack.itemName(item)
  return (
    <div className={`tile${mark ? ` ${mark}` : ''}`} title={hint ?? name}>
      {side && (
        <Handle
          type={side === 'in' ? 'target' : 'source'}
          position={side === 'in' ? Position.Top : Position.Bottom}
          id={side === 'in' ? inHandle(item) : outHandle(item)}
          className="dot"
        />
      )}
      <div className="pic">
        <img src={pack.itemIcon(item)} alt="" draggable={false} />
        {mark && <i>{mark === 'starved' ? '缺' : '堵'}</i>}
      </div>
      <span>
        {qty !== undefined && <b>{fmt(qty)} </b>}
        {name}
      </span>
    </div>
  )
}

const ENV_NAME: Record<string, string> = { stable: '稳定环境', humid: '湿润环境', acidic: '酸性环境', xiranite: '息壤环境' }
/** The gas environment a recipe makes (`provides_env:`) or needs (`env:`), by name. */
function envOf(tags: string[] | undefined, prefix: string): string | undefined {
  const tag = tags?.find((t) => t.startsWith(prefix))
  return tag ? (ENV_NAME[tag.slice(prefix.length)] ?? tag.slice(prefix.length)) : undefined
}

export function FacilityNode({ id, data, selected }: NodeProps<FNode>) {
  const pack = usePack()
  const { update } = useActions()
  const results = useResults()
  const report = results.nodes.get(id)
  const recipe = data.recipe ? pack.recipes.get(data.recipe) : undefined
  // where material enters the line: a pickup port, or a machine that needs no input (pump, miner). One look for all of them.
  const source = data.kind === 'depot_out' || (data.kind === 'machine' && recipe?.inputs.length === 0)
  const cls = `facility ${data.kind}${source ? ' source' : ''}${selected ? ' selected' : ''}${results.problemNodes.has(id) ? ' bad' : ''}`

  const updateInternals = useUpdateNodeInternals()
  useEffect(() => updateInternals(id), [id, data.recipe, updateInternals])

  const itemOptions = useMemo<Option[]>(
    () =>
      data.kind === 'depot_out'
        ? [
            { key: '', label: '空', detail: '什么都不选' },
            ...pack.pack.items.filter((i) => i.kind === 'solid').map((i) => ({ key: i.id, label: i.name.zh ?? i.id, icon: pack.itemIcon(i.id), search: `${i.name.en ?? ''} ${i.id}` })),
          ]
        : [],
    [data.kind, pack],
  )

  // ---------------------------------------------------------------- machine:  x A + y B  --t s-->  z C + w D
  if (data.kind === 'machine') {
    if (!recipe) return <div className={cls}>?</div>
    const machine = pack.machines.get(recipe.machine)
    const perMin = (60 / recipe.time_s) * (data.speed ?? 1) // runs per minute at full speed
    const cycle = fmt(recipe.time_s / (data.speed ?? 1))
    const u = report?.utilization ?? 0
    const side = (items: typeof recipe.inputs, which: 'in' | 'out') =>
      items.map((q, k) => {
        const mark: Mark =
          which === 'in' && report?.starved_by.includes(q.item) ? 'starved' : which === 'out' && report?.blocked_by.includes(q.item) ? 'blocked' : undefined
        // the box shows amounts per minute at full speed; the recipe's own numbers are in the hint
        const hint =
          `${pack.itemName(q.item)}：满速每分钟 ${fmt(q.qty * perMin)} 个（每次 ${fmt(q.qty)} 个，${cycle} 秒一次）` +
          (report ? `\n现在每分钟 ${fmt(q.qty * report.rate)} 个` : '') +
          (mark === 'starved' ? '\n供应不足，拖慢了这台机器' : mark === 'blocked' ? '\n送不出去，拖慢了这台机器' : '')
        return (
          <Fragment key={q.item}>
            {k > 0 && <span className="plus">+</span>}
            <Tile item={q.item} qty={q.qty * perMin} side={which} mark={mark} hint={hint} />
          </Fragment>
        )
      })
    return (
      <div className={cls} title={`${machine?.name.zh ?? recipe.machine}（${id}）${machine && machine.power_w > 0 ? ` · ${fmt(machine.power_w)} W` : ''}${envOf(recipe.tags, 'env:') ? ` · 需要${envOf(recipe.tags, 'env:')}` : ''}`}>
        <div className="formula">
          {side(recipe.inputs, 'in')}
          <div className="arrow">
            <small>1min</small>
            <div className="shaft">
              <i style={{ width: `${Math.min(100, u * 100)}%` }} />
            </div>
            <small title={report ? `负荷：实际产量是满速的 ${fmt(u * 100)}%` : `${cycle} 秒一次`}>{report ? <b>{fmt(u * 100)}%</b> : ' '}</small>
          </div>
          {side(recipe.outputs, 'out')}
          {recipe.outputs.length === 0 && <span className="end">{recipe.power_out_w > 0 ? `发电 ${fmt(recipe.power_out_w)} W` : (envOf(recipe.tags, 'provides_env:') ?? '排放')}</span>}
        </div>
        {machine?.kind === 'extractor' && recipe.machine.startsWith('miner') && (
          <label className="opt nodrag">
            <input type="checkbox" checked={(data.speed ?? 1) < 1} onChange={(e) => update(id, { speed: e.target.checked ? 0.5 : 1 })} />
            低纯度矿点（半速）
          </label>
        )}
      </div>
    )
  }

  // ---------------------------------------------------------------- pickup port: the same box as a pump,  --1min-->  30 A
  if (data.kind === 'depot_out') {
    const rate = pack.pack.defaults.depot_port_rate ?? 30
    const u = report?.utilization ?? 0
    // empty until the user picks an item; nothing is ever picked for them
    const item = data.item
    const blocked = report !== undefined && item !== undefined && report.blocked_by.includes(item)
    const hint = item
      ? `${pack.itemName(item)}：最多每分钟取 ${fmt(rate)} 个` +
        (report ? `\n现在每分钟 ${fmt(report.rate)} 个` : '') +
        (blocked ? '\n下游收不下，取货被拖慢' : '') +
        '\n点击更换物品'
      : undefined
    return (
      <div className={cls} title={`${KIND_NAME[data.kind]}（${id}）`}>
        <div className="formula">
          <div className="arrow">
            <small>1min</small>
            <div className="shaft">
              <i style={{ width: `${Math.min(100, u * 100)}%` }} />
            </div>
            <small title={report ? `负荷：实际取货是满速的 ${fmt(u * 100)}%` : undefined}>{report ? <b>{fmt(u * 100)}%</b> : '\u00a0'}</small>
          </div>
          <div className="port">
            <Picker
              options={itemOptions}
              value={data.item ?? ''}
              placeholder="空，点击选择物品"
              onChange={(key) => update(id, { item: key || undefined })}
              render={() => (item ? <Tile item={item} qty={rate} mark={blocked ? 'blocked' : undefined} hint={hint} /> : <div className="tile empty">空</div>)}
            />
            <Handle type="source" position={Position.Bottom} id="out" className="dot" />
          </div>
        </div>
      </div>
    )
  }

  // ---------------------------------------------------------------- everything else: a small box
  const hasOut = data.kind !== 'depot_in'
  return (
    <div className={cls} title={`${KIND_NAME[data.kind]}（${id}）`}>
      {data.kind === 'converger'
        ? SLOTS.map((k) => <Handle key={k} type="target" position={Position.Top} id={slotHandle('in', k)} className="dot" style={{ left: `${k * 30 - 10}%` }} />)
        : <Handle type="target" position={Position.Top} id="in" className="dot" />}
      <em>{KIND_NAME[data.kind]}</em>
      {data.kind === 'limiter' && (
        <label className="nodrag">
          <input type="number" min={0.1} step={1} value={data.rate ?? 30} onChange={(e) => update(id, { rate: Math.max(0.1, Number(e.target.value) || 0.1) })} />
          /分
        </label>
      )}
      {data.kind === 'splitter'
        ? SLOTS.map((k) => <Handle key={k} type="source" position={Position.Bottom} id={slotHandle('out', k)} className="dot" style={{ left: `${k * 30 - 10}%` }} />)
        : hasOut && <Handle type="source" position={Position.Bottom} id="out" className="dot" />}
    </div>
  )
}
