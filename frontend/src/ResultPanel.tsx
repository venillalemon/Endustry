import { fmt, usePack } from './pack'
import type { Problem } from './problems'
import type { Report, StateReport } from './types'

interface Props {
  report?: Report
  /** The steady state on display: the report itself, or its `lower`. */
  shown?: StateReport
  which: 'upper' | 'lower'
  onWhich: (which: 'upper' | 'lower') => void
  problems?: Problem[]
  /** The line changed after the last solve. */
  stale: boolean
  busy: boolean
  onFocus: (id: string) => void
  /** What to call a node. */
  label: (id: string) => string | undefined
}

const ORDER = ['idle', 'starved+blocked', 'blocked', 'starved', 'full']
const STATE: Record<string, string> = { full: '满载', starved: '缺料', blocked: '堵塞', 'starved+blocked': '缺料 堵塞', idle: '停机' }

export function ResultPanel({ report, shown, which, onWhich, problems, stale, busy, onFocus, label }: Props) {
  const pack = usePack()

  if (problems) {
    return (
      <aside className="panel">
        <h2>这条产线还不能求解</h2>
        <ul className="problems">
          {problems.map((p, k) => (
            <li key={k} className={p.node ? 'link' : ''} onClick={() => p.node && onFocus(p.node)}>
              {p.text}
            </li>
          ))}
        </ul>
        <p className="muted">点一条问题可以定位到对应的设施。</p>
      </aside>
    )
  }

  if (!report || !shown) {
    return (
      <aside className="panel">
        <h2>{busy ? '求解中…' : stale ? '产线已修改' : '怎么用'}</h2>
        {stale && !busy ? (
          <p className="muted">点「求解」重新计算稳态。</p>
        ) : (
          <ol className="howto">
            <li>从左边把配方拖到画布上，一个方块就是一台机器。</li>
            <li>从产物下方的圆点拖到下一台机器原料上方的圆点。一条线就是一条传送带或管道。</li>
            <li>每种原料都要有来源（取货、上一台机器），每种产物都要有去处（存货、下一台机器）。</li>
            <li>方块里的数字是这台机器满速时每分钟的消耗和产出。</li>
            <li>点「求解」：线上的数字是实际的每分钟流量，箭头下面是机器的负荷。</li>
          </ol>
        )}
        <p className="muted">删除：点一下设施或连线选中它，再按 Delete / Backspace，或点右上角「删除所选」。按住 Shift 拖动可以框选多个。</p>
        <p className="muted">框：从左边拖一个「框」到画布上。设施的中心在框里就属于它，拖出去就不属于；框与框之间的线只在两端各留一小段。拖框的边或角调整大小，拖框名连里面的设施一起移动，双击框名改名，× 去掉框。</p>
      </aside>
    )
  }

  const machines = shown.nodes
    .filter((n) => n.type === 'machine')
    .sort((a, b) => ORDER.indexOf(a.state ?? '') - ORDER.indexOf(b.state ?? '') || (a.utilization ?? 0) - (b.utilization ?? 0))
  const supply = shown.power.base_w + shown.power.generated_w

  return (
    <aside className="panel">
      {report.lower && (
        <div className="notice">
          <b>这条产线里有环，稳态不止一个。</b>图和下面的数字显示选中的那个：
          <div className="switch">
            <button className={which === 'upper' ? 'on' : ''} onClick={() => onWhich('upper')}>
              流量最大
            </button>
            <button className={which === 'lower' ? 'on' : ''} onClick={() => onWhich('lower')}>
              流量最小
            </button>
          </div>
          <small>两个都满足全部速率约束，两者之间可能还有别的稳态。实际停在哪个，取决于环里现有多少料。</small>
        </div>
      )}

      <h2>仓库每分钟净变化</h2>
      {Object.keys(shown.depot).length === 0 && <p className="muted">没有接仓库。</p>}
      <table className="depot">
        <tbody>
          {Object.entries(shown.depot)
            .sort((a, b) => b[1] - a[1])
            .map(([item, v]) => (
              <tr key={item}>
                <td>
                  <img src={pack.itemIcon(item)} alt="" />
                  {pack.itemName(item)}
                </td>
                <td className={v > 0 ? 'plus' : v < 0 ? 'minus' : ''}>
                  {v > 0 ? '+' : ''}
                  {fmt(v)}
                </td>
              </tr>
            ))}
        </tbody>
      </table>

      <h2>电力</h2>
      <p className={shown.power.ok ? '' : 'minus'}>
        需要 {fmt(shown.power.demand_w)} W，供给 {fmt(supply)} W{shown.power.ok ? '' : '，不够'}
      </p>
      <p className="muted">
        核心 {fmt(shown.power.base_w)} W + 发电 {fmt(shown.power.generated_w)} W。按所有机器的额定功率估算，不影响流量计算。
      </p>

      <h2>机器负荷</h2>
      <ul className="machines">
        {machines.map((n) => (
          <li key={n.id} onClick={() => onFocus(n.id)} title={`${STATE[n.state ?? ''] ?? ''}，点击定位`}>
            <span>{label(n.id)}</span>
            <i>
              <b style={{ width: `${Math.min(100, (n.utilization ?? 0) * 100)}%` }} />
            </i>
            <em>{fmt((n.utilization ?? 0) * 100)}%</em>
            <small>{STATE[n.state ?? ''] ?? ''}</small>
          </li>
        ))}
      </ul>
      {!report.lower && report.warnings.map((w, k) => <p key={k} className="muted">{w}</p>)}
    </aside>
  )
}
