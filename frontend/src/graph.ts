// The editor's nodes and edges, and their translation to and from the layout format.

import type { Edge, Node } from '@xyflow/react'
import { layered, type Box } from './layers'
import type { PackIndex } from './pack'
import type { Layout, LayoutLink, LayoutNode, NodeKind } from './types'

export type FacilityData = {
  kind: NodeKind
  /** machine: pack machine id and the recipe it runs */
  machine?: string
  recipe?: string
  speed?: number
  /** depot_out: the item it hands out; unset until the user picks one, never filled in for them */
  item?: string
  /** limiter: units per minute */
  rate?: number
  /** the frame it is drawn in (`zones` in the layout file); changes nothing about the line itself */
  zone?: string
}

export type FNode = Node<FacilityData, 'facility'>
/**
 * `lane`: sideways shift, so that parallel belts between the same two ports do not overlap.
 * `labelAt`: how far along the link its label sits (0 source, 1 target), so that the labels of
 * links meeting at one port do not pile up there.
 * `folded`: the link runs between two zones, underground: a stub at each end naming the zone at
 * the other end, or, while `open`, the whole link dashed. `out` and `in` count the stubs already
 * at that port, so their names stack.
 */
export type FEdge = Edge<{ lane?: number; labelAt?: number; folded?: { from: string; to: string; open: boolean; out: number; in: number } }, 'flow'>

// A machine has one handle per recipe item; everything else has plain "in" / "out".
export const inHandle = (item?: string) => (item ? `in:${item}` : 'in')
export const outHandle = (item?: string) => (item ? `out:${item}` : 'out')
export const handleItem = (handle: string | null | undefined) =>
  handle && handle.includes(':') ? handle.slice(handle.indexOf(':') + 1) : undefined

/** The item an edge is known to carry from the handles it is plugged into. */
export function edgeItem(edge: { sourceHandle?: string | null; targetHandle?: string | null }): string | undefined {
  return handleItem(edge.sourceHandle) ?? handleItem(edge.targetHandle)
}

export function toLayout(game: string, nodes: FNode[], edges: FEdge[]): Layout {
  const out: LayoutNode[] = nodes.map((n) => {
    const d = n.data
    switch (d.kind) {
      case 'machine':
        return { id: n.id, type: 'machine', recipe: d.recipe ?? '', ...(d.speed && d.speed !== 1 ? { speed: d.speed } : {}) }
      case 'depot_out':
        return { id: n.id, type: 'depot_out', item: d.item ?? '' }
      case 'limiter':
        return { id: n.id, type: 'limiter', rate: d.rate ?? 30 }
      default:
        return { id: n.id, type: d.kind }
    }
  })
  const links: LayoutLink[] = edges.map((e) => {
    const item = edgeItem(e)
    return { id: e.id, source: e.source, target: e.target, ...(item ? { item } : {}) }
  })
  return { game, nodes: out, links }
}

type Rect = { x: number; y: number; width: number; height: number }

/** The layout with what only the editor uses: where each node is, which frame it is in, and each frame's rectangle. */
export function withPositions(layout: Layout, nodes: FNode[], frames: ({ name: string } & Rect)[] = []): Layout {
  const positions = Object.fromEntries(nodes.map((n) => [n.id, { x: Math.round(n.position.x), y: Math.round(n.position.y) }]))
  const zones = Object.fromEntries(nodes.flatMap((n) => (n.data.zone ? [[n.id, n.data.zone]] : [])))
  const rects = Object.fromEntries(frames.map((f) => [f.name, { x: Math.round(f.x), y: Math.round(f.y), width: Math.round(f.width), height: Math.round(f.height) }]))
  return { ...layout, positions, ...(Object.keys(zones).length > 0 ? { zones } : {}), ...(frames.length > 0 ? { frames: rects } : {}) }
}

