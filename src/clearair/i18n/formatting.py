"""Locale-aware formatting of times, days and numbers (CLDR data via Babel)."""

from dataclasses import dataclass
from datetime import date, datetime
from functools import cached_property
from zoneinfo import ZoneInfo

from babel import Locale as BabelLocale
from babel.dates import format_date, format_interval, format_skeleton
from babel.numbers import format_decimal

from clearair.i18n import Translator


@dataclass(frozen=True)
class Formatter:
    lang: str  # BCP 47 tag, e.g. "en", "zh-Hans"
    t: Translator

    @cached_property
    def _babel(self) -> BabelLocale:
        return BabelLocale.parse(self.lang, sep="-")

    @cached_property
    def _hour_skeleton(self) -> str:
        """'h' ("2 PM") for 12-hour locales, 'Hm' ("14:00") for 24-hour ones."""
        pattern = self._babel.time_formats["short"].pattern
        return "h" if "h" in pattern else "Hm"

    def hour(self, moment: datetime, tz: str) -> str:
        return format_skeleton(
            self._hour_skeleton, moment.astimezone(ZoneInfo(tz)), locale=self._babel
        )

    def time(self, moment: datetime, tz: str) -> str:
        skeleton = "hm" if self._hour_skeleton == "h" else "Hm"
        return format_skeleton(skeleton, moment.astimezone(ZoneInfo(tz)), locale=self._babel)

    def hour_range(self, start: datetime, end: datetime, tz: str) -> str:
        zone = ZoneInfo(tz)
        return format_interval(
            start.astimezone(zone), end.astimezone(zone), self._hour_skeleton, locale=self._babel
        )

    def day(self, moment: datetime, tz: str, today: date) -> str:
        """'today' / 'tomorrow' / weekday name, relative to the place's local date."""
        local = moment.astimezone(ZoneInfo(tz)).date()
        delta = (local - today).days
        if delta == 0:
            return self.t("time.today")
        if delta == 1:
            return self.t("time.tomorrow")
        return format_date(local, "EEEE", locale=self._babel)

    def local_date(self, moment: datetime, tz: str) -> date:
        return moment.astimezone(ZoneInfo(tz)).date()

    def number(self, value: float, digits: int = 0) -> str:
        pattern = "#,##0" + ("." + "0" * digits if digits else "")
        return format_decimal(value, format=pattern, locale=self._babel)
