"""The policy layer: each company's billing rules as versioned data, enforced by code.

    fields.py    every policy field: type, default, the levels it may be set at, validation
    resolve.py   the rules in force for a scope on a date: platform default → company → party →
                 assignment (the most specific wins), with where each value came from

Phase 3 (invoices, POs, payments) reads every date, limit and amount through this package.
"""