/** What each link carries, worked out the way the compiler does it (game/src/ark_game/compile.py). */
function inferItems(layout: Layout, pack: PackIndex): (string | undefined)[] {
  const node = new Map(layout.nodes.map((n) => [n.id, n]))
  const items = layout.links.map((l) => l.item)
  const made = (id: string) => pack.recipes.get(node.get(id)?.recipe ?? '')?.outputs.map((q) => q.item) ?? []
  const used = (id: string) => pack.recipes.get(node.get(id)?.recipe ?? '')?.inputs.map((q) => q.item) ?? []
  for (let changed = true; changed; ) {
    changed = false
    layout.links.forEach((link, k) => {
      if (items[k]) return
      const src = node.get(link.source)
      const dst = node.get(link.target)
      let found: string | undefined
      if (src?.type === 'depot_out') found = src.item
      else if (src?.type === 'machine') {
        const out = made(src.id)
        if (out.length === 1) found = out[0]
        else if (dst?.type === 'machine') {
          const wanted = out.filter((i) => used(dst.id).includes(i))
          if (wanted.length === 1) found = wanted[0]
        }
      } else if (src) {
        const arriving = new Set(layout.links.map((l, j) => (l.target === src.id ? items[j] : undefined)).filter(Boolean))
        if (arriving.size === 1) found = [...arriving][0]
      }
      if (found) {
        items[k] = found
        changed = true
      }
    })
  }
  return items
}

/** A frame as kept: without a rectangle it is drawn around its facilities, until they have been measured. */
export type SavedFrame = { name: string; rect?: Rect }

export function fromLayout(layout: Layout, pack: PackIndex): { nodes: FNode[]; edges: FEdge[]; frames: SavedFrame[] } {
  const nodes: FNode[] = layout.nodes.map((n) => {
    const data: FacilityData =
      n.type === 'machine'
        ? { kind: 'machine', recipe: n.recipe, machine: pack.recipes.get(n.recipe ?? '')?.machine, speed: n.speed ?? 1 }
        : n.type === 'depot_out'
          ? { kind: 'depot_out', item: n.item }
          : n.type === 'limiter'
            ? { kind: 'limiter', rate: n.rate ?? 30 }
            : { kind: n.type }
    const zone = layout.zones?.[n.id]
    return { id: n.id, type: 'facility', position: layout.positions?.[n.id] ?? { x: 0, y: 0 }, data: zone ? { ...data, zone } : data }
  })
  const kind = new Map(layout.nodes.map((n) => [n.id, n.type]))
  const items = inferItems(layout, pack)
  const edges: FEdge[] = layout.links.map((l, k) => ({
    id: l.id ?? `l${k}`,
    type: 'flow',
    source: l.source,
    target: l.target,
    sourceHandle: outHandle(kind.get(l.source) === 'machine' ? items[k] : undefined),
    targetHandle: inHandle(kind.get(l.target) === 'machine' ? items[k] : undefined),
  }))
  const placed = layout.positions ? nodes : arrange(nodes, edges, pack).nodes
  const x = new Map(placed.map((n) => [n.id, n.position.x]))
  const names = [...new Set([...Object.values(layout.zones ?? {}), ...Object.keys(layout.frames ?? {})])]
  return { nodes: placed, edges: assignSlots((id) => kind.get(id), edges, (id) => x.get(id) ?? 0), frames: names.map((name) => ({ name, rect: layout.positions ? layout.frames?.[name] : undefined })) }
}

// A splitter has three outlets and a converger three inlets, each drawn as its own port: out-1..3, in-1..3.
export const SLOTS = [1, 2, 3]
export const slotHandle = (side: 'in' | 'out', k: number) => `${side}-${k}`

