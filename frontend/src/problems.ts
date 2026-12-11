// The compiler reports problems as English sentences that start with the node or link they
// are about. This puts them into Chinese and finds what to highlight.

import { KIND_NAME, type PackIndex } from './pack'

export interface Problem {
  text: string
  node?: string
  link?: string
}

const PORT: Record<string, string> = { 'belt in': '传送带入口', 'belt out': '传送带出口', 'pipe in': '管道入口', 'pipe out': '管道出口' }
const KIND: Record<string, string> = KIND_NAME

export function explain(raw: string, pack: PackIndex, nodeLabel: (id: string) => string | undefined): Problem {
  const item = (id: string) => pack.itemName(id)
  let subject = ''
  let rest = raw
  let node: string | undefined
  let link: string | undefined

  const linkMatch = /^link (\S+): (.*)$/.exec(raw)
  const nodeMatch = /^(?:node )?([^:\s]+): (.*)$/.exec(raw)
  if (linkMatch) {
    link = linkMatch[1]
    rest = linkMatch[2]
    subject = `连线 ${link}：`
  } else if (nodeMatch && nodeLabel(nodeMatch[1]) !== undefined) {
    node = nodeMatch[1]
    rest = nodeMatch[2]
    subject = `${nodeLabel(node)}：`
  }

  const rules: [RegExp, (m: RegExpExecArray) => string][] = [
    [/^receives (\S+), which recipe \S+ does not use$/, (m) => `接入了配方不需要的「${item(m[1])}」`],
    [/^link carries (\S+), which recipe \S+ does not make$/, (m) => `连线要运「${item(m[1])}」，但配方不生产它`],
    [/^uses (\d+) (belt|pipe) (in|out) ports, \S+ has (\d+)$/, (m) => `接了 ${m[1]} 个${PORT[`${m[2]} ${m[3]}`]}，这台机器只有 ${m[4]} 个`],
    [
      /^a (\w+) takes at most (\d+) in and (\d+) out, has (\d+) in and (\d+) out$/,
      (m) => `${KIND[m[1]] ?? m[1]}最多 ${m[2]} 条入线、${m[3]} 条出线，现在是 ${m[4]} 入 ${m[5]} 出`,
    ],
    [
      /^carries several items \[(.*)\]; mixed belts are not supported$/,
      (m) => `同一条线上有多种物品（${m[1].replace(/'/g, '').split(', ').map(item).join('、')}），不支持混带`,
    ],
    [/^(\S+) is not a solid and cannot enter the depot$/, (m) => `「${item(m[1])}」是流体，不能存入仓库`],
    [/^hands out (\S+), but its link is marked (\S+)$/, (m) => `取出的是「${item(m[1])}」，连线却要运「${item(m[2])}」`],
    [/^cannot tell which item it carries, set `item`$/, () => '无法判断运的是什么物品，请在连线上指定'],
    [/^unknown recipe ?(\S*)$/, () => '还没有选择配方'],
    [/^unknown item ?(\S*)$/, () => '还没有选物品（现在是空）'],
  ]
  for (const [pattern, say] of rules) {
    const m = pattern.exec(rest)
    if (m) return { text: subject + say(m), node, link }
  }
  return { text: subject + rest, node, link }
}
