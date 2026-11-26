"""Cited constants for the deterministic impact engine.

Every number the app shows (or hands to the LLM to explain) traces back to a `Factor`
here: a central value, a plausible range, a unit, a source, and an honest note on
uncertainty. Values were read from the primary documents named in each `source`; anything
we computed from those figures says "derived" in its note.

Conventions:
- CO2e for fuels is well-to-wheel (combustion + upstream fuel supply, "WTT"), so it is
  comparable with electricity, whose Ember factors are lifecycle.
- Private vehicles (car, two-wheeler, auto-rickshaw) are per VEHICLE-km: we assume the
  household makes the trip alone, since the sources give no private-car occupancy.
  Bus and metro are per PASSENGER-km.
"""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Factor:
    value: float
    low: float
    high: float
    unit: str
    source: str
    note: str

    def __post_init__(self) -> None:
        if not self.low <= self.value <= self.high:
            raise ValueError(
                f"Factor value {self.value} outside its range [{self.low}, {self.high}]"
            )

    def scaled(self, by: float, unit: str, note: str | None = None) -> "Factor":
        return Factor(
            value=self.value * by,
            low=self.low * by,
            high=self.high * by,
            unit=unit,
            source=self.source,
            note=note or self.note,
        )


def times(a: Factor, b: Factor, unit: str, note: str) -> Factor:
    """Product of two independent factors (low x low, central x central, high x high)."""
    return Factor(
        value=a.value * b.value,
        low=a.low * b.low,
        high=a.high * b.high,
        unit=unit,
        source=f"{a.source}; {b.source}",
        note=note,
    )


# ------------------------------------------------------------------ sources --

DESNZ_2025 = (
    "UK DESNZ, Greenhouse gas reporting: conversion factors 2025 (flat file v1, "
    "'Factors by Category': Passenger vehicles, Business travel - land, WTT)"
)
DESNZ_2025_METHOD = "UK DESNZ, 2025 GHG conversion factors methodology paper (Table 20, Table 25)"
EMEP_EXHAUST = (
    "EMEP/EEA air pollutant emission inventory guidebook 2023 (2026 update), 1.A.3.b.i-iv "
    "road transport exhaust, Tier 2 Tables 3-18, 3-24, 3-26"
)
EMEP_WEAR = (
    "EMEP/EEA air pollutant emission inventory guidebook 2023 (2026 update), 1.A.3.b.vi-vii "
    "tyre, brake and road surface wear, Tier 1 Tables 3-1 and 3-2 (95% CI)"
)
INDIA_GHG_2015 = (
    "India GHG Program, India Specific Road Transport Emission Factors v1.0 (2015, "
    "stakeholder-consultation draft); values include the paper's 10% real-world uplift"
)
EMBER_2026 = (
    "Ember, yearly electricity data (release of 17 Nov 2026): lifecycle gCO2e per kWh of net "
    "generation; excludes imports and grid losses"
)


# ---------------------------------------------------------------- transport --

Basis = Literal["vehicle_km", "passenger_km"]


@dataclass(frozen=True, slots=True)
class TransportFactor:
    basis: Basis
    co2e_kg: Factor | None  # per km on `basis`; None when computed from electricity use
    kwh: Factor | None  # electricity per km on `basis` (EV, metro), times the local grid
    pm25_g: Factor | None  # exhaust + tyre/brake/road wear, emitted at street level


def _wtw(low: float, mid: float, high: float, wtt_mid: float, unit: str, note: str) -> Factor:
    """Add DESNZ's upstream (WTT) factor, scaled to each end of the tank-to-wheel range."""
    ratio = wtt_mid / mid
    return Factor(
        value=mid + wtt_mid,
        low=low * (1 + ratio),
        high=high * (1 + ratio),
        unit=unit,
        source=DESNZ_2025,
        note=note + " Well-to-wheel: tank-to-wheel plus upstream fuel supply (low/high derived "
        "by scaling DESNZ's central WTT factor).",
    )


