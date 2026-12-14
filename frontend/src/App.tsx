import {
  Background,
  BackgroundVariant,
  Controls,
  MarkerType,
  ReactFlow,
  ReactFlowProvider,
  ViewportPortal,
  useEdgesState,
  useNodesState,
  useReactFlow,
  type Connection,
} from '@xyflow/react'
import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent, type DragEvent } from 'react'
import { FacilityNode } from './FacilityNode'
import { FlowEdge } from './FlowEdge'
import { contains, FrameBox, type Frame, type Rect } from './Frames'
import { arrange, assignSlots, fromLayout, handleItem, makeIds, toLayout, withPositions, ZONE_FRAME, type FacilityData, type FEdge, type FNode, type SavedFrame } from './graph'
import { KIND_NAME, PackContext, PackIndex, usePack } from './pack'
import { DRAG_TYPE, Palette, type Spec } from './Palette'
import { explain, type Problem } from './problems'
import { ResultPanel } from './ResultPanel'
import { ActionsContext, NO_RESULTS, ResultsContext, type Actions, type Results } from './state'
import type { Layout, Pack, Report, StateReport } from './types'

const STORE_KEY = 'ark-editor-v1'
const EXAMPLE_NAME: Record<string, string> = {
  parts_and_bottles: '零件和瓶子（分流器）',
  seed_loop: '锦草种子循环',
  soft_drink: '锦草软饮',
  enriched_copper_component: '赫铜装备原件',
  enriched_copper_component_sewage_reuse: '赫铜装备原件（污水回用）',
  sewage_bottling_jam: '污水装瓶（配比不平，停机）',
  liquid_heavy_xiranite: '液化重息壤',
}
const ARROW = { type: MarkerType.ArrowClosed, color: '#111', width: 9, height: 9 }
const nodeTypes = { facility: FacilityNode }
const edgeTypes = { flow: FlowEdge }

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url)
  if (!res.ok) throw new Error(`${url}: ${res.status}`)
  return res.json() as Promise<T>
}

export function App() {
  const [pack, setPack] = useState<PackIndex | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    getJson<string[]>('/api/packs')
      .then((ids) => getJson<Pack>(`/api/packs/${ids[0]}`))
      .then((p) => setPack(new PackIndex(p)))
      .catch(() => setError('连不上游戏数据服务。先在 game/ 目录运行 uv run ark-web。'))
  }, [])

  if (!pack) return <div className="splash">{error || '载入游戏数据…'}</div>
  return (
    <PackContext.Provider value={pack}>
      <ReactFlowProvider>
        <Editor />
      </ReactFlowProvider>
    </PackContext.Provider>
  )
}

const DEBUG_KEY = 'ark-editor-debug'
const NO_ZONE = '未分区'
const NEW_FRAME = { width: 460, height: 300 }

function loadSaved(): { nodes: FNode[]; edges: FEdge[]; frames: SavedFrame[] } {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE_KEY) ?? 'null')
    if (saved && Array.isArray(saved.nodes) && Array.isArray(saved.edges)) {
      const nodes = saved.nodes as FNode[]
      const kind = new Map(nodes.map((n) => [n.id, n.data.kind]))
      const frames: SavedFrame[] = Array.isArray(saved.frames) ? saved.frames : []
      // assignSlots: for lines saved before splitters and convergers had three ports each
      return { nodes, edges: assignSlots((id) => kind.get(id), saved.edges as FEdge[]), frames: named(frames, nodes) }
    }
  } catch {
    /* start empty */
  }
  return { nodes: [], edges: [], frames: [] }
}

/** The frames, with one added for every frame a node names that is not among them. */
function named(frames: SavedFrame[], nodes: FNode[]): SavedFrame[] {
  const names = new Set(frames.map((f) => f.name))
  const missing = [...new Set(nodes.flatMap((n) => (n.data.zone && !names.has(n.data.zone) ? [n.data.zone] : [])))]
  return missing.length > 0 ? [...frames, ...missing.map((name) => ({ name }))] : frames
}

