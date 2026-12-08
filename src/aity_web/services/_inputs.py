"""Input analyses of comparisons and syntheses (ADR-010 §4.1, §4.2, §4.6): loading, submit
checks, the $inputs block for the prompt and the computed sustainability figures.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from aity_web.models.analysis_result import AnalysisResult
from aity_web.models.document import Document
from aity_web.models.sustainability import SustainabilityComparison, SustainabilitySum
from aity_web.repositories.base import NotFoundError, UnitOfWork

COMPARISON_LABELS: tuple[str, str] = ("A", "B")


def synthesis_labels(n: int) -> tuple[str, ...]:
    """Labels "1" to "n" of a synthesis' inputs."""
    return tuple(str(i) for i in range(1, n + 1))


def _join(labels: Sequence[str]) -> str:
    """'A', 'A and B', '1, 2 and 3'."""
    return labels[0] if len(labels) == 1 else f"{', '.join(labels[:-1])} and {labels[-1]}"


class InputNotOkError(ValueError):
    """An input analysis is partial or failed; only ok analyses can be inputs (422 input_not_ok)."""

    def __init__(self, labels: Sequence[str]) -> None:
        """Create the error naming the inputs by label."""
        self.labels = tuple(labels)
        noun = "input" if len(self.labels) == 1 else "inputs"
        verb = "is" if len(self.labels) == 1 else "are"
        super().__init__(f"Only ok analyses can be inputs; {noun} {_join(self.labels)} {verb} not ok.")


class DuplicateDocumentInputError(ValueError):
    """Two synthesis inputs are analyses of one document (422 duplicate_document_input)."""

    def __init__(self, labels: Sequence[str]) -> None:
        """Create the error naming the inputs that share a document."""
        self.labels = tuple(labels)
        super().__init__(
            "A synthesis takes at most one analysis per document; "
            f"inputs {_join(self.labels)} are analyses of the same document."
        )


class InputGoneError(NotFoundError):
    """An input analysis was deleted between submit and the start of the job."""


@dataclass(frozen=True, slots=True)
class Input:
    """One input analysis with its label and document."""

    label: str
    analysis: AnalysisResult
    document: Document

    @property
    def no_estimate(self) -> bool:
        """True when the input analysis has no energy estimate (it counts as 0)."""
        return self.analysis.sustainability.estimate_status == "unavailable"

    @property
    def energy_kwh(self) -> float:
        """Energy of the input analysis; 0.0 without an estimate."""
        return self.analysis.sustainability.energy_kwh or 0.0

    @property
    def co2e_kg(self) -> float:
        """CO2e of the input analysis; 0.0 without an estimate."""
        return self.analysis.sustainability.co2e_kg or 0.0


@dataclass(frozen=True, slots=True)
class InputSlot:
    """An input as shown: its label and id, and the loaded input unless it has gone."""

    label: str
    analysis_id: UUID
    input: Input | None  # None only after a raw SQL delete left a synthesis link behind


class InputIndex:
    """A session's analyses and documents, loaded once to resolve inputs by id."""

    def __init__(self, analyses: Sequence[AnalysisResult], documents: Sequence[Document]) -> None:
        """Index the rows by id."""
        self._analyses = {a.analysis_id: a for a in analyses}
        self._documents = {d.id: d for d in documents}

    @classmethod
    async def load(cls, uow: UnitOfWork, *, user_id: UUID, session_id: UUID) -> InputIndex:
        """Load the session's analyses and documents; NotFoundError for another user's session."""
        analyses = await uow.analyses.list_for_session(user_id=user_id, session_id=session_id)
        documents = await uow.documents.list_for_session(user_id=user_id, session_id=session_id)
        return cls(analyses, documents)

    def get(self, analysis_id: UUID, label: str) -> Input | None:
        """The input with this id, or None if it is not in the session."""
        analysis = self._analyses.get(analysis_id)
        if analysis is None:
            return None
        return Input(label, analysis, self._documents[analysis.document_id])

    def require(self, analysis_ids: Sequence[UUID], labels: Sequence[str]) -> list[Input]:
        """Every input in label order; NotFoundError if one is not in the session."""
        found = [self.get(aid, label) for aid, label in zip(analysis_ids, labels, strict=True)]
        if any(i is None for i in found):
            raise NotFoundError("an input analysis is not in this session")
        return [i for i in found if i is not None]

    def slots(self, analysis_ids: Sequence[UUID], labels: Sequence[str]) -> list[InputSlot]:
        """Every input in label order for display, gone ones included."""
        return [
            InputSlot(label, aid, self.get(aid, label))
            for aid, label in zip(analysis_ids, labels, strict=True)
        ]


