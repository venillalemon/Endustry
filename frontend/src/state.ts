import { createContext, useContext } from 'react'
import type { FacilityData } from './graph'
import type { LinkReport, NodeReport } from './types'

/** The last solve, looked up by id. Empty when the line has changed since. */
export interface Results {
  nodes: Map<string, NodeReport>
  links: Map<string, LinkReport>
  problemNodes: Set<string>
  problemLinks: Set<string>
  /** Write each link's offer and accept next to its flow. */
  debug: boolean
}

export const NO_RESULTS: Results = { nodes: new Map(), links: new Map(), problemNodes: new Set(), problemLinks: new Set(), debug: false }
export const ResultsContext = createContext<Results>(NO_RESULTS)
export const useResults = () => useContext(ResultsContext)

export interface Actions {
  /** Change a node's settings. Links to ports the new recipe does not have are removed. */
  update(id: string, patch: Partial<FacilityData>): void
  /** Select one link (a folded link is drawn in full while selected). */
  pick(link: string): void
}

export const ActionsContext = createContext<Actions>({ update: () => {}, pick: () => {} })
export const useActions = () => useContext(ActionsContext)
