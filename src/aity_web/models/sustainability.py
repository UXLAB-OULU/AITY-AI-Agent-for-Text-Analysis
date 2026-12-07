"""Domain model of the sustainability estimate stored with every analysis."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EstimateStatus = Literal["ok", "partial", "unavailable"]
EstimationSource = Literal["ecologits", "aity_cpu_model"]


class SustainabilityMetrics(BaseModel):
    """Estimated energy and CO2e of one analysis, with how and how well it was estimated."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    energy_kwh: float | None = Field(default=None, ge=0)
    co2e_kg: float | None = Field(default=None, ge=0)
    estimate_status: EstimateStatus
    estimation_source: EstimationSource | None = None
    latency_seconds: float = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_consistency(self) -> SustainabilityMetrics:
        """Require numbers and a source unless the estimate is unavailable."""
        unavailable = self.estimate_status == "unavailable"
        has_numbers = self.energy_kwh is not None and self.co2e_kg is not None
        no_numbers = self.energy_kwh is None and self.co2e_kg is None
        if unavailable:
            if not no_numbers or self.estimation_source is not None:
                raise ValueError("unavailable rows carry no numbers and no estimation_source")
        else:
            if not has_numbers or self.estimation_source is None:
                raise ValueError(
                    f"{self.estimate_status!r} rows need energy_kwh, co2e_kg and estimation_source"
                )
        return self

    @classmethod
    def unavailable(
        cls, latency_seconds: float, errors: list[str] | None = None
    ) -> SustainabilityMetrics:
        """Build a valid row that carries no estimate."""
        return cls(
            estimate_status="unavailable",
            latency_seconds=latency_seconds,
            errors=list(errors or []),
        )


# --- computed figures of comparisons and syntheses (ADR-010 §4.6) ---
#
# Built in code from the input analyses' stored metrics when the job starts;
# the comparison or synthesis call itself is not measured. An input without an
# estimate counts as 0 and is listed in no_estimate_inputs by its label.

ComparisonLabel = Literal["A", "B"]
SynthesisLabel = Literal["1", "2", "3", "4", "5"]
Verdict = Literal["A", "B", "equal"]


def _sorted_unique(values: list[str], field: str) -> None:
    """Raise ValueError unless values are sorted and free of duplicates."""
    if values != sorted(set(values)):
        raise ValueError(f"{field} must be sorted and without duplicates")


class SustainabilityComparison(BaseModel):
    """Which of the two input analyses used more energy and emitted more CO2e, and by how much."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    more_energy: Verdict
    more_co2e: Verdict
    energy_difference_kwh: float = Field(ge=0)  # absolute value
    co2e_difference_kg: float = Field(ge=0)  # absolute value
    no_estimate_inputs: list[ComparisonLabel] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_consistency(self) -> SustainabilityComparison:
        """Require sorted unique labels and a zero difference exactly when the verdict is equal."""
        _sorted_unique(list(self.no_estimate_inputs), "no_estimate_inputs")
        if (self.more_energy == "equal") != (self.energy_difference_kwh == 0):
            raise ValueError("more_energy is 'equal' iff energy_difference_kwh is 0")
        if (self.more_co2e == "equal") != (self.co2e_difference_kg == 0):
            raise ValueError("more_co2e is 'equal' iff co2e_difference_kg is 0")
        return self


class SustainabilitySum(BaseModel):
    """Summed energy and CO2e of a synthesis' input analyses."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    energy_kwh: float = Field(ge=0)
    co2e_kg: float = Field(ge=0)
    no_estimate_inputs: list[SynthesisLabel] = Field(default_factory=list)
    sources: list[EstimationSource] = Field(default_factory=list)  # estimation sources present

    @model_validator(mode="after")
    def _check_consistency(self) -> SustainabilitySum:
        """Require sorted unique labels and sources."""
        _sorted_unique(list(self.no_estimate_inputs), "no_estimate_inputs")
        _sorted_unique(list(self.sources), "sources")
        return self
