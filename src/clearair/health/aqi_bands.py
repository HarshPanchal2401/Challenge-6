"""Health guidance by US AQI category, and WHO 2021 air-quality guideline values.

Cautionary statements are EPA's own wording for particle pollution (PM2.5/PM10), from
Table 5 of the EPA Technical Assistance Document for the Reporting of Daily Air Quality
(2024). The text lives in the message catalogs (health.band.<level>.*) so it can be
translated; this module says which statements apply to whom at each level. These are also
passed to the LLM as fixed context, so it never invents thresholds.
"""

from dataclasses import dataclass

from clearair.air.aqi_convert import CATEGORIES, Scale

EPA_SOURCE = (
    "US EPA, Technical Assistance Document for the Reporting of Daily Air Quality - the Air "
    "Quality Index (AQI), 2024: Table 4 (sensitive groups) and Table 5 (cautionary statements)"
)
WHO_SOURCE = "WHO global air quality guidelines (2021): PM, O3, NO2, SO2 and CO"


@dataclass(frozen=True, slots=True)
class GuidelineValue:
    pollutant: str
    averaging: str
    value: float
    unit: str


# WHO 2021 air-quality guideline (AQG) levels.
WHO_2021: tuple[GuidelineValue, ...] = (
    GuidelineValue("pm2_5", "24h", 15, "µg/m³"),
    GuidelineValue("pm2_5", "annual", 5, "µg/m³"),
    GuidelineValue("pm10", "24h", 45, "µg/m³"),
    GuidelineValue("pm10", "annual", 15, "µg/m³"),
    GuidelineValue("no2", "24h", 25, "µg/m³"),
    GuidelineValue("no2", "annual", 10, "µg/m³"),
    GuidelineValue("o3", "8h", 100, "µg/m³"),
    GuidelineValue("so2", "24h", 40, "µg/m³"),
    GuidelineValue("co", "24h", 4, "mg/m³"),
)
WHO_PM25_24H = 15.0


@dataclass(frozen=True, slots=True)
class Band:
    level: int  # 0-5, US AQI category
    category: str
    everyone: str | None  # message key, or None when no advice is needed for the general public
    sensitive: str | None
    asthma: str | None
    heart: str | None

    @property
    def sensitive_groups_affected(self) -> bool:
        return self.sensitive is not None


def _band(level: int, everyone: bool, sensitive: bool, conditions: bool) -> Band:
    prefix = f"health.band.{level}"
    return Band(
        level=level,
        category=CATEGORIES[Scale.US][level],
        everyone=f"{prefix}.everyone" if everyone else None,
        sensitive=f"{prefix}.sensitive" if sensitive else None,
        asthma="health.asthma_plan" if conditions else None,
        heart="health.heart_symptoms" if conditions else None,
    )


# Which EPA statements exist at each level (PM column of EPA Table 5).
BANDS: tuple[Band, ...] = (
    _band(0, everyone=True, sensitive=False, conditions=False),
    _band(1, everyone=False, sensitive=True, conditions=False),
    _band(2, everyone=False, sensitive=True, conditions=True),
    _band(3, everyone=True, sensitive=True, conditions=True),
    _band(4, everyone=True, sensitive=True, conditions=True),
    _band(5, everyone=True, sensitive=True, conditions=True),
)


def band(level: int) -> Band:
    return BANDS[max(0, min(level, 5))]


def llm_context() -> list[dict[str, object]]:
    """Fixed health context for prompts: which guidance keys apply at each level."""
    return [
        {
            "level": b.level,
            "category": b.category,
            "everyone": b.everyone,
            "sensitive": b.sensitive,
            "asthma": b.asthma,
            "heart": b.heart,
        }
        for b in BANDS
    ]
