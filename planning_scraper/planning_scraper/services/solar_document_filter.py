"""Classify planning documents for likely solar-energy relevance."""

from dataclasses import dataclass
from typing import Optional, Sequence

DIRECT_SOLAR_KEYWORDS = (
    "solar",
    "solar pv",
    "photovoltaic",
    "pv panels",
    "solar array",
)

POTENTIAL_DOCUMENT_TYPES = (
    "energy statement",
    "sustainability statement",
    "renewable energy statement",
    "roof plan",
    "design and access statement",
)

EXCLUDED_SOLAR_TERMS = (
    "solar shading",
    "solar gain",
    "solar control glazing",
)

SPECIFIC_SOLAR_KEYWORDS = (
    "solar pv",
    "photovoltaic",
    "pv panels",
    "solar array",
)


@dataclass(frozen=True)
class SolarDocumentAssessment:
    """Result of assessing one document's solar relevance."""

    classification: str
    is_relevant: bool
    reason: str


class SolarDocumentFilter:
    """Assess document titles, descriptions, and types using configurable terms."""

    def __init__(
        self,
        direct_keywords: Optional[Sequence[str]] = None,
        potential_document_types: Optional[Sequence[str]] = None,
        excluded_terms: Optional[Sequence[str]] = None,
    ):
        self.direct_keywords = tuple(
            term.casefold() for term in (direct_keywords or DIRECT_SOLAR_KEYWORDS)
        )
        self.potential_document_types = tuple(
            term.casefold()
            for term in (potential_document_types or POTENTIAL_DOCUMENT_TYPES)
        )
        self.excluded_terms = tuple(
            term.casefold() for term in (excluded_terms or EXCLUDED_SOLAR_TERMS)
        )

    def assess(
        self,
        title: Optional[str] = None,
        description: Optional[str] = None,
        document_type: Optional[str] = None,
    ) -> SolarDocumentAssessment:
        """Return relevance and an evidence-based selection/exclusion reason."""
        fields = {
            "title": title or "",
            "description": description or "",
            "document type": document_type or "",
        }
        combined = " ".join(fields.values()).casefold()

        excluded = [term for term in self.excluded_terms if term in combined]
        specific_matches = [
            term for term in SPECIFIC_SOLAR_KEYWORDS
            if term in combined and term in self.direct_keywords
        ]
        if excluded and not specific_matches:
            return SolarDocumentAssessment(
                classification="not_relevant",
                is_relevant=False,
                reason=f"Excluded as incidental reference: {', '.join(excluded)}",
            )

        direct_matches = [
            term for term in self.direct_keywords if term in combined
        ]
        if direct_matches:
            evidence = self._describe_matches(fields, direct_matches)
            return SolarDocumentAssessment(
                classification="direct_solar",
                is_relevant=True,
                reason=f"Direct solar reference found in {evidence}",
            )

        potential_matches = [
            term for term in self.potential_document_types if term in combined
        ]
        if potential_matches:
            evidence = self._describe_matches(fields, potential_matches)
            return SolarDocumentAssessment(
                classification="potentially_relevant",
                is_relevant=True,
                reason=f"Potentially relevant document type found in {evidence}",
            )

        return SolarDocumentAssessment(
            classification="not_relevant",
            is_relevant=False,
            reason="No direct solar reference or potentially relevant document type",
        )

    @staticmethod
    def _describe_matches(fields, terms) -> str:
        locations = []
        for field_name, value in fields.items():
            matching_terms = [term for term in terms if term in value.casefold()]
            if matching_terms:
                locations.append(f"{field_name} ({', '.join(matching_terms)})")
        return ", ".join(locations)
