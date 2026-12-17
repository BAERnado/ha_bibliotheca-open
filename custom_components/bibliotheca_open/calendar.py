"""Due-date calendar for Bibliotheca Open."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import unicodedata

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_GROUP_CALENDAR, DEFAULT_GROUP_CALENDAR
from .coordinator import BibliothecaCoordinator
from .entity import BibliothecaEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[BibliothecaCoordinator],
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one due-date calendar."""

    async_add_entities([BibliothecaCalendar(entry.runtime_data)])


def _sort_key(title: str) -> str:
    """Sort titles alphabetically, treating "Über" like "Uber"."""

    decomposed = unicodedata.normalize("NFKD", title.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


class BibliothecaCalendar(BibliothecaEntity, CalendarEntity):
    """Calendar containing one all-day event per active loan."""

    _attr_name = "Due dates"

    def __init__(self, coordinator: BibliothecaCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_due_dates"

    def _events(self) -> list[CalendarEvent]:
        if self.coordinator.entry.options.get(
            CONF_GROUP_CALENDAR, DEFAULT_GROUP_CALENDAR
        ):
            return self._grouped_events()
        events = []
        for loan in self.coordinator.data.loans:
            renewal = loan.renewal
            details = [f"Copy ID: {loan.copy_id}"]
            if renewal is not None:
                details.append(f"Renewable: {'yes' if renewal.renewable else 'no'}")
                if renewal.reason:
                    details.append(renewal.reason)
            events.append(
                CalendarEvent(
                    summary=loan.title,
                    start=loan.due_date,
                    end=loan.due_date + timedelta(days=1),
                    description="\n".join(details),
                )
            )
        return sorted(events, key=lambda event: event.start)

    def _grouped_events(self) -> list[CalendarEvent]:
        """Return one event per due date, listing every loan due that day."""

        german = (self.hass.config.language or "").startswith("de")
        by_date: dict[date, list] = {}
        for loan in self.coordinator.data.loans:
            by_date.setdefault(loan.due_date, []).append(loan)

        events = []
        for due_date, loans in sorted(by_date.items()):
            loans.sort(key=lambda loan: _sort_key(loan.title))
            blocked = [
                loan
                for loan in loans
                if loan.renewal is not None and not loan.renewal.renewable
            ]
            renewable = sum(
                1 for loan in loans if loan.renewal is not None and loan.renewal.renewable
            )
            if german:
                summary = f"{len(loans)} {'Medium' if len(loans) == 1 else 'Medien'} fällig"
                header = f"Verlängerbar: {renewable}, nicht verlängerbar: {len(blocked)}"
            else:
                summary = f"{len(loans)} {'loan' if len(loans) == 1 else 'loans'} due"
                header = f"Renewable: {renewable}, not renewable: {len(blocked)}"
            lines = [header]
            # Libraries usually give every blocked loan the same reason
            # ("no renewal possible yet"); state it once instead of per line.
            reasons = {loan.renewal.reason for loan in blocked if loan.renewal.reason}
            shared_reason = (
                reasons.pop()
                if len(reasons) == 1
                and all(loan.renewal.reason for loan in blocked)
                and len(blocked) > 1
                else None
            )
            if shared_reason:
                lines.append(shared_reason)
            lines.append("")
            for loan in loans:
                line = f"- {loan.title}"
                if loan in blocked and loan.renewal.reason and not shared_reason:
                    line += f" ({loan.renewal.reason})"
                elif loan in blocked and shared_reason and renewable:
                    line += " (nicht verlängerbar)" if german else " (not renewable)"
                lines.append(line)
            events.append(
                CalendarEvent(
                    summary=summary,
                    start=due_date,
                    end=due_date + timedelta(days=1),
                    description="\n".join(lines),
                )
            )
        return events

    @property
    def event(self) -> CalendarEvent | None:
        today = dt_util.now().date()
        return next((event for event in self._events() if event.end > today), None)

    async def async_get_events(
        self,
        hass: HomeAssistant,
        start_date: datetime,
        end_date: datetime,
    ) -> list[CalendarEvent]:
        """Return due dates overlapping the requested range."""

        start = start_date.date()
        end = end_date.date()
        return [event for event in self._events() if event.start < end and event.end > start]