def _pm(
    exhaust: tuple[float, float, float],
    tyre_brake: tuple[float, float, float],
    road: tuple[float, float, float],
    note: str,
    per: float = 1.0,
    unit: str = "g PM2.5/vehicle-km",
) -> Factor:
    lo, mid, hi = (sum(x) / per for x in zip(exhaust, tyre_brake, road, strict=True))
    return Factor(
        value=mid,
        low=lo,
        high=hi,
        unit=unit,
        source=f"{EMEP_EXHAUST}; {EMEP_WEAR}",
        note=note
        + " Exhaust varies ~1000x across emission standards, so the local fleet mix dominates;"
        " summing the bounds of separate factors is not a formal confidence interval.",
    )


_CAR_WEAR = ((0.0034, 0.0093, 0.0150), (0.0024, 0.0041, 0.0055))
_TWO_WHEELER_WEAR = ((0.0026, 0.0034, 0.0042), (0.0010, 0.0016, 0.0022))
_HEAVY_WEAR = ((0.0281, 0.0316, 0.0541), (0.0123, 0.0205, 0.0277))  # HDV truck as bus proxy
UK_BUS_OCCUPANCY = 12.71  # DESNZ 2025 methodology Table 25, average local bus

EV_KWH_PER_KM = Factor(
    value=0.20656,
    low=0.20656,
    high=0.20656,
    unit="kWh/vehicle-km",
    source=f"{DESNZ_2025}; {DESNZ_2025_METHOD}",
    note="Real-world average battery-electric car including charging losses. Single value: "
    "smaller cars use less, SUVs more.",
)
# Derived: DESNZ London Underground (0.0278) and light rail (0.0286) kg CO2e/passenger-km divided
# by the UK generation factor those figures reflect (0.1773 kg/kWh, implied by DESNZ's EV factor).
METRO_KWH_PER_PKM = Factor(
    value=0.0278 / 0.1773,
    low=0.0278 / 0.1773,
    high=0.0286 / 0.1773,
    unit="kWh/passenger-km",
    source=DESNZ_2025,
    note="Derived energy intensity of urban rail at UK occupancy; busier metros (e.g. Delhi) use "
    "less per passenger, emptier ones more.",
)