/** Gives every link at a splitter outlet or converger inlet a port of its own; links that already have one keep it. */
export function assignSlots(kindOf: (id: string) => NodeKind | undefined, edges: FEdge[], xOf?: (id: string) => number): FEdge[] {
  const used = new Map<string, Set<string>>()
  const slotted = (e: FEdge, side: 'in' | 'out') => {
    const node = side === 'out' ? e.source : e.target
    const handle = side === 'out' ? e.sourceHandle : e.targetHandle
    return kindOf(node) === (side === 'out' ? 'splitter' : 'converger') ? { key: `${node}|${side}`, handle } : undefined
  }
  const keeps = (e: FEdge, side: 'in' | 'out') => {
    const s = slotted(e, side)
    if (!s || !s.handle || !SLOTS.some((k) => slotHandle(side, k) === s.handle)) return false
    const taken = used.get(s.key) ?? new Set<string>()
    if (taken.has(s.handle)) return false
    used.set(s.key, taken.add(s.handle))
    return true
  }
  const kept = edges.map((e) => ({ out: keeps(e, 'out'), in: keeps(e, 'in') }))
  const place = (e: FEdge, side: 'in' | 'out') => {
    const s = slotted(e, side)
    if (!s) return undefined
    const taken = used.get(s.key) ?? new Set<string>()
    const free = SLOTS.map((k) => slotHandle(side, k)).find((h) => !taken.has(h)) ?? slotHandle(side, 3)
    used.set(s.key, taken.add(free))
    return free
  }
  // hand out ports left to right in the order of the nodes at the links' other ends, so links do not cross
  const byX = (other: (e: FEdge) => string) =>
    edges.map((_, k) => k).sort((a, b) => (xOf?.(other(edges[a])) ?? 0) - (xOf?.(other(edges[b])) ?? 0) || a - b)
  const out = edges.map((e) => e.sourceHandle)
  const into = edges.map((e) => e.targetHandle)
  for (const k of byX((e) => e.target)) if (!kept[k].out) out[k] = place(edges[k], 'out') ?? out[k]
  for (const k of byX((e) => e.source)) if (!kept[k].in) into[k] = place(edges[k], 'in') ?? into[k]
  return edges.map((e, k) => ({ ...e, sourceHandle: out[k], targetHandle: into[k] }))
}

function sizeOf(n: FNode, pack: PackIndex): { width: number; height: number } {
  if (n.measured?.width && n.measured.height) return { width: n.measured.width, height: n.measured.height }
  if (n.data.kind === 'depot_out') return { width: 200, height: 80 }
  if (n.data.kind !== 'machine') return { width: 84, height: 44 }
  const r = pack.recipes.get(n.data.recipe ?? '')
  return { width: 130 + 84 * ((r?.inputs.length ?? 0) + (r?.outputs.length ?? 0)), height: 104 }
}

/** Room a zone's frame keeps around its nodes: its name sits in the top strip, the stubs of folded links above and below the nodes. */
export const ZONE_FRAME = { side: 22, top: 74, bottom: 42 }

type Spot = { x: number; y: number }
type Placed = { at: Map<string, Spot>; width: number; height: number }

/**
 * Lays out one group of nodes. Parts of it that are not linked to each other are each laid out
 * alone and then set side by side in shelves, so that twenty copies of the same chain make a
 * block and not one very long row.
 */
function block(boxes: Box[], links: { source: string; target: string }[]): Placed {
  // the linked parts, in the order their first node appears
  const part = new Map(boxes.map((b) => [b.id, b.id]))
  const root = (id: string): string => {
    let r = id
    while (part.get(r) !== r) r = part.get(r)!
    part.set(id, r)
    return r
  }
  const mine = links.filter((l) => part.has(l.source) && part.has(l.target))
  for (const l of mine) part.set(root(l.source), root(l.target))
  const parts = new Map<string, Box[]>()
  for (const b of boxes) parts.set(root(b.id), [...(parts.get(root(b.id)) ?? []), b])

  const laid = [...parts.values()].map((members) => {
    const ids = new Set(members.map((b) => b.id))
    const at = layered(members, mine.filter((l) => ids.has(l.source)), 40, 84)
    const left = Math.min(...members.map((b) => at.get(b.id)!.x))
    const top = Math.min(...members.map((b) => at.get(b.id)!.y))
    for (const p of at.values()) {
      p.x -= left
      p.y -= top
    }
    return { at, width: Math.max(...members.map((b) => at.get(b.id)!.x + b.width)), height: Math.max(...members.map((b) => at.get(b.id)!.y + b.height)) }
  })
  if (laid.length === 1) return laid[0]
  const corners = shelves(laid, 70, 110)
  const at = new Map<string, Spot>()
  laid.forEach((p, k) => p.at.forEach((spot, id) => at.set(id, { x: corners.at[k].x + spot.x, y: corners.at[k].y + spot.y })))
  return { at, width: corners.width, height: corners.height }
}

