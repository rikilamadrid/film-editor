"""Backend execution boundary for the canonical production representation."""

from dataclasses import dataclass
from typing import Protocol

ROUTES = (
    "structured-project", "application-scripting", "mcp", "timeline-interchange",
    "external-render", "manual", "unavailable",
)
ROLES = ("editor", "engine", "compositor", "import")
TECHNICAL_STATUS = (
    "researched", "implemented", "fake-connector-tested", "synthetic-tested",
    "render-validated", "native-tested", "production-proven",
)
STATUS = (*TECHNICAL_STATUS, "director-approved")


@dataclass(frozen=True)
class Unsupported:
    reason: str
    alternatives: tuple[str, ...] = ()


class Adapter(Protocol):
    def capabilities(self) -> dict:
        """Return the manifest including execution routes and available evidence."""

    def plan(self, element: dict) -> dict | Unsupported:
        """Translate one canonical element or state what prevents the operation."""

    def build(self, production: dict, **context) -> dict | Unsupported:
        """Execute a plan under backend ownership and return artifacts and observed state."""

    def verify(self, production: dict, actual: dict) -> dict:
        """Check project readback against the intended production."""