TRANSPORT: dict[str, TransportFactor] = {
    "walk": TransportFactor("passenger_km", None, None, None),
    "cycle": TransportFactor("passenger_km", None, None, None),
    "car_petrol": TransportFactor(
        "vehicle_km",
        _wtw(0.14308, 0.16272, 0.26828, 0.04599, "kg CO2e/vehicle-km", "Small to large car."),
        None,
        _pm((0.000409, 0.00110, 0.00235), *_CAR_WEAR, "Euro 6d to Euro 1/2 petrol car."),
    ),
    "car_diesel": TransportFactor(
        "vehicle_km",
        _wtw(0.1434, 0.17304, 0.21007, 0.04146, "kg CO2e/vehicle-km", "Small to large car."),
        None,
        _pm(
            (0.000193, 0.0383, 0.244),
            *_CAR_WEAR,
            "Euro 6 with particulate filter to pre-Euro; central is Euro 4 (no filter).",
        ),
    ),
    "car_cng": TransportFactor(
        "vehicle_km",
        _wtw(0.15504, 0.17414, 0.23722, 0.03591, "kg CO2e/vehicle-km", "Medium to large car."),
        None,
        _pm((0.000618, 0.000618, 0.00110), *_CAR_WEAR, "Bi-fuel CNG car, Euro 4 to 6."),
    ),
    "car_ev": TransportFactor(
        "vehicle_km",
        None,
        EV_KWH_PER_KM,
        _pm(
            (0.0, 0.0, 0.0),
            *_CAR_WEAR,
            "No exhaust. Non-exhaust uses the general car factor: EVs are heavier (more tyre "
            "wear) but regenerative braking cuts brake dust.",
        ),
    ),
    "two_wheeler": TransportFactor(
        "vehicle_km",
        _wtw(0.08319, 0.11367, 0.13252, 0.02956, "kg CO2e/vehicle-km", "Small to large motorbike."),
        None,
        _pm(
            (0.000875, 0.005, 0.020),
            *_TWO_WHEELER_WEAR,
            "4-stroke under 250 cc, Euro 4/5 to pre-Euro; 2-stroke engines emit far more.",
        ),
    ),
    "auto_rickshaw": TransportFactor(
        "vehicle_km",
        # India GHG Program: CNG 0.10768, petrol 0.1135, diesel 0.1322 kg CO2/km (tank-to-wheel).
        Factor(
            value=0.10768,
            low=0.10768,
            high=0.1322,
            unit="kg CO2/vehicle-km",
            source=INDIA_GHG_2015,
            note="Tank-to-wheel CO2 only (CNG central, diesel high). Upstream fuel supply and "
            "CH4/N2O are not included, so this is an underestimate.",
        ),
        None,
        None,  # NOT VERIFIED: no sourced PM2.5 factor for auto-rickshaws
    ),
    "bus": TransportFactor(
        "passenger_km",
        _wtw(
            0.06875,
            0.10385,
            0.12525,
            0.02649,
            "kg CO2e/passenger-km",
            "UK average local bus (London to outside London), mostly diesel, ~12.7 passengers.",
        ),
        None,
        _pm(
            (0.00761, 0.0464, 0.693),
            *_HEAVY_WEAR,
            "Urban diesel bus, Euro VI to pre-Euro (central Euro IV), divided by UK average "
            "occupancy; heavy-truck wear factors used as a proxy for buses.",
            per=UK_BUS_OCCUPANCY,
            unit="g PM2.5/passenger-km",
        ),
    ),
    "metro": TransportFactor(
        "passenger_km",
        None,
        METRO_KWH_PER_PKM,
        Factor(
            value=0,
            low=0,
            high=0,
            unit="g PM2.5/passenger-km",
            source=EMEP_EXHAUST,
            note="No street-level exhaust. Power-plant emissions happen elsewhere and are not "
            "counted here; underground stations can have their own (steel) dust.",
        ),
    ),
}

# India-specific overrides where the India GHG Program gives a value (tank-to-wheel CO2).
TRANSPORT_INDIA: dict[str, TransportFactor] = {
    "two_wheeler": TransportFactor(
        "vehicle_km",
        Factor(
            value=0.0367,
            low=0.0319,
            high=0.0597,
            unit="kg CO2/vehicle-km",
            source=INDIA_GHG_2015,
            note="Motorcycle under 125 cc to under 500 cc; central is a scooter under 110 cc "
            "(0.0334 x 1.1, derived). Tank-to-wheel only.",
        ),
        None,
        TRANSPORT["two_wheeler"].pm25_g,
    ),
    "bus": TransportFactor(
        "passenger_km",
        Factor(
            value=0.015161,
            low=0.015161,
            high=0.015161,
            unit="kg CO2/passenger-km",
            source=INDIA_GHG_2015,
            note="City bus weighted across state transport undertakings (high Indian occupancy); "
            "tank-to-wheel only, not valid for intercity or BRT.",
        ),
        None,
        TRANSPORT["bus"].pm25_g,
    ),
}


def transport_factor(mode: str, country_code: str | None) -> TransportFactor:
    if country_code == "IN" and mode in TRANSPORT_INDIA:
        return TRANSPORT_INDIA[mode]
    return TRANSPORT[mode]


# ------------------------------------------------------------ grid electricity --


