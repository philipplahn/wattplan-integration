"""The two actions. They answer with a plan or a price, and never control anything."""

from typing import Any

import voluptuous as vol
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError

from .const import DOMAIN
from .coordinator import Coordinator
from .core.models import EvaluateBody, PlanBody
from .core.sources import Built, RequestError

PLAN_SCHEMA = vol.Schema({vol.Optional("request", default=dict): dict})
# The list is checked together with the request, so that the error is the same as in the app.
EVALUATE_SCHEMA = PLAN_SCHEMA.extend({vol.Required("battery_w"): object})


def _not_loaded() -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")


def _coordinator(hass: HomeAssistant) -> Coordinator:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise _not_loaded()
    return entries[0].runtime_data


async def _async_build[Body: PlanBody](
    coordinator: Coordinator, model: type[Body], data: dict[str, Any]
) -> Built[Body]:
    try:
        curves = await coordinator.async_solar_curves(data)
        return coordinator.build_request(model, data, curves)
    except RequestError as err:
        raise ServiceValidationError(str(err)) from None


def _answer(data: dict[str, Any], built: Built) -> dict[str, Any]:
    """As in the app, plus the problems with the entities and unknown fields, if there are any."""
    if built.problems:
        data = data | {"sources": built.problems}
    if built.unknown:
        data = data | {"unknown_fields": list(built.unknown)}
    return data


async def _async_plan(call: ServiceCall) -> ServiceResponse:
    coordinator = _coordinator(call.hass)
    request = call.data["request"]
    if coordinator.planner is None:
        built = await _async_build(coordinator, PlanBody, request)
    else:
        if others := request.keys() - {"ev"}:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="only_ev",
                translation_placeholders={"fields": ", ".join(sorted(map(str, others)))},
            )
        curves = await coordinator.async_solar_curves(request)
        try:
            built = coordinator.planner.build(request, curves)
        except RequestError as err:
            raise ServiceValidationError(str(err)) from None
    result = await coordinator.async_plan(built)
    if result is None:
        raise _not_loaded()
    return _answer(result.model_dump(mode="json"), built)


async def _async_evaluate(call: ServiceCall) -> ServiceResponse:
    coordinator = _coordinator(call.hass)
    data = {**call.data["request"], "battery_w": call.data["battery_w"]}
    built = await _async_build(coordinator, EvaluateBody, data)
    if built.body is None:
        return _answer({"status": "error", "message": built.message}, built)
    result = await coordinator.async_evaluate(built.body)
    return _answer(result.model_dump(mode="json"), built)


@callback
def async_register_actions(hass: HomeAssistant) -> None:
    hass.services.async_register(
        DOMAIN, "plan", _async_plan, PLAN_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN,
        "evaluate",
        _async_evaluate,
        EVALUATE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
