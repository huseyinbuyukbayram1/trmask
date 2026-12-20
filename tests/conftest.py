from __future__ import annotations

from hypothesis import HealthCheck, settings

# Regex-heavy code has uneven timing on shared CI machines, so disable the per-example
# deadline instead of making the suite flaky.
settings.register_profile(
    "default",
    deadline=None,
    max_examples=200,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile("default")
