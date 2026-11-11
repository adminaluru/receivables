"""The platform admin web sign-in and pages (P7-06a, D-26).

    hosts.py      the platform answers only on PLATFORM_HOST, and the company app never does
    totp.py       authenticator codes: secrets encrypted with PLATFORM_TOTP_KEY, a code never used twice
    sessions.py   the hw_platform cookie and its server-side sessions (30 min idle, 12 h in all)
    audit.py      platform_audit: every sign-in, failed try, sign-out and action (add and read only)
    numbers.py    the ONLY way across companies: the database functions of migration 0035
    auth.py       sign-in (password AND code), and the dependencies every platform route uses
    companies.py  Add a company and the monthly AI limit (shared with the server scripts)

A platform request never turns on the "every company" mode (tenancy.mark_platform makes that an
error). It may be scoped to ONE company, for Add a company and the AI limit.
"""
