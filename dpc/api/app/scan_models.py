"""Validated C01 scan and receiver payloads."""

import re
import unicodedata
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

class ScanInput(BaseModel):
    scan_id: str = Field(min_length=1, max_length=128)
    ticket_id: str = Field(min_length=1, max_length=128)
    ticket_code: str | None = Field(default=None, min_length=1, max_length=256)
    gate: str = Field(min_length=1, max_length=128)
    sector_id: str = Field(min_length=1, max_length=128)
    event_time: datetime

    @field_validator("scan_id", "ticket_id", "ticket_code", "gate", "sector_id")
    @classmethod
    def plain_text(cls, value: str | None) -> str | None:
        if value is not None and any(unicodedata.category(char) in ("Cc", "Cs") for char in value):
            raise ValueError("text fields must not contain control characters")
        return value

    @field_validator("scan_id")
    @classmethod
    def path_segment(cls, value: str) -> str:
        if "/" in value or value in (".", ".."):
            raise ValueError("scan_id must be one URI path segment")
        return value

    @field_validator("event_time", mode="before")
    @classmethod
    def event_time_must_be_text(cls, value: object) -> object:
        if not isinstance(value, str) or re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value
        ) is None:
            raise ValueError("event_time must be an RFC 3339 date-time string with timezone")
        return value


class TicketResult(BaseModel):
    ticket_id: str = Field(min_length=1, max_length=128)
    performance_id: str = Field(max_length=128)
    valid: bool

    @field_validator("ticket_id", "performance_id")
    @classmethod
    def plain_text(cls, value: str) -> str:
        if any(unicodedata.category(char) in ("Cc", "Cs") for char in value):
            raise ValueError("text fields must not contain control characters")
        return value


class AdmissionResult(BaseModel):
    scan_id: str = Field(min_length=1, max_length=128)
    ticket: TicketResult

    @field_validator("scan_id")
    @classmethod
    def plain_scan_id(cls, value: str) -> str:
        if any(unicodedata.category(char) in ("Cc", "Cs") for char in value):
            raise ValueError("scan_id must not contain control characters")
        return value
