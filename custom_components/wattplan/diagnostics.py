"""What to look at when something is wrong. It stays here until the user downloads it."""

from typing import Any

import highspy
from homeassistant.core import HomeAssistant

from .coordinator import WattPlanConfigEntry
from .core import __version__


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: WattPlanConfigEntry
) -> dict[str, Any]:
    found: dict[str, Any] = {
        "versions": {
            "wattplan": __version__,
            "highs": await hass.async_add_executor_job(lambda: highspy.Highs().version()),
        },
        "options": dict(entry.options),
        "state": entry.state.value,
        "last_request": None,
        "last_answer": None,
        "last_error": entry.reason,  # why it did not load
    }
    # Only there while the entry is loaded.
    if coordinator := getattr(entry, "runtime_data", None):
        if coordinator.last_request is not None:
            found["last_request"] = coordinator.last_request.model_dump(mode="json")
        if coordinator.last_answer is not None:
            found["last_answer"] = coordinator.last_answer.model_dump(mode="json")
        found["last_error"] = coordinator.last_error
        found["last_plans"] = list(coordinator.last_plans)
        if coordinator.last_problems:
            found["last_problems_with_entities"] = coordinator.last_problems
        if coordinator.forecaster is not None:
            found["learned_load"] = coordinator.forecaster.memory.model_dump(mode="json")
    return found