def _grid(latest: float, prior: float | None, year: str) -> Factor:
    lo, hi = (min(latest, prior), max(latest, prior)) if prior is not None else (latest, latest)
    return Factor(
        value=latest,
        low=lo,
        high=hi,
        unit="kg CO2e/kWh",
        source=EMBER_2026,
        note=f"{year}. Range spans the two latest years. Excludes transmission and distribution "
        "losses (so slightly understates emissions at the socket) and imported power.",
    )


GRID_INTENSITY: dict[str, Factor] = {
    "IN": _grid(0.66568, 0.70254, "2025 (2024 for range)"),
    "PK": _grid(0.30866, 0.33377, "2025 (2024 for range)"),
    "CN": _grid(0.52828, 0.55897, "2025 (2024 for range)"),
    "PL": _grid(0.59081, 0.60846, "2025 (2024 for range)"),
    "BA": _grid(0.56932, 0.60158, "2025 (2024 for range)"),
    "MN": _grid(0.79819, 0.79927, "2025 (2024 for range); excludes substantial imports"),
    "NP": _grid(0.02444, None, "2024 (no 2025 data); almost entirely hydro"),
    "US": _grid(0.38440, 0.38381, "2025 (2024 for range)"),
    "GB": _grid(0.21800, 0.21624, "2025 (2024 for range)"),
}
GRID_WORLD = _grid(0.45893, 0.47241, "World average, 2025 (2024 for range)")


def grid_intensity(country_code: str | None) -> Factor:
    return GRID_INTENSITY.get(country_code or "", GRID_WORLD)


# ------------------------------------------------------- exposure: microenvironments --
# Ratios of PM2.5 in a microenvironment to outdoor (urban background) PM2.5.

NASEM_2024 = (
    "National Academies (NASEM) 2024, Health Risks of Indoor Exposure to Fine Particulate "
    "Matter, Ch. 4 (citing Chen & Zhao 2011, Atmos. Environ. 45:275)"
)
NCCEH_2026 = (
    "NCCEH (Feb 2026), Wildfire smoke indoor/outdoor evidence review: infiltration and "
    "'closing windows' sections"
)
GOEL_2015 = (
    "Goel et al. 2015, 'On-road PM2.5 pollution exposure in multiple transport "
    "microenvironments in Delhi', Atmos. Environ. 123:129 (abstract, s3.2, Fig. 3)"
)
GOEL_NOTE = (
    " Measured in Delhi; Goel 2015 found open-mode ratios fall as ambient PM2.5 rises "
    "(about 1.6 below 100 µg/m³ to 1.0 above 300), so fixed ratios overstate exposure on the "
    "worst days."
)


def _ratio(low: float, mid: float, high: float, source: str, note: str) -> Factor:
    return Factor(
        value=mid, low=low, high=high, unit="ratio to outdoor PM2.5", source=source, note=note
    )


