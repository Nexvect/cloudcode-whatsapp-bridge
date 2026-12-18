"""Reports module (Phase 9): read-only reports for managers and admins.

It owns no tables. Each report's query lives in the module that owns the data (messaging,
bulk, automation) and this module only checks permissions, works out the period and shapes the
answer.
"""
