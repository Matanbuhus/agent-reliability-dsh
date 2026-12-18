"""agent-reliability: external memory, verification gates and integrity history.

The package is intentionally dependency-free (stdlib only) so it can be dropped
into any Python project or wrapped by a CLI, CI job or agent plugin.
"""

__version__ = "0.8.7"

from .gate import EditGate
from .integrity import IntegrityGuard
from .journal import ErrorJournal
from .redaction import redact_secrets

__all__ = ["ErrorJournal", "EditGate", "IntegrityGuard", "redact_secrets", "__version__"]