EXPOSURE_RATIOS: dict[str, Factor] = {
    "home_closed": _ratio(
        0.25,
        0.5,
        0.7,
        f"{NASEM_2024}; {NCCEH_2026}",
        "Infiltration factor for a home with windows closed and no indoor sources: average ~0.5; "
        "newer, tighter homes ~0.25-0.4; NCCEH median 0.45 (0.20-0.70). Data mostly from North "
        "America and Asia smoke studies, not Indian winters.",
    ),
    "home_leaky": _ratio(
        0.7,
        0.85,
        1.0,
        NASEM_2024,
        "Poorly sealed or informal housing: the upper part of NASEM's reported range ('~0.1 to "
        "nearly 1'). Central is the midpoint (derived); no pooled study value. Low confidence.",
    ),
    "home_open": _ratio(
        0.76,
        0.76,
        0.98,
        NCCEH_2026,
        "Median I/O 0.76 across 7 studies with windows open at least part of the time; a fully "
        "naturally ventilated apartment measured 0.98 (Tran et al., as cited).",
    ),
    "home_purifier": _ratio(
        0.04,
        0.25,
        0.39,
        "Ebrahimifakhar et al. 2024, Sci. Total Environ. 912:168786 (meta-analysis of 83 field "
        f"studies: mean 49% reduction, SD 20); {NCCEH_2026}",
        "Derived: closed-home ratio 0.5 x (1 - real-world reduction of 23-92%, mean 49%). "
        "Real-world use (low fan speed, short run times, open doors) gives far less than lab "
        "tests; with windows open the median reduction is only ~37%.",
    ),
    "outdoor": _ratio(1.0, 1.0, 1.0, "Definition", "Urban background, away from traffic."),
    "roadside": _ratio(
        1.0, 1.4, 2.0, GOEL_2015, "Walking along busy roads: +40% vs ambient in Delhi." + GOEL_NOTE
    ),
    "cycle": _ratio(
        1.0,
        1.1,
        2.0,
        GOEL_2015,
        "Cycling in traffic: +10% vs ambient in Delhi; Goel's recalculation of 5 European/US "
        "studies gives 1.5-3.4 (mean 2.0), higher where background air is cleaner." + GOEL_NOTE,
    ),
    "car_closed": _ratio(
        0.37,
        0.5,
        0.72,
        f"{GOEL_2015}; Yu et al. 2018, Atmos. Environ. 181:155, Table 2",
        "Windows closed with recirculation (AC car in Delhi 0.5); Yu 2018: 0.58 (IQR 0.37-0.72) "
        "relative to on-road air.",
    ),
    "car_open": _ratio(
        1.0, 1.3, 1.6, GOEL_2015, "Car with windows open: +30% vs ambient." + GOEL_NOTE
    ),
    "bus": _ratio(
        1.0, 1.2, 1.6, GOEL_2015, "Bus (AC or open-window) and bus stops: +20%." + GOEL_NOTE
    ),
    "two_wheeler": _ratio(
        1.0,
        1.3,
        1.6,
        f"{GOEL_2015}; Apte et al. 2011, Atmos. Environ. 45:4470",
        "Two-wheeler and auto-rickshaw: +30% vs ambient (Goel); auto-rickshaw 1.5x (Apte)."
        + GOEL_NOTE,
    ),
    "metro": _ratio(
        0.8,
        0.8,
        1.3,
        GOEL_2015,
        "Delhi metro: air-conditioned carriage -20%, underground station +30%. Older steel-wheel "
        "underground systems elsewhere can be much higher (iron dust); not verified here.",
    ),
}

# Used by the ventilation-window logic (Phase 2) to estimate indoor levels in a closed home.
INFILTRATION_CLOSED_HOME = EXPOSURE_RATIOS["home_closed"]

RESPIRATOR_LEAKAGE = Factor(
    value=0.10,
    low=0.03,
    high=0.68,
    unit="fraction of outdoor PM2.5 inhaled while worn",
    source=(
        "OSHA 29 CFR 1910.134 Table 1 (assigned protection factor 10 for filtering facepieces); "
        "Cherrie et al. 2018, Occup. Environ. Med. 75:446 (Beijing, total inward leakage 3-68%)"
    ),
    note="Central assumes a well-fitted N95/KN95/FFP2. Poorly fitting masks leak far more; gaps "
    "cut filtration by over 60% (Konda 2020). Applies only while the mask is actually worn.",
)

SHUPLER_2018 = (
    "Shupler et al. 2018, 'Global estimation of exposure to fine particulate matter from "
    "household air pollution', Environ. Int. 120:354, Table 1 (South Asia, rural kitchens)"
)
# 24-hour kitchen PM2.5 (µg/m³, includes ambient), South Asia rural, by primary cooking fuel.
KITCHEN_PM25: dict[str, Factor] = {
    "gas": Factor(247, 228, 261, "µg/m³ (24-h kitchen)", SHUPLER_2018, "Gas or electric cooking."),
    "wood": Factor(939, 878, 981, "µg/m³ (24-h kitchen)", SHUPLER_2018, "Traditional wood stove."),
    "coal": Factor(758, 758, 758, "µg/m³ (24-h kitchen)", SHUPLER_2018, "Coal; single value."),
    "improved": Factor(
        450, 450, 450, "µg/m³ (24-h kitchen)", SHUPLER_2018, "Improved biomass stove; single value."
    ),
}


