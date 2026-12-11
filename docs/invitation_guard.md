# Invitation abuse controls

The authenticated invitation route consumes a quota per verified owner account,
shared across all owned families. It counts successful, duplicate, malformed-phone
and unregistered-phone requests once ownership has been checked. Limits are 10
per fixed UTC hour and 30 per UTC day; boundary bursts are possible. No phone
number or lookup outcome is stored in the quota record. One record per owner
uses an atomic PostgreSQL upsert with the unique user key.

Successful responses remain {"id": membership_id}. Expected validation failures
return {"id": null, "error": "invite_unavailable", "message": "..."}.
Quota failures return error "invite_rate_limited". Clients MUST inspect id/error,
not merely the JSON-RPC HTTP status. Returning expected errors as data preserves
the attempt in the request transaction; the invitation itself uses a savepoint.
Unexpected errors still propagate and roll back. This is not an OTP limiter,
an IP limiter, or a replacement for reverse-proxy abuse controls. Registered
and unregistered accounts remain distinguishable through successful invitations
as required by the feature, so enumeration is reduced, not eliminated.

The trusted private _invite helper remains unchanged for internal callers.
There are no public model permissions on the quota; system administrators have
read-only access. Concurrency and HTTP transaction behavior require real Odoo tests.
