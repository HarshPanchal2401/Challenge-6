"""Data models for places and air-quality forecasts (validated, JSON-serialisable)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class Place(BaseModel):
    """A geocoded place (city search result)."""

    model_config = ConfigDict(frozen=True)

    name: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    admin1: str | None = None
    country: str | None = None
    country_code: str | None = None
    timezone: str | None = None
    population: int | None = None

    @property
    def label(self) -> str:
        parts = [self.name]
        if self.admin1 and self.admin1 != self.name:
            parts.append(self.admin1)
        if self.country:
            parts.append(self.country)
        return ", ".join(parts)


class HourlyAir(BaseModel):
    """One forecast hour: pollutant concentrations (µg/m³), Open-Meteo sub-indices and weather."""

    model_config = ConfigDict(frozen=True)

    time: datetime  # timezone-aware, UTC
    pm2_5: float | None = None
    pm10: float | None = None
    no2: float | None = None
    o3: float | None = None
    so2: float | None = None
    co: float | None = None
    # Open-Meteo's US AQI sub-indices for gases (computed with EPA averaging periods).
    us_aqi_o3: int | None = None
    us_aqi_no2: int | None = None
    us_aqi_so2: int | None = None
    us_aqi_co: int | None = None
    european_aqi: float | None = None
    # Weather context: low wind and a shallow boundary layer trap winter smog.
    temperature_c: float | None = None
    wind_speed_ms: float | None = None
    precipitation_mm: float | None = None
    boundary_layer_m: float | None = None


class Forecast(BaseModel):
    """Merged hourly air-quality + weather series for one grid point (past day + 3 days)."""

    latitude: float
    longitude: float
    timezone: str
    hours: list[HourlyAir]
    weather_available: bool = True
