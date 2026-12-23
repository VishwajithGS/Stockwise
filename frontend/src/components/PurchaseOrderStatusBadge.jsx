import { PO_STATUSES } from '../lib/purchaseOrders'
import { Badge } from './ui'

export default function PurchaseOrderStatusBadge({ status }) {
  const s = PO_STATUSES[status]
  return <Badge tone={s?.tone}>{s?.label ?? status}</Badge>
}