async def load_inputs(
    uow: UnitOfWork,
    *,
    user_id: UUID,
    session_id: UUID,
    analysis_ids: Sequence[UUID],
    labels: Sequence[str],
) -> list[Input]:
    """Load the inputs in label order; NotFoundError for another user's session or an input
    that is not in the session.
    """
    index = await InputIndex.load(uow, user_id=user_id, session_id=session_id)
    return index.require(analysis_ids, labels)


# --- submit checks ---


def require_ok(inputs: Sequence[Input]) -> None:
    """InputNotOkError unless every input analysis has status ok."""
    bad = [i.label for i in inputs if i.analysis.status != "ok"]
    if bad:
        raise InputNotOkError(bad)


def require_one_per_document(inputs: Sequence[Input]) -> None:
    """DuplicateDocumentInputError if two inputs are analyses of the same document."""
    by_document: dict[UUID, list[str]] = {}
    for i in inputs:
        by_document.setdefault(i.document.id, []).append(i.label)
    shared = next((labels for labels in by_document.values() if len(labels) > 1), None)
    if shared:
        raise DuplicateDocumentInputError(shared)


def same_document(inputs: Sequence[Input]) -> bool:
    """True when every input is an analysis of one document."""
    return len({i.document.id for i in inputs}) == 1


# --- what the LLM receives ---


def _result_json(i: Input) -> dict[str, Any]:
    """One input as the prompt shows it: label, provider, model and the payload; no names,
    ids, dates or energy figures.
    """
    payload = i.analysis.payload
    if payload is None:  # submit admits ok inputs only, and ok rows are never updated
        raise ValueError(f"input {i.label} has no payload")
    return {
        "label": i.label,
        "provider": i.analysis.provider,
        "model": i.analysis.model,
        "summary": payload.summary,
        "keywords": list(payload.keywords),
        "topics": [{"label": t.label, "description": t.description} for t in payload.topics],
    }


def comparison_block(inputs: Sequence[Input]) -> str:
    """The $inputs JSON of a comparison: same_document and the two results."""
    block = {"same_document": same_document(inputs), "results": [_result_json(i) for i in inputs]}
    return json.dumps(block, ensure_ascii=False, indent=2)


def synthesis_block(inputs: Sequence[Input]) -> str:
    """The $inputs JSON of a synthesis: the results labelled 1 to n."""
    return json.dumps({"results": [_result_json(i) for i in inputs]}, ensure_ascii=False, indent=2)


# --- computed sustainability figures (ADR-010 §4.6) ---


def _verdict(a: float, b: float) -> str:
    """Which of two values is larger: "A", "B" or "equal"."""
    return "A" if a > b else "B" if b > a else "equal"


def comparison_figures(inputs: Sequence[Input]) -> SustainabilityComparison:
    """Which input analysis used more energy and emitted more CO2e, and by how much."""
    a, b = inputs
    return SustainabilityComparison(
        more_energy=_verdict(a.energy_kwh, b.energy_kwh),
        more_co2e=_verdict(a.co2e_kg, b.co2e_kg),
        energy_difference_kwh=abs(a.energy_kwh - b.energy_kwh),
        co2e_difference_kg=abs(a.co2e_kg - b.co2e_kg),
        no_estimate_inputs=sorted(i.label for i in inputs if i.no_estimate),
    )


def synthesis_figures(inputs: Sequence[Input]) -> SustainabilitySum:
    """The summed energy and CO2e of the input analyses and the estimation sources present."""
    return SustainabilitySum(
        energy_kwh=sum(i.energy_kwh for i in inputs),
        co2e_kg=sum(i.co2e_kg for i in inputs),
        no_estimate_inputs=sorted(i.label for i in inputs if i.no_estimate),
        sources=sorted({
            i.analysis.sustainability.estimation_source for i in inputs
            if i.analysis.sustainability.estimation_source is not None
        }),
    )


__all__ = [
    "COMPARISON_LABELS",
    "DuplicateDocumentInputError",
    "Input",
    "InputGoneError",
    "InputIndex",
    "InputNotOkError",
    "InputSlot",
    "comparison_block",
    "comparison_figures",
    "load_inputs",
    "require_ok",
    "require_one_per_document",
    "same_document",
    "synthesis_block",
    "synthesis_figures",
    "synthesis_labels",
]
