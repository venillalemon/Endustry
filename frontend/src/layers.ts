// Layered placement: nodes in rows, top to bottom, with no link inside a row.
//
// A node's row is the length of the longest path that reaches it, so every link points to a lower
// row and machines at the same stage of parallel chains line up. A node nothing feeds (a pickup
// port, a pump) sits in the row just above what it feeds. A link that closes a loop is left out
// when the rows are counted, and so points upwards.

export interface Box {
  id: string
  width: number
  height: number
}

export function layered(
  boxes: Box[],
  links: { source: string; target: string }[],
  gapX = 40,
  gapY = 84,
): Map<string, { x: number; y: number }> {
  const n = boxes.length
  const index = new Map(boxes.map((b, k) => [b.id, k]))
  const out: number[][] = boxes.map(() => [])
  const seen = new Set<string>()
  for (const l of links) {
    const s = index.get(l.source)
    const t = index.get(l.target)
    if (s === undefined || t === undefined || s === t || seen.has(`${s}>${t}`)) continue
    seen.add(`${s}>${t}`)
    out[s].push(t)
  }
  const fed = boxes.map(() => false)
  out.forEach((ts) => ts.forEach((t) => (fed[t] = true)))

  // ---- drop the links that close a loop (depth-first, starting from the nodes nothing feeds)
  const down: number[][] = boxes.map(() => []) // the links that are kept
  const up: number[][] = boxes.map(() => [])
  const state = new Array<number>(n).fill(0) // 0 new, 1 on the current path, 2 done
  const found: number[] = [] // order of discovery: keeps each chain together
  const visit = (root: number) => {
    const stack: [number, number][] = [[root, 0]]
    state[root] = 1
    found.push(root)
    while (stack.length > 0) {
      const top = stack[stack.length - 1]
      const [v, k] = top
      if (k === out[v].length) {
        state[v] = 2
        stack.pop()
        continue
      }
      top[1] += 1
      const w = out[v][k]
      if (state[w] === 1) continue // closes a loop
      down[v].push(w)
      up[w].push(v)
      if (state[w] === 0) {
        state[w] = 1
        found.push(w)
        stack.push([w, 0])
      }
    }
  }
  for (let v = 0; v < n; v++) if (!fed[v] && state[v] === 0) visit(v)
  for (let v = 0; v < n; v++) if (state[v] === 0) visit(v)

  // ---- rows: longest path from the top
  const row = new Array<number>(n).fill(0)
  const waiting = up.map((u) => u.length)
  const ready = waiting.flatMap((w, v) => (w === 0 ? [v] : []))
  while (ready.length > 0) {
    const v = ready.pop()!
    for (const w of down[v]) {
      row[w] = Math.max(row[w], row[v] + 1)
      if (--waiting[w] === 0) ready.push(w)
    }
  }
  // what nothing feeds goes right above what it feeds
  for (let v = 0; v < n; v++) if (up[v].length === 0 && down[v].length > 0) row[v] = Math.min(...down[v].map((w) => row[w])) - 1

  const rows: number[][] = []
  for (const v of found) (rows[row[v]] ??= []).push(v)
  for (let r = 0; r < rows.length; r++) rows[r] ??= []
  const near = boxes.map((_, v) => [...down[v], ...up[v]])

  // ---- x, and with it the order inside each row: every node goes under (or over) what it is
  // linked to, as far as the spacing allows. Sweeping down looks at the rows above, sweeping up
  // at the rows below; the last sweeps look both ways and keep the order.
  const x = new Array<number>(n).fill(0) // centres
  const apart = (a: number, b: number) => (boxes[a].width + boxes[b].width) / 2 + gapX
  const settle = (members: number[], wanted: number[]) => {
    const left = [...wanted]
    for (let k = 1; k < members.length; k++) left[k] = Math.max(wanted[k], left[k - 1] + apart(members[k - 1], members[k]))
    const right = [...wanted]
    for (let k = members.length - 2; k >= 0; k--) right[k] = Math.min(wanted[k], right[k + 1] - apart(members[k], members[k + 1]))
    members.forEach((v, k) => (x[v] = (left[k] + right[k]) / 2))
  }
  const mean = (values: number[]) => values.reduce((a, b) => a + b, 0) / values.length
  for (const members of rows) settle(members, members.map(() => 0)) // packed, centred on 0
  const SWEEPS = 16
  const FINAL = 4
  for (let pass = 0; pass < SWEEPS + FINAL; pass++) {
    const final = pass >= SWEEPS
    const downwards = pass % 2 === 0
    const order = rows.map((_, r) => r)
    if (!downwards) order.reverse()
    for (const r of order) {
      const wanted = new Map(
        rows[r].map((v) => {
          const others = final ? near[v] : near[v].filter((w) => (downwards ? row[w] < r : row[w] > r))
          return [v, others.length > 0 ? mean(others.map((w) => x[w])) : x[v]]
        }),
      )
      if (!final) rows[r] = rows[r].map((v, k) => ({ v, k })).sort((a, b) => wanted.get(a.v)! - wanted.get(b.v)! || a.k - b.k).map((e) => e.v)
      settle(rows[r], rows[r].map((v) => wanted.get(v)!))
    }
  }

  // ---- y: one band per row, nodes centred in it
  const result = new Map<string, { x: number; y: number }>()
  const leftmost = Math.min(0, ...boxes.map((b, v) => x[v] - b.width / 2))
  let top = 20
  for (const members of rows) {
    const height = Math.max(0, ...members.map((v) => boxes[v].height))
    for (const v of members) {
      result.set(boxes[v].id, { x: Math.round(x[v] - boxes[v].width / 2 - leftmost + 20), y: Math.round(top + (height - boxes[v].height) / 2) })
    }
    top += height + gapY
  }
  return result
}
