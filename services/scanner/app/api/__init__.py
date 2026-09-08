"""HTTP layer: routers, dependencies, error rendering, rate limiting.

Nothing in here contains strategy logic. A route validates input, calls one
service function and serialises the result; if a route starts making decisions
about candles, that logic belongs in :mod:`app.services` or the engine.
"""