/** The rectangle around the facilities of a frame, with the room a frame keeps around them. */
function around(nodes: FNode[], name: string): Rect | undefined {
  const mine = nodes.filter((n) => n.data.zone === name)
  if (mine.length === 0) return undefined
  const left = Math.min(...mine.map((n) => n.position.x))
  const top = Math.min(...mine.map((n) => n.position.y))
  const right = Math.max(...mine.map((n) => n.position.x + (n.measured?.width ?? 0)))
  const bottom = Math.max(...mine.map((n) => n.position.y + (n.measured?.height ?? 0)))
  return { x: left - ZONE_FRAME.side, y: top - ZONE_FRAME.top, width: right - left + ZONE_FRAME.side * 2, height: bottom - top + ZONE_FRAME.top + ZONE_FRAME.bottom }
}

/** The frame a facility is in: the one its middle lies in (its own, if that is one of several). */
function home(n: FNode, frames: (Rect & { name: string })[]): string | undefined {
  const x = n.position.x + (n.measured?.width ?? 120) / 2
  const y = n.position.y + (n.measured?.height ?? 80) / 2
  const inside = frames.filter((f) => contains(f, x, y))
  return (inside.find((f) => f.name === n.data.zone) ?? inside[0])?.name
}

/** The outcome of one solve, and the line it was computed for. */
interface Solved {
  signature: string
  report?: Report
  problems?: string[]
}

