# Family alerts and activity

The native Odoo scheduled action runs every 15 minutes, with up to 100 eligible
grants per invocation (never-checked first, then oldest checks). Larger
installations can experience delayed alerts; this is not a real-time guarantee.
An active, verified owner/member pair and approved merchant are required.
Revoked, archived and suspended permissions are not notified. No new messaging
service, financial ledger, or checkout permission is introduced.

- Expiring: within 72 hours, at most once for the recorded end date.
- Expired: within seven days after expiry, at most once for the recorded end date.
  Older historical grants are intentionally not backfilled.
- Low cap: at least 80% of the individual cumulative spending cap, using existing
  reserved and posted net commitments. One notification per observed low-cap
  episode, rearmed after a subsequent scan below the threshold.
- Individual daily, weekly and monthly caps are checked separately. Each UTC
  calendar window has its own marker; a newly low period generates a generic
  notification, grouping simultaneous periods into one message.
- A second native cron scans up to 100 enabled shared budgets every 15 minutes.
  Shared total and periodic warnings go only to the verified family owner.
  Mixed-currency histories are skipped. No financial data is included in mail.
- Native mail delivery depends on Odoo configuration. Generic notification text
  contains no monetary amount. No SMS or WhatsApp integration is added.
- Expiry still blocks checkout at the exact validity boundary, independently of cron.

Activity: POST JSON-RPC /family/v1/activity with family_id and optional before_id.
Page size 50. The owner can read all membership lifecycle events. A verified
member (including a former member) can read only events for their own membership.
Other accounts cannot access the family audit. This endpoint does not expose
merchant purchases or grant audit data and does not create a new audit table.
