// Labels shared by the client screens (Billing › Assignments and POs, the client page).
import type { PartyType } from '../api/types'

export const PARTY_TYPES: Record<PartyType, string> = {
  client: 'Client',
  prime_vendor: 'Prime vendor',
  sub_vendor: 'Sub-vendor',
  end_client_reference: 'End client (reference)',
}