/** Sets boxes side by side in shelves, in the order given: about 16:10 overall, and never narrower than the widest box. */
function shelves(sizes: { width: number; height: number }[], gapX: number, gapY: number): { at: Spot[]; width: number; height: number } {
  const area = sizes.reduce((sum, p) => sum + (p.width + gapX) * (p.height + gapY), 0)
  const limit = Math.max(Math.sqrt(area * 1.6), ...sizes.map((p) => p.width))
  const at: Spot[] = []
  let x = 0
  let y = 0
  let shelf = 0
  let width = 0
  for (const p of sizes) {
    if (x > 0 && x + p.width > limit) {
      x = 0
      y += shelf + gapY
      shelf = 0
    }
    at.push({ x, y })
    width = Math.max(width, x + p.width)
    shelf = Math.max(shelf, p.height)
    x += p.width + gapX
  }
  return { at, width, height: y + shelf }
}

/**
 * Rows from top to bottom, no link inside a row (see layers.ts). With zones, each zone is laid
 * out by itself from the links inside it. The zones are then set out in shelves, those that feed
 * others first: the links between zones are not drawn, so a zone need not sit above what it feeds.
 * `frames` says where each frame's corner has been put, for the frames that have nothing in them.
 */
export function arrange(nodes: FNode[], edges: FEdge[], pack: PackIndex, empty: ({ name: string } & Rect)[] = []): { nodes: FNode[]; frames: Map<string, Spot> } {
  const boxes = nodes.map((n) => ({ id: n.id, ...sizeOf(n, pack) }))
  const zoneOf = new Map(nodes.map((n) => [n.id, n.data.zone ?? '']))
  const names = [...new Set(zoneOf.values())]
  if (names.every((name) => name === '') && empty.length === 0) {
    const { at } = block(boxes, edges)
    return { nodes: nodes.map((n) => ({ ...n, position: { x: at.get(n.id)!.x + 20, y: at.get(n.id)!.y + 20 } })), frames: new Map() }
  }
  const inside = new Map<string, Placed>()
  const zoneBoxes = names.map((name) => {
    const placed = block(boxes.filter((b) => zoneOf.get(b.id) === name), edges.filter((e) => zoneOf.get(e.source) === name && zoneOf.get(e.target) === name))
    inside.set(name, placed)
    return { id: name, width: placed.width + ZONE_FRAME.side * 2, height: placed.height + ZONE_FRAME.top + ZONE_FRAME.bottom }
  })
  const rank = layered(zoneBoxes, edges.map((e) => ({ source: zoneOf.get(e.source)!, target: zoneOf.get(e.target)! })))
  zoneBoxes.sort((a, b) => rank.get(a.id)!.y - rank.get(b.id)!.y || rank.get(a.id)!.x - rank.get(b.id)!.x)
  // frames with nothing in them keep their size and come last
  for (const f of empty) if (!inside.has(f.name)) zoneBoxes.push({ id: f.name, width: f.width, height: f.height })
  const corners = shelves(zoneBoxes, 90, 110)
  const zoneAt = new Map(zoneBoxes.map((z, k) => [z.id, corners.at[k]]))
  return {
    nodes: nodes.map((n) => {
      const zone = zoneOf.get(n.id)!
      const corner = zoneAt.get(zone)!
      const local = inside.get(zone)!.at.get(n.id)!
      return { ...n, position: { x: corner.x + ZONE_FRAME.side + local.x, y: corner.y + ZONE_FRAME.top + local.y } }
    }),
    frames: zoneAt,
  }
}

/** n1, n2, ...: the first id of that form not in use and never handed out before. */
export function makeIds(prefix: string) {
  let last = 0
  return (taken: Iterable<string>): string => {
    for (const id of taken) {
      const m = new RegExp(`^${prefix}(\\d+)$`).exec(id)
      if (m) last = Math.max(last, Number(m[1]))
    }
    last += 1
    return `${prefix}${last}`
  }
}
