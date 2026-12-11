# Mobile merchant catalog and native sale history

All routes use the authenticated verified account and existing merchant scope.
No duplicate catalog or order table. Only owners of active families can browse
their approved merchant scopes. /family/v1/commerce/catalog accepts the
existing family_id, scope_id, query, offset plus optional category_id (includes
descendants). Search by name, code or exact barcode. Product rows add code,
barcode, category_id/category and unit_id/unit. Prices and stock are deliberately
not exposed as universal merchant values. /family/v1/commerce/catalog/categories
accepts family_id, scope_id, optional parent_id and after_id (default 0).
Returns direct children represented in the authorized catalog, max 50 rows
and next_after_id. Roots use null parent_id.

 /family/v1/sale/history accepts family_id and optional before_id; owner sees
all native family sale orders, member only own, including historical removed
membership. Unrelated users denied. Existing buyer-only /sale/orders unchanged.
History returns the native order state, amount, currency, merchant and member;
not an account statement. Flutter rendering and HTTP session tests remain open.
