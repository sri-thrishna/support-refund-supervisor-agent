export type Tone = 'neutral' | 'success' | 'warning' | 'danger' | 'info'

const OUTCOME_TONE: Record<string, Tone> = {
  refund_issued: 'success',
  replacement_issued: 'success',
  answered: 'info',
  logged: 'info',
  needs_info: 'warning',
  denied: 'danger',
  rejected_by_manager: 'danger',
  rejected: 'danger',
}
export const outcomeTone = (o: string | null): Tone => (o ? (OUTCOME_TONE[o] ?? 'neutral') : 'neutral')
