import { createContext, useContext } from 'react'
import type { Item, Machine, NodeKind, Pack, Recipe } from './types'

/** The game pack with lookups by id. */
export class PackIndex {
  readonly items: Map<string, Item>
  readonly machines: Map<string, Machine>
  readonly recipes: Map<string, Recipe>

  constructor(readonly pack: Pack) {
    this.items = new Map(pack.items.map((x) => [x.id, x]))
    this.machines = new Map(pack.machines.map((x) => [x.id, x]))
    this.recipes = new Map(pack.recipes.map((x) => [x.id, x]))
  }

  itemName(id: string): string {
    return this.items.get(id)?.name.zh ?? id
  }

  machineName(id: string): string {
    return this.machines.get(id)?.name.zh ?? id
  }

  itemIcon(id: string): string {
    return `/icons/${this.pack.id}/items/${id}.webp`
  }
}

export const KIND_NAME: Record<Exclude<NodeKind, 'machine'>, string> = {
  depot_out: '取货口',
  depot_in: '存货口',
  splitter: '分流器',
  converger: '汇流器',
  limiter: '调节器',
}

export const PackContext = createContext<PackIndex | null>(null)

export function usePack(): PackIndex {
  const pack = useContext(PackContext)
  if (!pack) throw new Error('no game pack loaded')
  return pack
}

/** 12.5 -> "12.5", 30 -> "30", 7.4999 -> "7.5" */
export function fmt(v: number): string {
  return String(Math.round(v * 100) / 100)
}
