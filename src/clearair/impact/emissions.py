"""Emission calculators: CO2e and PM2.5 for commuting, electricity, heating, cooking, burning.

Values carry low / central / high together (`Tri`) so that differences (baseline minus
alternative) are taken at matching estimate levels, then sorted into a `Range`. Subtracting
independent worst cases instead would produce meaningless, very wide intervals.
"""

from dataclasses import dataclass

from clearair.impact.factors import (
    COOKING_EFFICIENCY,
    FUELS,
    GARBAGE_BURNING_PM25,
    HEATING_EFFICIENCY,
    LEAF_BURNING_PM,
    Factor,
    grid_intensity,
    transport_factor,
)
from clearair.impact.models import Range

# Appliance/profile fuel names -> combustion fuel factors.
FUEL_FOR = {"biomass": "wood", "improved_biomass": "wood"}


@dataclass(frozen=True, slots=True)
class Tri:
    low: float
    mid: float
    high: float

    @classmethod
    def of(cls, f: Factor) -> "Tri":
        return cls(f.low, f.value, f.high)

    @classmethod
    def zero(cls) -> "Tri":
        return cls(0.0, 0.0, 0.0)

    @classmethod
    def point(cls, value: float) -> "Tri":
        """A known input (not uncertain): the same value at every estimate level."""
        return cls(value, value, value)

    def __add__(self, other: "Tri") -> "Tri":
        return Tri(self.low + other.low, self.mid + other.mid, self.high + other.high)

    def __sub__(self, other: "Tri") -> "Tri":
        return Tri(self.low - other.low, self.mid - other.mid, self.high - other.high)

    def __mul__(self, k: float) -> "Tri":
        return Tri(self.low * k, self.mid * k, self.high * k)

    def times(self, other: "Tri") -> "Tri":
        return Tri(self.low * other.low, self.mid * other.mid, self.high * other.high)

    def range(self, digits: int = 2) -> Range:
        values = (self.low, self.mid, self.high)
        return Range.of(min(values), max(values), digits)


def _sub(a: Tri | None, b: Tri | None) -> Tri | None:
    return a - b if a is not None and b is not None else None


def _mul(a: Tri | None, k: float) -> Tri | None:
    return a * k if a is not None else None


@dataclass(frozen=True, slots=True)
class Emission:
    # Either part is None when no sourced factor exists: never guessed, never shown.
    co2e_kg: Tri | None
    pm25_g: Tri | None
    sources: tuple[str, ...] = ()

    def __sub__(self, other: "Emission") -> "Emission":
        return Emission(
            _sub(self.co2e_kg, other.co2e_kg),
            _sub(self.pm25_g, other.pm25_g),
            tuple(dict.fromkeys(self.sources + other.sources)),
        )

    def __mul__(self, k: float) -> "Emission":
        return Emission(_mul(self.co2e_kg, k), _mul(self.pm25_g, k), self.sources)


ZERO = Emission(Tri.zero(), Tri.zero())


def electricity(kwh: Tri, country_code: str | None) -> Emission:
    grid = grid_intensity(country_code)
    return Emission(kwh.times(Tri.of(grid)), Tri.zero(), (grid.source,))


def travel(mode: str, km: float, country_code: str | None) -> Emission:
    """Emissions of travelling `km` by `mode` (per vehicle-km for private modes, see factors)."""
    if km <= 0:
        return ZERO
    factor = transport_factor(mode, country_code)
    sources: list[str] = []
    if factor.kwh is not None:
        grid_part = electricity(Tri.of(factor.kwh) * km, country_code)
        co2e = grid_part.co2e_kg
        sources += [factor.kwh.source, *grid_part.sources]
    elif factor.co2e_kg is not None:
        co2e = Tri.of(factor.co2e_kg) * km
        sources.append(factor.co2e_kg.source)
    else:
        co2e = Tri.zero()  # walking / cycling: no tailpipe or grid emissions
    pm: Tri | None
    if factor.pm25_g is not None:
        pm = Tri.of(factor.pm25_g) * km
        sources.append(factor.pm25_g.source)
    elif factor.co2e_kg is None and factor.kwh is None:
        pm = Tri.zero()
    else:
        pm = None
    return Emission(co2e, pm, tuple(dict.fromkeys(sources)))


# ------------------------------------------------------- heating and cooking --


def energy_input(useful_kwh: Tri, efficiency: Factor) -> Tri:
    """Fuel (or electricity) energy needed to deliver `useful_kwh`, at central efficiency.

    Household energy use is an input (stated in the assumptions), so it isn't widened by
    appliance-efficiency ranges; estimate ranges reflect emission-factor uncertainty only.
    Stacking every range multiplies them into intervals too wide to be useful.
    """
    return useful_kwh * (1 / efficiency.value)


ELECTRIC = frozenset({"electric", "heat_pump", "induction"})


def _appliance(
    fuel: str, useful_kwh: Tri, efficiencies: dict[str, Factor], country_code: str | None
) -> Emission:
    efficiency = efficiencies[fuel]
    energy = energy_input(useful_kwh, efficiency)
    if fuel in ELECTRIC:
        grid = electricity(energy, country_code)
        return Emission(grid.co2e_kg, grid.pm25_g, (efficiency.source, *grid.sources))
    factors = FUELS[FUEL_FOR.get(fuel, fuel)]
    return Emission(
        energy.times(Tri.of(factors.co2e_kg_per_kwh)),
        energy.times(Tri.of(factors.pm25_g_per_kwh)),
        (
            efficiency.source,
            factors.co2e_kg_per_kwh.source,
            factors.pm25_g_per_kwh.source,
        ),
    )


def heating(fuel: str, useful_kwh: Tri, country_code: str | None) -> Emission:
    """Emissions of delivering `useful_kwh` of heat with `fuel` (see HEATING_EFFICIENCY)."""
    return _appliance(fuel, useful_kwh, HEATING_EFFICIENCY, country_code)


def cooking(fuel: str, useful_kwh: Tri, country_code: str | None) -> Emission:
    """Emissions of delivering `useful_kwh` of cooking heat with `fuel` (see COOKING_EFFICIENCY)."""
    return _appliance(fuel, useful_kwh, COOKING_EFFICIENCY, country_code)


def fuel_mass_kg(fuel: str, energy_kwh: Tri) -> Tri:
    """Mass of fuel holding `energy_kwh`, at the central calorific value."""
    ncv = FUELS[FUEL_FOR.get(fuel, fuel)].kwh_per_kg
    return energy_kwh * (1 / ncv.value)


# -------------------------------------------------------------- open burning --


def burning(kind: str, kg: float) -> Emission:
    """PM2.5 from openly burning `kg` of garbage or leaves. CO2 is never claimed (see factors)."""
    factor = GARBAGE_BURNING_PM25 if kind == "garbage" else LEAF_BURNING_PM
    return Emission(None, Tri.of(factor) * kg, (factor.source,))