# -------------------------------------------------------- household fuels --

IPCC_2006 = (
    "IPCC 2006 Guidelines, Vol. 2 Energy: Ch. 1 Table 1.4 (CO2, 95% CI) and Table 1.2 (net "
    "calorific values); Ch. 2 Table 2.5 (residential CH4 and N2O)"
)
EEA_SMALL_COMBUSTION = (
    "EMEP/EEA air pollutant emission inventory guidebook 2023, 1.A.4 small combustion: Tier 1 "
    "Tables 3-4, 3-5; Tier 2 Tables 3-14 (coal stoves) and 3-40 (conventional wood stoves)"
)
GWP_AR6 = (
    "IPCC AR6 WG1 (2021) Ch. 7 Table 7.15, GWP-100: CH4 fossil 29.8, CH4 non-fossil 27.0, N2O 273"
)
GWP_CH4_FOSSIL = 29.8
GWP_CH4_NON_FOSSIL = 27.0
GWP_N2O = 273.0
KWH_PER_TJ = 1e12 / 3.6e6  # 277,777.8
KWH_PER_GJ = KWH_PER_TJ / 1000
MJ_PER_KWH = 3.6


@dataclass(frozen=True, slots=True)
class Fuel:
    co2e_kg_per_kwh: Factor  # per kWh of FUEL energy; biogenic CO2 excluded (IPCC convention)
    pm25_g_per_kwh: Factor  # per kWh of fuel energy
    kwh_per_kg: Factor  # net calorific value


Tri3 = tuple[float, float, float]


def _fuel(
    co2: Tri3 | None,
    ch4: Tri3,
    n2o: Tri3,
    pm_g_per_gj: Tri3,
    ncv_mj_per_kg: Tri3,
    fossil: bool,
    note: str,
    pm_note: str,
) -> Fuel:
    """Build a fuel from IPCC kg/TJ (CO2, CH4, N2O), EEA g/GJ (PM2.5) and MJ/kg (NCV)."""
    gwp_ch4 = GWP_CH4_FOSSIL if fossil else GWP_CH4_NON_FOSSIL
    co2e = [
        ((co2[i] if co2 else 0.0) + ch4[i] * gwp_ch4 + n2o[i] * GWP_N2O) / KWH_PER_TJ
        for i in range(3)
    ]
    pm = [v / KWH_PER_GJ for v in pm_g_per_gj]
    ncv = [v / MJ_PER_KWH for v in ncv_mj_per_kg]
    return Fuel(
        co2e_kg_per_kwh=Factor(
            co2e[1], co2e[0], co2e[2], "kg CO2e/kWh fuel", f"{IPCC_2006}; {GWP_AR6}", note
        ),
        pm25_g_per_kwh=Factor(
            pm[1], pm[0], pm[2], "g PM2.5/kWh fuel", EEA_SMALL_COMBUSTION, pm_note
        ),
        kwh_per_kg=Factor(
            ncv[1],
            ncv[0],
            ncv[2],
            "kWh/kg",
            IPCC_2006,
            "Net calorific value (IPCC Table 1.2, 95% CI); moisture content changes it a lot.",
        ),
    )


