const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })

export const formatMoney = (n: number) => money.format(n)

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function parseFlags(raw: string): string[] {
  try {
    const v: unknown = JSON.parse(raw)
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []
  } catch {
    return []
  }
}

const FLAG_LABELS: Record<string, string> = {
  above_auto_limit: 'Above auto-approval limit',
  frequent_refunds: 'Frequent recent refunds',
  agent_request: 'Requested by an AI agent (MCP)',
}
export const flagLabel = (f: string) => FLAG_LABELS[f] ?? f.replace(/_/g, ' ')

export const titleCase = (s: string) => s.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())
