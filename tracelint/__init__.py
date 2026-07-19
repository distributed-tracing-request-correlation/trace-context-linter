"""tracelint — a static analyzer for dropped distributed-trace context.

Public entry points:

    from tracelint import config, engine
    report = engine.run(["src"], config.load())
"""

__version__ = "0.1.0"

__all__ = ["__version__"]