_GAS_PM = (0.7, 1.2, 1.7)
_GAS_NOTE = "Tier 1 gaseous fuels (average of boilers and appliances)."
FUELS: dict[str, Fuel] = {
    "coal": _fuel(
        (89_500, 94_600, 115_000),
        (100, 300, 900),
        (0.5, 1.5, 5),
        (216, 450, 480),
        (19.9, 25.8, 30.5),
        fossil=True,
        note="Other bituminous coal (central); the high end uses lignite's upper CO2 bound because "
        "IPCC gives no guidance on which coal rank households burn. Includes CH4 and N2O.",
        pm_note="Tier 2 coal stoves (95% CI); unclear whether filterable or total PM.",
    ),
    "wood": _fuel(
        None,
        (100, 300, 900),
        (1.5, 4, 15),
        (370, 740, 1480),
        (7.9, 15.6, 31.0),
        fossil=False,
        note="CH4 and N2O only. IPCC reports biogenic CO2 (about 0.40 kg/kWh of wood energy) as "
        "an information item, not counted, on the assumption that the wood regrows; where it "
        "doesn't, the true climate impact is much larger.",
        pm_note="Conventional wood stove (= Tier 1 solid biomass), total particles including "
        "condensables (95% CI). Open fireplaces emit more; advanced stoves far less.",
    ),
    "kerosene": _fuel(
        (70_800, 71_900, 73_700),
        (3, 10, 30),
        (0.2, 0.6, 2),
        (1.1, 1.9, 2.6),
        (42.4, 43.8, 45.2),
        fossil=True,
        note="'Other kerosene', including CH4 and N2O.",
        pm_note="Tier 1 'other liquid fuels' (average of boilers and appliances), not specific to "
        "unvented kerosene heaters, which release all their exhaust indoors.",
    ),
    "lpg": _fuel(
        (61_600, 63_100, 65_600),
        (1.5, 5, 15),
        (0.03, 0.1, 0.3),
        _GAS_PM,
        (44.8, 47.3, 52.2),
        fossil=True,
        note="Liquefied petroleum gas, including CH4 and N2O.",
        pm_note=_GAS_NOTE,
    ),
    "gas": _fuel(
        (54_300, 56_100, 58_300),
        (1.5, 5, 15),
        (0.03, 0.1, 0.3),
        _GAS_PM,
        (46.5, 48.0, 50.4),
        fossil=True,
        note="Natural gas, including CH4 and N2O (upstream leaks not included).",
        pm_note=_GAS_NOTE,
    ),
}

EEA_EFFICIENCY = (
    "EMEP/EEA guidebook 2023, 1.A.4 small combustion, technology descriptions (pp. 6-10)"
)
DOE_DHE_2021 = (
    "US DOE, Direct Heating Equipment final determination EERE-2019-BT-STD-0002 (2021): "
    "'unvented heaters are nearly 100 percent efficient'"
)
_UNVENTED = "Unvented heater: nearly all heat (and all exhaust) stays indoors."

# Useful heat delivered to the room per unit of fuel (or electricity) energy.
HEATING_EFFICIENCY: dict[str, Factor] = {
    "coal": Factor(
        0.45, 0.40, 0.50, "useful/fuel", EEA_EFFICIENCY, "Conventional radiating stove."
    ),
    "wood": Factor(
        0.45, 0.40, 0.50, "useful/fuel", EEA_EFFICIENCY, "Conventional radiating stove."
    ),
    "kerosene": Factor(1.0, 1.0, 1.0, "useful/fuel", DOE_DHE_2021, _UNVENTED),
    "lpg": Factor(1.0, 1.0, 1.0, "useful/fuel", DOE_DHE_2021, _UNVENTED),
    "gas": Factor(
        1.0,
        1.0,
        1.0,
        "useful/fuel",
        DOE_DHE_2021,
        _UNVENTED + " Vented heaters and boilers are less efficient (not verified).",
    ),
    "electric": Factor(1.0, 1.0, 1.0, "useful/electricity", "Definition", "Resistance heater."),
    "heat_pump": Factor(
        2.6,
        1.5,
        3.0,
        "coefficient of performance",
        "Gibb et al. 2023, Joule 7:1939 (via a secondary summary; primary not read)",
        "Cold-climate air-source heat pumps: median ~2.6 between 5 and -10 °C; 1.5-2 below -10 °C.",
    ),
}

