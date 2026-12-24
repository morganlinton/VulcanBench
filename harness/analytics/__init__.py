"""Trace analytics: ask questions of recorded agent runs.

``load`` turns run directories into runs and spans, ``signals`` computes what
needs no model, ``store`` puts both in SQLite, ``analyze`` sends the rest to a
model with a pre-written recipe, and ``agreement`` checks that model against
your own labels. User guide: docs/TRACE_ANALYTICS.md.
"""
