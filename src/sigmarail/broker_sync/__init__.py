"""Brings the ``broker_*`` tables up to date from SnapTrade, in two steps (issue #1659).

``fetch`` reads SnapTrade and saves what it answered in one owner-only file; it needs no ClickHouse. ``load`` reads that
file and adds what the tables lack; it needs no SnapTrade key. Nothing here prints or logs an account's name, number,
id, symbol or amount, or the text of an exception, which can carry any of them.
"""