EPA_INDIA_STOVES = (
    "Smith et al., US EPA-600/R-00-052 (2000), Greenhouse gases from small-scale combustion "
    "devices in developing countries, Phase IIa: household stoves in India (Tables 4-5)"
)
ENERGY_STAR_2021 = "ENERGY STAR 2021 Emerging Technology Award: residential induction cooking tops"

# Thermal efficiency of cooking (useful heat into the pot per unit of fuel/electricity energy).
COOKING_EFFICIENCY: dict[str, Factor] = {
    "biomass": Factor(
        0.15,
        0.094,
        0.182,
        "useful/fuel",
        f"{EPA_INDIA_STOVES}; Jetter et al. 2012, Environ. Sci. Technol. 46:10827",
        "Traditional mud stove 9.4-18.2%; three-stone fire 14-15% (Jetter; central).",
    ),
    "improved_biomass": Factor(
        0.25, 0.21, 0.29, "useful/fuel", EPA_INDIA_STOVES, "Improved stoves in India; midpoint."
    ),
    "kerosene": Factor(
        0.50, 0.433, 0.567, "useful/fuel", EPA_INDIA_STOVES, "Wick stove, 50% +/- 6.7."
    ),
    "lpg": Factor(
        0.536,
        0.46,
        0.62,
        "useful/fuel",
        f"{EPA_INDIA_STOVES}; Shen et al. 2018, Environ. Sci. Technol. 52:904",
        "LPG in India 53.6%; lab range 46-62%. Test protocols differ between studies.",
    ),
    "electric": Factor(
        0.775,
        0.75,
        0.80,
        "useful/electricity",
        ENERGY_STAR_2021,
        "Electric coil or resistance hob.",
    ),
    "induction": Factor(
        0.85, 0.85, 0.85, "useful/electricity", ENERGY_STAR_2021, "Induction hob (single value)."
    ),
}

# ------------------------------------------------------------- open burning --

GARBAGE_BURNING_PM25 = Factor(
    9.8,
    4.1,
    15.5,
    "g PM2.5/kg burned",
    "Akagi et al. 2011, Atmos. Chem. Phys. 11:4039, Table 2 ('garbage burning')",
    "Natural variation +/-5.7 g/kg. Burning plastics also releases toxic gases. CO2 is not "
    "claimed because the fossil share of burned garbage was not verified.",
)
LEAF_BURNING_PM = Factor(
    19,
    5,
    46,
    "g particulate/kg burned",
    "US EPA AP-42 Section 2.5 Open Burning, Table 2.5-6 (leaf burning), rating D",
    "Total particulate; AP-42 notes most is submicrometer, so close to PM2.5. Range spans leaf "
    "species. Biogenic CO2 is not counted.",
)

# ------------------------------------------------------ ClearAir assumptions --
# Not cited facts: adjustable defaults used only where no source exists. Every estimate that
# uses one lists it in its assumptions, and its confidence is "low".

ASSUMPTION = "ClearAir default assumption (adjustable; no published source)"

HEATER_KW_PER_ROOM = Factor(
    1.5, 1.0, 2.0, "kW useful heat per room", ASSUMPTION, "A typical portable heater's output."
)
HEATING_HOURS_PER_DAY = Factor(6, 4, 8, "hours/day", ASSUMPTION, "Hours a room is heated daily.")
HEATING_SEASON_DAYS = 90  # one winter season, used to scale per-day results (assumption)

# Door-to-door urban averages (assumption), used only to estimate time spent in transit.
TRAVEL_SPEED_KMH: dict[str, float] = {
    "walk": 5,
    "cycle": 15,
    "bus": 15,
    "metro": 30,
    "two_wheeler": 25,
    "auto_rickshaw": 20,
    "car_petrol": 25,
    "car_diesel": 25,
    "car_cng": 25,
    "car_ev": 25,
}
