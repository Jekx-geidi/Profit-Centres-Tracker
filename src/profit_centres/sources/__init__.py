"""Read-only source adapters, one module per source system.

No adapter writes to its source. Adapters that are blocked on access or
approval raise SourceBlocked with the reason, instead of guessing.
"""


class SourceBlocked(RuntimeError):
    """The source cannot be read yet. The message names the blocker."""
