import { BaseEdge, EdgeLabelRenderer, type EdgeProps } from '@xyflow/react'
import type { FEdge } from './graph'
import { fmt, usePack } from './pack'
import { useActions, useResults } from './state'

/** A belt or pipe, drawn top to bottom. After a solve it carries a label with its units per minute. */
export function FlowEdge(props: EdgeProps<FEdge>) {
  const { id, sourceX: sx, sourceY: sy, targetX: tx, targetY: ty, selected, markerEnd, data } = props
  const pack = usePack()
  const results = useResults()
  const report = results.links.get(id)
  const { pick } = useActions()

  const folded = data?.folded
  if (folded && !folded.open && !selected) {
    // a link to another zone runs underground: a stub at each end with the name of the zone at the other end
    const STUB = 14
    const flow = report?.flow ?? 0
    const state = report ? (flow > 1e-6 ? 'moving' : 'stopped') : ''
    const amount = report ? fmt(flow) : ''
    const title = `${report?.item ? `${pack.itemName(report.item)}，` : ''}${folded.from} → ${folded.to}。点一下画出整条线`
    return (
      <>
        <BaseEdge
          id={id}
          path={`M ${sx},${sy} L ${sx},${sy + STUB} M ${tx},${ty - STUB - 4} L ${tx},${ty}`}
          className={`flow-edge stub under ${state}${results.problemLinks.has(id) ? ' bad' : ''}`}
          markerEnd={markerEnd}
        />
        <EdgeLabelRenderer>
          <div
            className={`edge-label stub ${state}`}
            style={{ transform: `translate(-50%, 0) translate(${sx}px, ${sy + STUB + 1 + folded.out * 17}px)` }}
            title={title}
            onClick={() => pick(id)}
          >
            {amount} → {folded.to}
          </div>
          <div
            className={`edge-label stub ${state}`}
            style={{ transform: `translate(-50%, -100%) translate(${tx}px, ${ty - STUB - 5 - folded.in * 17}px)` }}
            title={title}
            onClick={() => pick(id)}
          >
            {folded.from} → {amount}
          </div>
        </EdgeLabelRenderer>
      </>
    )
  }

  const bend = (data?.lane ?? 0) * 34 // separates parallel links
  let path: string
  let labelX: number
  let labelY: number
  if (ty >= sy + 12) {
    // an S curve downwards
    const reach = Math.max(28, (ty - sy) * 0.5)
    path = `M ${sx},${sy} C ${sx + bend},${sy + reach} ${tx + bend},${ty - reach} ${tx},${ty}`
    // the point of the curve at `labelAt`
    const t = data?.labelAt ?? 0.5
    const at = (p0: number, p1: number, p2: number, p3: number) =>
      (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t ** 2 * p2 + t ** 3 * p3
    labelX = at(sx, sx + bend, tx + bend, tx)
    labelY = at(sy, sy + reach, ty - reach, ty)
  } else {
    // a link that runs back up (a loop): out below the source, around the side, in from above the target
    const side = tx >= sx ? Math.max(sx, tx) + 110 + bend : Math.min(sx, tx) - 110 - bend
    const mid = (sy + ty) / 2
    path = `M ${sx},${sy} C ${sx},${sy + 60} ${side},${sy + 60} ${side},${mid} C ${side},${ty - 60} ${tx},${ty - 60} ${tx},${ty}`
    labelX = side
    labelY = mid
  }

  const flow = report?.flow ?? 0
  const state = report ? (flow > 1e-6 ? (flow >= report.cap - 1e-6 ? 'moving full' : 'moving') : 'stopped') : ''
  const cls = `flow-edge ${state}${folded ? ' under' : ''}${selected ? ' selected' : ''}${results.problemLinks.has(id) ? ' bad' : ''}`

  return (
    <>
      <BaseEdge id={id} path={path} className={cls} markerEnd={markerEnd} />
      {report && (
        <EdgeLabelRenderer>
          <div
            className={`edge-label ${state}${results.debug ? ' debug' : ''}`}
            style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}
            title={
              `${report.item ? pack.itemName(report.item) : '上游没有接东西'}：${fmt(flow)}/分，这条线最多 ${fmt(report.cap)}/分` +
              `\n上游最多能送 ${fmt(report.offer)}，下游最多能收 ${fmt(report.accept)}`
            }
          >
            {fmt(flow)}
            {results.debug && (
              // the smaller of the two is what holds the flow where it is: shown in black
              <small>
                <span className={report.offer <= report.accept + 1e-6 ? 'binds' : ''}>offer {fmt(report.offer)}</span>
                <span className={report.accept <= report.offer + 1e-6 ? 'binds' : ''}>accept {fmt(report.accept)}</span>
              </small>
            )}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  )
}
