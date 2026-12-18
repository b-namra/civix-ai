"""Server-side road evidence: trust rules, the risk table and replay.

* :mod:`app.evidence.trust` turns evidence into a status plus a confidence,
  with reasons. Pure functions, no database.
* :mod:`app.evidence.risk_table` loads ``road_stretch_risk`` from a file or a
  table. The app never runs a model; it only reads the numbers.
* :mod:`app.evidence.service` stores evidence and verdicts and feeds routing.
* :mod:`app.evidence.replay` plays timed events through the same rules.
"""
