# Lifecycle and purchase limits

Owner-only rename, suspend/resume and irreversible archive retain identity and financial history. Suspension revokes grants using the existing membership removal hook; resume requires an explicit new purchase grant. Archiving removes memberships and revokes grants but does not cancel already committed native sales or invoices.

Optional per-transaction maximum amount and maximum daily number of reserved/posted purchases are enforced through the existing family transaction lock and reserve service. Both values are replaced together; null disables each. Daily count is UTC; released reservations do not count, and posted credits do not restore count. Sale quote and POS preview reflect this policy. Runtime and concurrency tests remain required.
