# Purchase rules
Owner-only optional UTC schedule and native product.category allow/deny restriction.
The API replaces all three values together. Schedule null disables restriction;
otherwise keys are weekday strings (Monday=0), and values are one to eight
ordered nonoverlapping [start,end] intervals in minutes since midnight,
start inclusive/end exclusive. Overnight windows must be split at midnight.
Client must convert local schedules into UTC. Unlisted days are blocked.
Category mode all/allow/deny uses native descendants. The product rule and
category rule both apply; neither overrides a denial by the other.
Categories are dynamic, so native recategorization affects future purchases.
The authenticated owner can select categories represented by eligible merchant
products. Existing grants are unrestricted by these new rules by default.
All actual reservations enforce these checks under the existing family lock;
sale and POS previews use the same policy. No change to accounting or identity.
Runtime and concurrent checkout tests are required.
