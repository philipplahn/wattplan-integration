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
from pydantic import BaseModel, ValidationError

from .const import DOMAIN
from .coordinator import Coordinator
from .core.models import EvaluateBody, PlanBody, explain_errors

PLAN_SCHEMA = vol.Schema({vol.Required("request"): dict})
# The list is checked together with the request, so that the error is the same as in the app.
EVALUATE_SCHEMA = PLAN_SCHEMA.extend({vol.Required("battery_w"): object})


def _not_loaded() -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")


def _coordinator(hass: HomeAssistant) -> Coordinator:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise _not_loaded()
    return entries[0].runtime_data


def _validate[Body: BaseModel](model: type[Body], data: dict[str, Any]) -> Body:
    try:
        return model.model_validate(data)
    except ValidationError as err:
        message, _ = explain_errors((item["loc"], item["msg"]) for item in err.errors())
        raise ServiceValidationError(message) from None


async def _async_plan(call: ServiceCall) -> ServiceResponse:
    coordinator = _coordinator(call.hass)
    result = await coordinator.async_plan(_validate(PlanBody, call.data["request"]))
    if result is None:
        raise _not_loaded()
    return result.model_dump(mode="json")


async def _async_evaluate(call: ServiceCall) -> ServiceResponse:
    coordinator = _coordinator(call.hass)
    data = {**call.data["request"], "battery_w": call.data["battery_w"]}
    result = await coordinator.async_evaluate(_validate(EvaluateBody, data))
    return result.model_dump(mode="json")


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
