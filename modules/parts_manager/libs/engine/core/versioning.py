"""Draft-aware semantic versioning parser for Universal Slot Car Track Part Spec."""

from __future__ import annotations

from dataclasses import dataclass
from functools import total_ordering
import re
from typing import Optional

CURRENT_SCHEMA_VERSION = "2026-11-r1-draft.wip.1"

VERSION_REGEX = re.compile(
    r"^(\d{4}-(?:0[1-9]|1[0-2])-r\d+)(?:-draft\.(wip|alpha|beta|rc)(?:\.(\d+))?)?$"
)

_STAGE_ORDER = {
    "wip": 0,
    "alpha": 1,
    "beta": 2,
    "rc": 3,
    None: 4,  # Official release outranks all drafts of the same base revision
}


@total_ordering
@dataclass(frozen=True)
class SchemaVersion:
    """Parsed representation of YYYY-MM-r<REV>[-draft.<STAGE>[.<N>]]."""

    year: int
    month: int
    revision: int
    draft_stage: Optional[str] = None
    draft_iteration: Optional[int] = None

    def __post_init__(self) -> None:
        if not (1 <= self.month <= 12):
            raise ValueError(f"Invalid month: {self.month}")
        if self.revision < 1:
            raise ValueError(f"Revision must be >= 1, got {self.revision}")
        if self.draft_stage is not None and self.draft_stage not in ("wip", "alpha", "beta", "rc"):
            raise ValueError(f"Invalid draft stage: {self.draft_stage!r}")
        if self.draft_stage is None and self.draft_iteration is not None:
            raise ValueError("Official release version cannot specify a draft_iteration.")
        if self.draft_iteration is not None and self.draft_iteration < 0:
            raise ValueError(f"Draft iteration must be >= 0, got {self.draft_iteration}")

    @property
    def base_version(self) -> str:
        """Return parent revision tag YYYY-MM-r<REV>."""
        return f"{self.year:04d}-{self.month:02d}-r{self.revision}"

    @property
    def is_draft(self) -> bool:
        """True if this version is a draft, False for an official release."""
        return self.draft_stage is not None

    def _sort_key(self) -> tuple[int, int, int, int, int]:
        return (
            self.year,
            self.month,
            self.revision,
            _STAGE_ORDER[self.draft_stage],
            self.draft_iteration if self.draft_iteration is not None else -1,
        )

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, SchemaVersion):
            return NotImplemented
        return self._sort_key() < other._sort_key()

    def __str__(self) -> str:
        if self.draft_stage is None:
            return self.base_version
        if self.draft_iteration is None:
            return f"{self.base_version}-draft.{self.draft_stage}"
        return f"{self.base_version}-draft.{self.draft_stage}.{self.draft_iteration}"

    @classmethod
    def parse(cls, version_str: str) -> SchemaVersion:
        """Parse and validate a schema version string."""
        if not isinstance(version_str, str):
            raise ValueError(f"Schema version must be a string, got {type(version_str).__name__}")
        match = VERSION_REGEX.match(version_str.strip())
        if not match:
            raise ValueError(
                f"Invalid schema version {version_str!r}. "
                "Expected format: YYYY-MM-r<REV>[-draft.<wip|alpha|beta|rc>[.<N>]]"
            )
        base_str, stage, iteration_str = match.groups()
        year_str, month_str, rev_str = base_str.split("-")
        revision = int(rev_str[1:])
        iteration = int(iteration_str) if iteration_str is not None else None
        return cls(
            year=int(year_str),
            month=int(month_str),
            revision=revision,
            draft_stage=stage,
            draft_iteration=iteration,
        )
