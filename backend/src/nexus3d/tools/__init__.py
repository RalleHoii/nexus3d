"""Diagnosis tool registry.

An explicit allowlist of typed, read-only tools. Every call is validated,
scoped, budgeted, redacted and audited here. Live data comes only through the
read-only ``SourceGateway``; this package never imports connectors.
"""
