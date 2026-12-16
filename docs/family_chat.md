# Private family conversation pilot

Optional addon matjari_family_chat uses each existing family membership as
a native mail.thread. Only the verified owner and active verified member can
read or send through the scoped API. Pending, suspended, removed and archived
memberships are denied. The same membership can be reactivated with its
previous conversation history; no all-family group history is exposed.

POST JSON-RPC auth=user:
- /family/v1/chat/directory (before_id optional)
- /family/v1/chat/messages (membership_id, before_id optional)
- /family/v1/chat/send (membership_id, text, request_key)

The server derives identity from the session and reuses the family row lock
on send. Repeated request keys for identical text return the same native
message. No follower, Discuss membership or notification dispatch is granted
for this internal subtype. No spending or purchase permissions are changed.

Pilot only: text and polling, no attachments or push. Before production,
test native mail.message access outside the new endpoints, including
former authors, unrelated internal users and portal access, concurrent
revocation, identity changes and restoration of historical access.
Existing native authors may retain access outside these routes; revocation
of the new API is not a guarantee of all historical content revocation.
Never install before the Odoo runtime and security gates pass.
