import { request } from './client'
import type {
  ApprovalRecord,
  ApprovalStatus,
  AuthConfig,
  Customer,
  CustomerMemory,
  DecisionInput,
  Health,
  Principal,
  SupportResult,
} from './types'

export const supportApi = {
  health: (signal?: AbortSignal) => request<Health>('/health', { signal }),
  authConfig: () => request<AuthConfig>('/auth/config'),
  me: (signal?: AbortSignal) => request<Principal>('/me', { signal }),
  customers: (signal?: AbortSignal) => request<Customer[]>('/customers', { signal }),
  memory: (customerId: string, signal?: AbortSignal) =>
    request<CustomerMemory>(`/customers/${encodeURIComponent(customerId)}/memory`, { signal }),
  submit: (customerId: string, message: string) =>
    request<SupportResult>('/support/requests', { method: 'POST', body: { customer_id: customerId, message } }),
  status: (threadId: string, signal?: AbortSignal) =>
    request<SupportResult>(`/support/requests/${encodeURIComponent(threadId)}`, { signal }),
  approvals: (status: ApprovalStatus, signal?: AbortSignal) =>
    request<ApprovalRecord[]>(`/approvals?status=${status}`, { signal }),
  decide: (threadId: string, input: DecisionInput) =>
    request<SupportResult>(`/approvals/${encodeURIComponent(threadId)}/decision`, { method: 'POST', body: input }),
}
