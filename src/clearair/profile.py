"""Household profile (built by the onboarding wizard in Phase 4, stored only on the device).

The profile never contains names. `ai_context()` is the ONLY view of it that may be sent to an
LLM: household counts and condition flags, nothing identifying.
"""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class Condition(StrEnum):
    ASTHMA = "asthma"
    COPD = "copd"
    HEART_DISEASE = "heart_disease"
    PREGNANCY = "pregnancy"
    ALLERGIES = "allergies"


class CommuteMode(StrEnum):
    NONE = "none"
    WALK = "walk"
    CYCLE = "cycle"
    BUS = "bus"
    METRO = "metro"
    TWO_WHEELER = "two_wheeler"
    AUTO_RICKSHAW = "auto_rickshaw"
    CAR_PETROL = "car_petrol"
    CAR_DIESEL = "car_diesel"
    CAR_CNG = "car_cng"
    CAR_EV = "car_ev"


class HeatingFuel(StrEnum):
    NONE = "none"
    ELECTRIC = "electric"
    HEAT_PUMP = "heat_pump"
    GAS = "gas"
    LPG = "lpg"
    COAL = "coal"
    WOOD = "wood"
    KEROSENE = "kerosene"
    DISTRICT = "district"


class CookingFuel(StrEnum):
    LPG = "lpg"
    GAS = "gas"
    ELECTRIC = "electric"
    INDUCTION = "induction"
    BIOMASS = "biomass"
    COAL = "coal"
    KEROSENE = "kerosene"


Goal = Literal["health", "emissions", "money"]
AqiScalePref = Literal["us", "in", "eu"]
LangPref = Literal["en", "hi", "gu"]
ActivityKind = Literal[
    "office_school",
    "morning_walk",
    "exercise",
    "outdoor_sports",
    "commute",
    "shopping_errands",
]


def _default_goals() -> list[Goal]:
    return ["health", "emissions", "money"]


class _Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ScheduledActivity(_Model):
    kind: ActivityKind
    label: str | None = Field(default=None, max_length=60)
    preferred_time: str = Field(default="08:00", pattern=r"^\d{2}:\d{2}$")
    duration_min: int = Field(default=60, ge=15, le=720)
    flexible: bool = True


class Household(_Model):
    adults: int = Field(default=2, ge=0, le=20)
    children: int = Field(default=0, ge=0, le=20)
    elderly: int = Field(default=0, ge=0, le=20)
    conditions: list[Condition] = Field(default_factory=list)

    @property
    def size(self) -> int:
        return max(self.adults + self.children + self.elderly, 1)


class Home(_Model):
    home_type: Literal["apartment", "house", "informal"] = "apartment"
    floor: int | None = Field(default=None, ge=-2, le=200)
    size_m2: float | None = Field(default=None, gt=0, le=2000)
    window_sealing: Literal["good", "average", "poor"] = "average"
    ventilation_habit: Literal["closed", "morning_evening", "often_open"] = "closed"
    heating_fuel: HeatingFuel = HeatingFuel.NONE
    heated_rooms: int = Field(default=1, ge=0, le=20)
    cooking_fuel: CookingFuel = CookingFuel.LPG
    # Optional: lets the engine compute cooking emissions (no published per-meal figure exists).
    cooking_fuel_kg_per_week: float | None = Field(default=None, gt=0, le=500)
    has_exhaust_fan: bool = False
    has_purifier: bool = False
    purifier_cadr_m3h: float | None = Field(default=None, gt=0, le=5000)
    has_ac_filter: bool = False


class Lifestyle(_Model):
    commute_mode: CommuteMode = CommuteMode.NONE
    commute_km_one_way: float = Field(default=0, ge=0, le=200)
    commute_days_per_week: int = Field(default=5, ge=0, le=7)
    day_start: str = Field(default="09:00", pattern=r"^\d{2}:\d{2}$")
    day_end: str = Field(default="17:00", pattern=r"^\d{2}:\d{2}$")
    sleep_start: str = Field(default="22:30", pattern=r"^\d{2}:\d{2}$")
    sleep_end: str = Field(default="06:30", pattern=r"^\d{2}:\d{2}$")
    outdoor_exercise: Literal["none", "weekly", "daily"] = "none"
    exercise_time: Literal["morning", "afternoon", "evening"] = "morning"
    pets: bool = False
    burns_waste_or_leaves: bool = False
    budget: Literal["tight", "moderate", "comfortable"] = "moderate"
    goals: list[Goal] = Field(default_factory=_default_goals)  # ranked, most important first
    activities: list[ScheduledActivity] = Field(default_factory=list, max_length=12)


class Profile(_Model):
    version: int = 1
    household: Household = Field(default_factory=Household)
    home: Home = Field(default_factory=Home)
    lifestyle: Lifestyle = Field(default_factory=Lifestyle)
    aqi_scale: AqiScalePref = "us"
    language: LangPref = "en"
    notifications_enabled: bool = False
    alert_aqi_threshold: int = Field(default=151, ge=50, le=500)
    prefer_low_cost: bool = True
    feedback_disliked: list[str] = Field(default_factory=list, max_length=30)

    @property
    def has_sensitive_member(self) -> bool:
        h = self.household
        return bool(h.children or h.elderly or h.conditions)

    def ai_context(self) -> dict[str, Any]:
        """Anonymised view for LLM prompts: counts and flags only (no names exist to strip)."""
        h, home, life = self.household, self.home, self.lifestyle
        return {
            "household": {
                "adults": h.adults,
                "children": h.children,
                "elderly": h.elderly,
                "conditions": sorted(c.value for c in h.conditions),
            },
            "home": {
                "type": home.home_type,
                "windowSealing": home.window_sealing,
                "ventilationHabit": home.ventilation_habit,
                "heatingFuel": home.heating_fuel.value,
                "cookingFuel": home.cooking_fuel.value,
                "hasExhaustFan": home.has_exhaust_fan,
                "hasPurifier": home.has_purifier,
                "hasAcFilter": home.has_ac_filter,
            },
            "lifestyle": {
                "commuteMode": life.commute_mode.value,
                "commuteKmOneWay": round(life.commute_km_one_way),
                "commuteDaysPerWeek": life.commute_days_per_week,
                "dayStart": life.day_start,
                "dayEnd": life.day_end,
                "sleepStart": life.sleep_start,
                "sleepEnd": life.sleep_end,
                "outdoorExercise": life.outdoor_exercise,
                "exerciseTime": life.exercise_time,
                "burnsWasteOrLeaves": life.burns_waste_or_leaves,
                "budget": life.budget,
                "goals": list(life.goals),
                "activities": [
                    {
                        "kind": a.kind,
                        "preferredTime": a.preferred_time,
                        "durationMin": a.duration_min,
                        "flexible": a.flexible,
                    }
                    for a in life.activities
                ],
                "preferLowCost": self.prefer_low_cost,
                "avoidSuggestions": list(self.feedback_disliked[:10]),
            },
        }
