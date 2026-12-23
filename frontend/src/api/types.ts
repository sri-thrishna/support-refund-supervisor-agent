export type RequestStatus = 'awaiting_approval' | 'completed'
export type ApprovalStatus = 'pending' | 'approved' | 'rejected'
export type Action = 'refund' | 'replacement'

export interface ApprovalRecord {
  thread_id: string
  customer_id: string
  action: Action
  order_id: string
  amount: number
  reason: string
  /** JSON-encoded string[] of risk flags, as stored by the backend. */
  flags: string
  status: ApprovalStatus
  decided_by: string | null
  note: string | null
  created_at: string
  decided_at: string | null
}

export interface SupportResult {
  thread_id: string
  status: RequestStatus
  intent: string | null
  order_id: string | null
  outcome: string | null
  response: string | null
  message?: string
  approval?: ApprovalRecord | null
}

export interface Customer {
  id: string
  name: string
  tier: string
}

export interface Order {
  id: string
  customer_id: string
  item: string
  amount: number
  status: string
  ordered_at: string
  delivered_at: string | null
  tracking: string
}

export interface Interaction {
  intent: string
  order_id: string | null
  summary: string
  outcome: string
  created_at: string
}

export interface CustomerMemory {
  customer: Customer & { email: string; notes: string }
  orders: Order[]
  history: Interaction[]
  refunds_last_90d: number
}

export interface Health {
  status: string
  llm: 'domo-ai' | 'offline-heuristics'
  model: string
}

/** The decider is taken from the signed-in user's token on the server, not sent by the client. */
export interface DecisionInput {
  approved: boolean
  note: string
}

/** Public SSO settings from GET /auth/config. */
export interface AuthConfig {
  issuer: string
  client_id: string
  scope: string
  audience: string
}

/** GET /me: who the API believes you are, and what you may do. */
export interface Principal {
  sub: string
  username: string
  name: string
  email: string
  roles: string[]
  can_handle_support: boolean
  can_approve: boolean
}