function Editor() {
  const pack = usePack()
  const flow = useReactFlow<FNode, FEdge>()
  const initial = useMemo(loadSaved, [])
  const [nodes, setNodes, onNodesChange] = useNodesState<FNode>(initial.nodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState<FEdge>(initial.edges)
  // each frame has its own rectangle; one that came without (named only by its facilities) gets it once they are measured
  const [saved, setSaved] = useState<SavedFrame[]>(initial.frames)
  const [solved, setSolved] = useState<Solved | null>(null)
  const [which, setWhich] = useState<'upper' | 'lower'>('upper')
  const [busy, setBusy] = useState(false)
  const [auto, setAuto] = useState(false)
  const [debug, setDebug] = useState(() => localStorage.getItem(DEBUG_KEY) !== '0')
  useEffect(() => localStorage.setItem(DEBUG_KEY, debug ? '1' : '0'), [debug])
  const [examples, setExamples] = useState<string[]>([])
  const nextNodeId = useRef(makeIds('n')).current
  const nextLinkId = useRef(makeIds('l')).current
  const fileInput = useRef<HTMLInputElement>(null)

  // fit the view once every node of a newly loaded line has been measured
  const fitPending = useRef(false)
  useEffect(() => {
    if (fitPending.current && nodes.length > 0 && nodes.every((n) => n.measured?.width)) {
      fitPending.current = false
      requestAnimationFrame(() => void flow.fitView({ padding: '6%', duration: 200, maxZoom: 1 }))
    }
  }, [nodes, flow])

  const layout = useMemo(() => toLayout(pack.pack.id, nodes, edges), [pack, nodes, edges])
  const signature = useMemo(() => JSON.stringify(layout), [layout])
  const current = solved?.signature === signature ? solved : null

  useEffect(() => {
    const t = setTimeout(() => {
      const keep = {
        nodes: nodes.map(({ id, type, position, data }) => ({ id, type, position, data })),
        edges: edges.map(({ id, type, source, target, sourceHandle, targetHandle }) => ({ id, type, source, target, sourceHandle, targetHandle })),
        frames: saved,
      }
      localStorage.setItem(STORE_KEY, JSON.stringify(keep))
    }, 300)
    return () => clearTimeout(t)
  }, [nodes, edges, saved])

  // ---------------------------------------------------------------- solving

  const solve = useCallback(async () => {
    const local = layout.nodes.flatMap((n) =>
      n.type === 'depot_out' && !n.item ? [`${n.id}: unknown item`] : n.type === 'machine' && !n.recipe ? [`${n.id}: unknown recipe`] : [],
    )
    if (layout.nodes.length === 0) return setSolved({ signature, problems: ['画布是空的，先从左边拖设施进来。'] })
    if (local.length > 0) return setSolved({ signature, problems: local })
    setBusy(true)
    try {
      const res = await fetch('/api/evaluate', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ layout }),
      })
      const body = await res.json()
      if (res.ok) {
        setSolved({ signature, report: body as Report })
        setWhich('upper')
      }
      else if (Array.isArray(body.problems)) setSolved({ signature, problems: body.problems })
      else setSolved({ signature, problems: [`服务器拒绝了这条产线（${res.status}）`] })
    } catch {
      setSolved({ signature, problems: ['连不上求解服务。'] })
    } finally {
      setBusy(false)
    }
  }, [layout, signature])

  const solveRef = useRef(solve)
  solveRef.current = solve
  useEffect(() => {
    if (!auto || nodes.length === 0) return
    const t = setTimeout(() => solveRef.current(), 400)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auto, signature])

  // what a node is called in messages and lists: what it makes, not which machine it is
  const label = useCallback(
    (id: string) => {
      const n = nodes.find((x) => x.id === id)
      if (!n) return undefined
      if (n.data.kind !== 'machine') return KIND_NAME[n.data.kind]
      const r = pack.recipes.get(n.data.recipe ?? '')
      if (!r) return '机器'
      const names = (r.outputs.length > 0 ? r.outputs : r.inputs).map((q) => pack.itemName(q.item)).join(' + ')
      return r.outputs.length > 0 ? `产 ${names}` : `耗 ${names}`
    },
    [nodes, pack],
  )
  const problems = useMemo<Problem[] | undefined>(() => current?.problems?.map((p) => explain(p, pack, label)), [current, pack, label])
  // a line with a loop has several steady states; the diagram and the panel show the chosen one
  const shown: StateReport | undefined = which === 'lower' && current?.report?.lower ? current.report.lower : current?.report
  const results = useMemo<Results>(() => {
    if (!current) return NO_RESULTS
    return {
      nodes: new Map(shown?.nodes.map((n) => [n.id, n])),
      links: new Map(shown?.links.map((l) => [l.id, l])),
      problemNodes: new Set(problems?.flatMap((p) => (p.node ? [p.node] : []))),
      problemLinks: new Set(problems?.flatMap((p) => (p.link ? [p.link] : []))),
      debug,
    }
  }, [current, shown, problems, debug])

  // ---------------------------------------------------------------- editing

  /** Puts each of the facilities asked about into the frame its middle lies in, or into none. `at`: where a facility is, when that is newer than the position we hold. */
  const settle = useCallback(
    (frames: (Rect & { name: string })[], which: (n: FNode) => boolean, at?: Map<string, { x: number; y: number }>) =>
      setNodes((ns) => {
        const zone = new Map(ns.filter(which).map((n) => [n.id, home({ ...n, position: at?.get(n.id) ?? n.position }, frames)]))
        const moved = (n: FNode) => zone.has(n.id) && zone.get(n.id) !== n.data.zone
        return ns.some(moved) ? ns.map((n) => (moved(n) ? { ...n, data: { ...n.data, zone: zone.get(n.id) } } : n)) : ns
      }),
    [setNodes],
  )

  const addNode = useCallback(
    (spec: Spec, at?: { x: number; y: number }) => {
      if (spec.kind === 'frame') {
        const taken = new Set(framesRef.current.map((f) => f.name))
        let k = 1
        while (taken.has(`框 ${k}`)) k += 1
        const corner = at ?? flow.screenToFlowPosition({ x: window.innerWidth / 2 - 230, y: window.innerHeight / 2 - 150 })
        const made = { name: `框 ${k}`, ...corner, ...NEW_FRAME }
        setSaved((fs) => [...fs, { name: made.name, rect: made }])
        // what it is put over, and is in no frame yet, is in it
        settle([...framesRef.current, made], (n) => !n.data.zone)
        return
      }
      const data: FacilityData =
        spec.kind === 'machine'
          ? { kind: 'machine', machine: pack.recipes.get(spec.recipe ?? '')?.machine, recipe: spec.recipe, speed: 1 }
          : spec.kind === 'limiter'
            ? { kind: 'limiter', rate: 30 }
            : { kind: spec.kind }
      // added without a drop point: near the middle, each a little further along so they do not stack
      const existing = flow.getNodes()
      const step = (existing.length % 8) * 28
      const middle = flow.screenToFlowPosition({ x: window.innerWidth / 2 - 120 + step, y: window.innerHeight / 2 - 120 + step })
      const id = nextNodeId(existing.map((n) => n.id))
      // dropped into a frame: it belongs to it
      const position = at ?? middle
      const zone = framesRef.current.find((f) => contains(f, position.x + 60, position.y + 40))?.name
      setNodes((ns) => [
        ...ns.map((n) => (n.selected ? { ...n, selected: false } : n)),
        { id, type: 'facility', position, data: zone ? { ...data, zone } : data, selected: true },
      ])
    },
    [flow, nextNodeId, pack, setNodes, settle],
  )

  const onDrop = useCallback(
    (e: DragEvent) => {
      const raw = e.dataTransfer.getData(DRAG_TYPE)
      if (!raw) return
      e.preventDefault()
      const at = flow.screenToFlowPosition({ x: e.clientX, y: e.clientY })
      addNode(JSON.parse(raw) as Spec, { x: at.x - 60, y: at.y - 40 })
    },
    [addNode, flow],
  )
  const onDragOver = useCallback((e: DragEvent) => {
    if (e.dataTransfer.types.includes(DRAG_TYPE)) {
      e.preventDefault()
      e.dataTransfer.dropEffect = 'copy'
    }
  }, [])

  const onConnect = useCallback(
    (c: Connection) => {
      // not addEdge: two links between the same ports are two belts, and both are kept
      const id = nextLinkId(flow.getEdges().map((e) => e.id))
      setEdges((es) => [...es, { id, type: 'flow', source: c.source, target: c.target, sourceHandle: c.sourceHandle, targetHandle: c.targetHandle }])
    },
    [flow, nextLinkId, setEdges],
  )

  const isValidConnection = useCallback(
    (c: Connection | FEdge) => {
      if (c.source === c.target) return false
      const a = handleItem(c.sourceHandle)
      const b = handleItem(c.targetHandle)
      if (a && b && a !== b) return false
      // a port of a logistics piece holds one belt; a machine's port for an item may take several
      const all = flow.getEdges()
      if (!a && all.some((e) => e.source === c.source && e.sourceHandle === c.sourceHandle)) return false
      if (!b && all.some((e) => e.target === c.target && e.targetHandle === c.targetHandle)) return false
      return true
    },
    [flow],
  )

  const actions = useMemo<Actions>(
    () => ({
      update(id, patch) {
        setNodes((ns) => ns.map((n) => (n.id === id ? { ...n, data: { ...n.data, ...patch } } : n)))
        if (patch.recipe) {
          const r = pack.recipes.get(patch.recipe)
          const ins = new Set(r?.inputs.map((q) => q.item))
          const outs = new Set(r?.outputs.map((q) => q.item))
          setEdges((es) =>
            es.filter((e) => {
              const into = e.target === id ? handleItem(e.targetHandle) : undefined
              const from = e.source === id ? handleItem(e.sourceHandle) : undefined
              return !(into && !ins.has(into)) && !(from && !outs.has(from))
            }),
          )
        }
      },
      pick(link) {
        setNodes((ns) => ns.map((n) => (n.selected ? { ...n, selected: false } : n)))
        setEdges((es) => es.map((e) => (e.selected !== (e.id === link) ? { ...e, selected: e.id === link } : e)))
      },
    }),
    [pack, setEdges, setNodes],
  )

  // ---------------------------------------------------------------- zones

  // as strings, so that dragging a node (which changes `nodes`) does not redo the links
  const zoneKey = useMemo(() => JSON.stringify(nodes.flatMap((n) => (n.data.zone ? [[n.id, n.data.zone]] : []))), [nodes])
  const selectedKey = useMemo(() => JSON.stringify(nodes.flatMap((n) => (n.selected ? [n.id] : []))), [nodes])

  const frames = useMemo<Frame[]>(() => {
    const filled = new Set(nodes.map((n) => n.data.zone))
    return saved.map((f) => ({ name: f.name, ...(f.rect ?? around(nodes, f.name) ?? { x: 0, y: 0, ...NEW_FRAME }), empty: !filled.has(f.name) }))
  }, [nodes, saved])
  const framesRef = useRef(frames)
  framesRef.current = frames

  useEffect(() => {
    if (saved.every((f) => f.rect) || !nodes.every((n) => n.measured?.width)) return
    setSaved((fs) => fs.map((f) => (f.rect ? f : { name: f.name, rect: around(nodes, f.name) ?? { x: 0, y: 0, ...NEW_FRAME } })))
  }, [nodes, saved])

  // a facility is in the frame its middle lies in. Looked at when it is let go of, and when a frame is: never while dragging.
  const onNodeDragStop = useCallback(
    (_: unknown, __: FNode, dragged: FNode[]) => {
      // where each was let go of comes from the drag; its size from the node as we hold it, which is the measured one
      const at = new Map(dragged.map((n) => [n.id, n.position]))
      settle(framesRef.current, (n) => at.has(n.id), at)
    },
    [settle],
  )

  const moveFrame = useCallback(
    (name: string, dx: number, dy: number) => {
      setSaved((fs) => fs.map((f) => (f.name === name && f.rect ? { name, rect: { ...f.rect, x: f.rect.x + dx, y: f.rect.y + dy } } : f)))
      setNodes((ns) => ns.map((n) => (n.data.zone === name ? { ...n, position: { x: n.position.x + dx, y: n.position.y + dy } } : n)))
    },
    [setNodes],
  )
  const resizeFrame = useCallback((name: string, rect: Rect) => setSaved((fs) => fs.map((f) => (f.name === name ? { name, rect } : f))), [])
  const doneFrame = useCallback(
    (name: string, rect: Rect, how: 'moved' | 'resized') => {
      const now = framesRef.current.map((f) => (f.name === name ? { ...f, ...rect } : f))
      // moved: it takes in what it now lies over. Resized: what is no longer in it is out, too.
      settle(now, how === 'moved' ? (n) => !n.data.zone : (n) => !n.data.zone || n.data.zone === name)
    },
    [settle],
  )
  const renameFrame = useCallback(
    (name: string, to: string) => {
      if (framesRef.current.some((f) => f.name === to)) return false
      setSaved((fs) => fs.map((f) => (f.name === name ? { ...f, name: to } : f)))
      setNodes((ns) => ns.map((n) => (n.data.zone === name ? { ...n, data: { ...n.data, zone: to } } : n)))
      return true
    },
    [setNodes],
  )
  const removeFrame = useCallback(
    (name: string) => {
      setSaved((fs) => fs.filter((f) => f.name !== name))
      setNodes((ns) => ns.map((n) => (n.data.zone === name ? { ...n, data: { ...n.data, zone: undefined } } : n)))
    },
    [setNodes],
  )

  // parallel links between the same two ports are drawn in separate lanes
  const drawn = useMemo(() => {
    const groups = new Map<string, string[]>()
    for (const e of edges) {
      const key = `${e.source}|${e.sourceHandle}|${e.target}|${e.targetHandle}`
      groups.set(key, [...(groups.get(key) ?? []), e.id])
    }
    const lane = new Map<string, number>()
    for (const ids of groups.values()) ids.forEach((id, k) => lane.set(id, k - (ids.length - 1) / 2))
    // links that meet at one port carry their labels nearer their other end, where they are apart
    const count = (key: string, into: Map<string, number>) => into.set(key, (into.get(key) ?? 0) + 1)
    const atTarget = new Map<string, number>()
    const atSource = new Map<string, number>()
    for (const e of edges) {
      count(`${e.target}|${e.targetHandle}`, atTarget)
      count(`${e.source}|${e.sourceHandle}`, atSource)
    }
    // a link between two zones runs underground: a stub at each end, and the whole of it only while one of its ends is selected
    const zones = new Map<string, string>(JSON.parse(zoneKey) as [string, string][])
    const chosen = new Set<string>(JSON.parse(selectedKey) as string[])
    const stubsOut = new Map<string, number>()
    const stubsIn = new Map<string, number>()
    const next = (key: string, into: Map<string, number>) => {
      const k = into.get(key) ?? 0
      into.set(key, k + 1)
      return k
    }
    return edges.map((e) => {
      const from = zones.get(e.source) ?? ''
      const to = zones.get(e.target) ?? ''
      const open = chosen.has(e.source) || chosen.has(e.target)
      const folded =
        from !== to
          ? { from: from || NO_ZONE, to: to || NO_ZONE, open, out: open ? 0 : next(`${e.source}|${e.sourceHandle}`, stubsOut), in: open ? 0 : next(`${e.target}|${e.targetHandle}`, stubsIn) }
          : undefined
      const sharesTarget = (atTarget.get(`${e.target}|${e.targetHandle}`) ?? 0) > 1
      const sharesSource = (atSource.get(`${e.source}|${e.sourceHandle}`) ?? 0) > 1
      const labelAt = sharesTarget === sharesSource ? 0.5 : sharesTarget ? 0.28 : 0.72
      return { ...e, markerEnd: ARROW, data: { lane: lane.get(e.id) ?? 0, labelAt, folded } }
    })
  }, [edges, zoneKey, selectedKey])

  // ---------------------------------------------------------------- whole-line actions

  const show = useCallback(
    (next: { nodes: FNode[]; edges: FEdge[]; frames?: SavedFrame[] }) => {
      setSaved(named(next.frames ?? [], next.nodes))
      setNodes(next.nodes)
      setEdges(next.edges)
      setSolved(null)
      fitPending.current = true
    },
    [setEdges, setNodes],
  )

  const loadExample = useCallback(
    async (id: string) => {
      show(fromLayout(await getJson<Layout>(`/api/examples/${id}`), pack))
    },
    [pack, show],
  )

  useEffect(() => {
    getJson<string[]>('/api/examples').then(setExamples).catch(() => setExamples([]))
    // ?example=soft_drink&solve=1 opens an example, solved
    const params = new URLSearchParams(location.search)
    const example = params.get('example')
    if (example) {
      loadExample(example)
        .then(() => params.get('solve') && setTimeout(() => solveRef.current(), 150))
        .catch(() => {})
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const tidy = () => {
    const laid = arrange(nodes, edges, pack, frames.filter((f) => f.empty))
    setNodes(laid.nodes)
    // a frame with facilities fits them again; an empty one keeps its size, where it has been put
    setSaved(frames.map((f) => ({ name: f.name, rect: around(laid.nodes, f.name) ?? { x: f.x, y: f.y, width: f.width, height: f.height, ...laid.frames.get(f.name) } })))
    setTimeout(() => flow.fitView({ padding: '6%', duration: 200, maxZoom: 1 }), 60)
  }

  const anySelected = nodes.some((n) => n.selected) || edges.some((e) => e.selected)
  const removeSelected = () => void flow.deleteElements({ nodes: nodes.filter((n) => n.selected), edges: edges.filter((e) => e.selected) })

  const exportFile = () => {
    const blob = new Blob([JSON.stringify(withPositions(layout, nodes, frames), null, 1)], { type: 'application/json' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = 'layout.json'
    a.click()
    URL.revokeObjectURL(a.href)
  }

  const importFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    try {
      const parsed = JSON.parse(await file.text()) as Layout
      if (!Array.isArray(parsed.nodes) || !Array.isArray(parsed.links)) throw new Error('not a layout')
      show(fromLayout(parsed, pack))
    } catch {
      setSolved({ signature, problems: ['这个文件不是产线文件（需要有 nodes 和 links）。'] })
    }
  }

  const focus = useCallback(
    (id: string) => {
      setNodes((ns) => ns.map((n) => (n.selected !== (n.id === id) ? { ...n, selected: n.id === id } : n)))
      flow.fitView({ nodes: [{ id }], duration: 300, maxZoom: 1.1, padding: '35%' })
    },
    [flow, setNodes],
  )

  return (
    <div className="app">
      <header className="toolbar">
        <h1>集成工业产线</h1>
        <button className="primary" onClick={solve} disabled={busy}>
          {busy ? '求解中…' : '求解'}
        </button>
        <label className="check">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
          改动后自动求解
        </label>
        <label className="check" title="在每条线的流量下面写出 offer（上游最多能送）和 accept（下游最多能收）">
          <input type="checkbox" checked={debug} onChange={(e) => setDebug(e.target.checked)} />
          offer / accept
        </label>
        <span className="gap" />
        <select
          value=""
          onChange={(e) => {
            const id = e.target.value
            if (id && (nodes.length === 0 || confirm('载入示例会替换当前画布，继续吗？'))) void loadExample(id)
          }}
        >
          <option value="">载入示例…</option>
          {examples.map((id) => (
            <option key={id} value={id}>
              {EXAMPLE_NAME[id] ?? id}
            </option>
          ))}
        </select>
        <button onClick={tidy} disabled={nodes.length === 0}>
          自动排列
        </button>
        <button onClick={() => fileInput.current?.click()}>导入</button>
        <button onClick={exportFile} disabled={nodes.length === 0}>
          导出
        </button>
        <button onClick={removeSelected} disabled={!anySelected} title="删除选中的设施和连线（也可以按 Delete 或 Backspace）">
          删除所选
        </button>
        <button onClick={() => nodes.length > 0 && confirm('清空画布？') && show({ nodes: [], edges: [] })} disabled={nodes.length === 0}>
          清空
        </button>
        <input ref={fileInput} type="file" accept="application/json,.json" hidden onChange={importFile} />
      </header>

      <Palette onAdd={addNode} />

      <main className="canvas" onDrop={onDrop} onDragOver={onDragOver}>
        <ActionsContext.Provider value={actions}>
          <ResultsContext.Provider value={results}>
            <ReactFlow
              nodes={nodes}
              edges={drawn}
              nodeTypes={nodeTypes}
              edgeTypes={edgeTypes}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={onConnect}
              onNodeDragStop={onNodeDragStop}
              isValidConnection={isValidConnection}
              connectionRadius={28}
              deleteKeyCode={['Backspace', 'Delete']}
              forceColorMode="light"
              minZoom={0.04}
              fitView={nodes.length > 0}
              fitViewOptions={{ padding: '6%', maxZoom: 1 }}
            >
              <Background variant={BackgroundVariant.Lines} gap={24} color="rgb(0 0 0 / 13%)" />
              <Controls showInteractive={false} />
              <ViewportPortal>
                {frames.map((f) => (
                  <FrameBox key={f.name} frame={f} onMove={moveFrame} onResize={resizeFrame} onDone={doneFrame} onRename={renameFrame} onRemove={removeFrame} />
                ))}
              </ViewportPortal>
            </ReactFlow>
          </ResultsContext.Provider>
        </ActionsContext.Provider>
        {nodes.length === 0 && frames.length === 0 && <div className="empty">从左边拖一个设施到这里，或在右上角载入示例</div>}
      </main>

      <ResultPanel report={current?.report} shown={shown} which={which} onWhich={setWhich} problems={problems} stale={solved !== null && current === null} busy={busy} onFocus={focus} label={label} />
    </div>
  )
}
