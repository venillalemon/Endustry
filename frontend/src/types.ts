// Shapes of what the game API sends and takes. Mirrors game/src/ark_game/{pack,layout,report}.py.

export type Names = Record<string, string>

export interface Item {
  id: string
  name: Names
  kind: 'solid' | 'liquid' | 'gas'
  raw: boolean
  tier: number | null
  category: string | null
}

export interface Machine {
  id: string
  name: Names
  power_w: number
  kind: string
  ports: { belt_in: number; belt_out: number; pipe_in: number; pipe_out: number } | null
}

export interface ItemQty {
  item: string
  qty: number
}

export interface Recipe {
  id: string
  machine: string
  time_s: number
  inputs: ItemQty[]
  outputs: ItemQty[]
  power_out_w: number
  /** e.g. `needs_env`, `env:stable`, `provides_env:stable` */
  tags?: string[]
}

export interface Pack {
  id: string
  game: string
  version: string
  defaults: Record<string, number>
  transport: Record<string, number>
  items: Item[]
  machines: Machine[]
  recipes: Recipe[]
}

export type NodeKind = 'machine' | 'splitter' | 'converger' | 'depot_out' | 'depot_in' | 'limiter'

export interface LayoutNode {
  id: string
  type: NodeKind
  recipe?: string
  speed?: number
  item?: string
  rate?: number
}

export interface LayoutLink {
  id?: string
  source: string
  target: string
  item?: string
}

export interface Layout {
  game: string
  nodes: LayoutNode[]
  links: LayoutLink[]
  /** Where the editor drew each node. The solver ignores it. */
  positions?: Record<string, { x: number; y: number }>
  /** Which area of the drawing each node belongs to (node id → name). Display only: the solver ignores it. */
  zones?: Record<string, string>
  /** Each frame's rectangle. A frame named only in `zones` is drawn around its facilities. */
  frames?: Record<string, { x: number; y: number; width: number; height: number }>
}

export interface NodeReport {
  id: string
  type: NodeKind
  recipe: string | null
  machine: string | null
  rate: number
  utilization: number | null
  state: string | null
  starved_by: string[]
  blocked_by: string[]
}

export interface LinkReport {
  id: string
  source: string
  target: string
  item: string | null // null: nothing feeds this link
  flow: number
  cap: number
  offer: number
  accept: number
}

/** One steady state of the line. */
export interface StateReport {
  nodes: NodeReport[]
  links: LinkReport[]
  depot: Record<string, number>
  power: { base_w: number; demand_w: number; generated_w: number; ok: boolean }
}

/** The steady state with the most flow; `lower` is the one with the least, when they differ. */
export interface Report extends StateReport {
  game: string
  unique: boolean | null
  lower: StateReport | null
  warnings: string[]
}
