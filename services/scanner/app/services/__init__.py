"""Orchestration layer: the only place that combines database, providers and
the scan engine.

* :mod:`app.services.instrument_service` - instrument master and symbol identity
* :mod:`app.services.sync_service` - candle synchronisation
* :mod:`app.services.scan_service` - running and persisting scans
* :mod:`app.services.scheduler` - the optional daily trigger

Nothing here imports FastAPI request objects: a service takes a session and
plain values, so every one of them is callable from a test, a script or the
scheduler as easily as from a route.
"""
