"""Errors and issue types the ingestion layer reports through its interface.

They are plain Python exceptions so the ingestion module stays independent of
the web framework; only the API layer maps them onto HTTP status codes. That
keeps parsing testable without a running app.
"""
from __future__ import annotations

from typing import Any


class IngestIssue(Exception):
    """One thing wrong with one field of one row, or with the file as a whole.

    `field` is the canonical field name so the UI can point at the column the
    reviewer needs to fix instead of showing a wall of text. `blocking` is True
    for problems that stop the row from being auditable at all.

    `scope` says what the problem is about, and it is what keeps the preview
    honest:

    * "file" -- the file as a whole. A blocking file issue means nothing could
      be imported.
    * "row"  -- one candidate row that could not be imported. The row is
      dropped and the reason is reported against it. A row-scoped issue never
      makes a good file look broken.

    Mixing the two is what produced a preview that showed a usable invoice
    *and* announced "1 problem reading this file".
    """

    status = 422

    def __init__(
        self,
        code: str,
        message: str,
        field: str | None = None,
        row: int | None = None,
        blocking: bool = False,
        hints: list[str] | None = None,
        scope: str = "file",
    ):
        super().__init__(message)
        self.code, self.message, self.field, self.row = code, message, field, row
        self.blocking, self.hints = blocking, hints or []
        self.scope = scope

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "field": self.field,
            "row": self.row,
            "blocking": self.blocking,
            "scope": self.scope,
        }
        if self.hints:
            out["hints"] = self.hints
        return out


class UnsupportedFile(IngestIssue):
    status = 415

    def __init__(self, message: str):
        super().__init__("unsupported_file", message, blocking=True)


class UnreadableFile(IngestIssue):
    status = 422

    def __init__(self, message: str, hints: list[str] | None = None):
        super().__init__("unreadable_file", message, blocking=True, hints=hints)


class TooManyRows(IngestIssue):
    status = 413

    def __init__(self, message: str):
        super().__init__("too_many_rows", message, blocking=True)
