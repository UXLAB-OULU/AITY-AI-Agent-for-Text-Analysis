"""Builds the input list of a comparison or synthesis response from the service's slots."""

from __future__ import annotations

from aity_web.models.api import ResultInputOut
from aity_web.services._inputs import InputSlot


def inputs_out(slots: list[InputSlot]) -> list[ResultInputOut]:
    """Every input in label order, missing ones included."""
    return [
        ResultInputOut.from_domain(
            s.label, s.analysis_id,
            s.input.analysis if s.input else None, s.input.document if s.input else None,
        )
        for s in slots
    ]
