"""Request, settings and result types. All validation of input lives here."""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

SLOT_MINUTES = 15
SLOT_HOURS = SLOT_MINUTES / 60
MIN_HORIZON, MAX_HORIZON = 8, 144  # quarter-hours in a plan
SHORTEST_FIRST = timedelta(minutes=1)  # of a quarter-hour that has begun

Fraction = Annotated[float, Field(ge=0, le=1)]
# The upper bounds only catch nonsense, such as a value in the wrong unit.
Watts = Annotated[float, Field(ge=0, le=1_000_000)]
Percent = Annotated[float, Field(ge=0, le=100)]
Price = Annotated[float, Field(ge=-1000, le=1000)]
Efficiency = Annotated[float, Field(gt=0, le=1)]


def on_a_quarter_hour(value: datetime) -> datetime:
    if value.minute % SLOT_MINUTES or value.second or value.microsecond:
        raise ValueError("start must be on a whole quarter-hour")
    return value


def _time_between(start: datetime, end: datetime) -> timedelta:
    """In UTC, because between two local times the clocks can change."""
    return end.astimezone(UTC) - start.astimezone(UTC)


EvMode = Literal["external", "planned"]
MAX_ENERGY_WH = 1_000_000
EnergyWh = Annotated[float, Field(ge=0, le=MAX_ENERGY_WH)]


class EvRequest(BaseModel):
    """A connected car. `external`: something else decides when it charges. `planned`: WattPlan
    works out when it should charge."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False, frozen=True)

    mode: EvMode  # declared first: the validator below needs it
    charging_now: bool
    power_now_w: Watts = 0  # only used in external mode
    # Only used in planned mode. All energies are measured at the charger.
    energy_needed_wh: EnergyWh | None = Field(default=None, validate_default=True)  # by ready_by
    energy_now_wh: EnergyWh = 0  # the part of it to charge at once, whatever it costs
    energy_extra_wh: EnergyWh = 0  # on top of it, only at extra_price_limit or below
    extra_price_limit: Price | None = Field(default=None, validate_default=True)
    ready_by: AwareDatetime | None = Field(default=None, validate_default=True)
    extra_ready_by: AwareDatetime | None = None  # for the extra energy. Default: ready_by
    power_adjustable: bool = False  # the caller can set the charge power, to follow the sun
    battery_may_supply: bool = False

    @field_validator("energy_needed_wh", "ready_by")
    @classmethod
    def _needed_when_planned(cls, value: object, info: ValidationInfo) -> object:
        if value is None and info.data.get("mode") == "planned":
            raise ValueError(f"{info.field_name} is needed when mode is planned")
        return value

    @field_validator("energy_now_wh")
    @classmethod
    def _part_of_the_needed(cls, value: float, info: ValidationInfo) -> float:
        needed = info.data.get("energy_needed_wh")  # missing if it was itself invalid
        if info.data.get("mode") == "planned" and needed is not None and value > needed:
            raise ValueError("energy_now_wh must not be above energy_needed_wh")
        return value

    @field_validator("extra_price_limit")
    @classmethod
    def _needed_for_extra(cls, value: float | None, info: ValidationInfo) -> float | None:
        extra = info.data.get("energy_extra_wh", 0)
        if value is None and info.data.get("mode") == "planned" and extra > 0:
            raise ValueError("extra_price_limit is needed when energy_extra_wh is above 0")
        return value

    @field_validator("extra_ready_by")
    @classmethod
    def _not_before_ready_by(cls, value: datetime | None, info: ValidationInfo) -> datetime | None:
        ready_by = info.data.get("ready_by")  # missing if it was itself invalid
        if value and ready_by and info.data.get("mode") == "planned" and value < ready_by:
            raise ValueError("extra_ready_by must not be earlier than ready_by")
        return value


class PlanRequest(BaseModel):
    """Prices, forecasts and the state of the battery, plus a few optional extensions."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False, frozen=True)

    # Declared first: the list validators below need it.
    prediction_horizon: Annotated[int, Field(ge=MIN_HORIZON, le=MAX_HORIZON)]
    start: AwareDatetime
    # When soc_init was read, in the first quarter-hour. Only what is left of it then counts.
    planned_at: AwareDatetime | None = None
    soc_init: Fraction
    soc_final: Fraction
    battery_minimum_state_of_charge: Fraction
    battery_charge_power_max: Watts
    load_power_forecast: list[Watts]
    pv_power_forecast: list[Watts]
    load_cost_forecast: list[Price]
    prod_price_forecast: list[Price]
    battery_discharge_availability: list[Annotated[int, Field(ge=0, le=1)]]
    soc_min_forecast: list[Fraction] | None = None
    # Instead of battery_charge_power_max, and of max_discharge_w in Settings: before losses.
    charge_power_max_forecast: list[Watts] | None = None
    discharge_power_max_forecast: list[Watts] | None = None
    # Same sign as battery_w. Makes the change into the first quarter-hour count too.
    battery_power_now: Annotated[float, Field(ge=-1_000_000, le=1_000_000)] | None = None
    # With a car, the load and the discharge availability above must be without it.
    ev: EvRequest | None = None

    @field_validator("start")
    @classmethod
    def _on_a_quarter_hour(cls, value: datetime) -> datetime:
        return on_a_quarter_hour(value)

    @field_validator("planned_at")
    @classmethod
    def _in_the_first_quarter_hour(
        cls, value: datetime | None, info: ValidationInfo
    ) -> datetime | None:
        start = info.data.get("start")  # missing if it was itself invalid
        if value is not None and start is not None:
            passed = _time_between(start, value)
            if not timedelta(0) <= passed < timedelta(minutes=SLOT_MINUTES):
                raise ValueError(
                    f"planned_at must be from start until less than {SLOT_MINUTES} minutes later"
                )
        return value

    @field_validator(
        "load_power_forecast",
        "pv_power_forecast",
        "load_cost_forecast",
        "prod_price_forecast",
        "battery_discharge_availability",
        "soc_min_forecast",
        "charge_power_max_forecast",
        "discharge_power_max_forecast",
    )
    @classmethod
    def _one_item_per_slot(cls, value: list | None, info: ValidationInfo) -> list | None:
        horizon = info.data.get("prediction_horizon")  # missing if it was itself invalid
        if value is not None and horizon is not None and len(value) != horizon:
            raise ValueError(
                f"{info.field_name} has {len(value)} items, expected {horizon} (prediction_horizon)"
            )
        return value

    @field_validator("ev")
    @classmethod
    def _ready_after_start(cls, value: EvRequest | None, info: ValidationInfo) -> EvRequest | None:
        start = info.data.get("start")  # missing if it was itself invalid
        if value is not None and value.mode == "planned" and start and value.ready_by <= start:
            raise ValueError("ready_by must be later than start")
        return value

    @property
    def reserve(self) -> list[float]:
        """Lowest allowed level at the end of each quarter-hour."""
        if self.soc_min_forecast is not None:
            return self.soc_min_forecast
        return [self.battery_minimum_state_of_charge] * self.prediction_horizon

    @property
    def charge_limits_w(self) -> list[float]:
        """Highest charge power in each quarter-hour."""
        if self.charge_power_max_forecast is not None:
            return self.charge_power_max_forecast
        return [self.battery_charge_power_max] * self.prediction_horizon

    @property
    def slot_hours(self) -> list[float]:
        """How long each quarter-hour is, in hours. Always use it to turn power into energy.

        Only the first one can be shorter, when the plan was made after it had begun.
        """
        first = SLOT_HOURS
        if self.planned_at is not None:
            left = timedelta(minutes=SLOT_MINUTES) - _time_between(self.start, self.planned_at)
            first = max(left, SHORTEST_FIRST) / timedelta(hours=1)
        return [first] + [SLOT_HOURS] * (self.prediction_horizon - 1)


def utc_now() -> datetime:
    return datetime.now(UTC)


def quarter_hour(now: datetime) -> datetime:
    """The start of the quarter-hour that it is now, in the same time zone.

    Calculated in UTC: local times lose which of the two hours it is when winter time starts.
    """
    utc = now.astimezone(UTC)
    start = utc - timedelta(
        minutes=utc.minute % SLOT_MINUTES, seconds=utc.second, microseconds=utc.microsecond
    )
    return start.astimezone(now.tzinfo)


def current_quarter_hour() -> datetime:
    return quarter_hour(utc_now())


class PlanBody(PlanRequest):
    """A plan request where `start` may be left out."""

    start: AwareDatetime = Field(default_factory=current_quarter_hour)


class EvaluateBody(PlanBody):
    battery_w: list[Annotated[float, Field(ge=-1_000_000, le=1_000_000)]]

    @field_validator("battery_w")
    @classmethod
    def _one_power_per_slot(cls, value: list[float], info: ValidationInfo) -> list[float]:
        return cls._one_item_per_slot(value, info)


def explain_errors(found: Iterable[tuple[tuple, str]]) -> tuple[str, list[dict[str, str]]]:
    """One message for all validation errors, and each of them. Takes locations and texts."""
    errors = [
        {"field": ".".join(map(str, location)) or "body", "message": text}
        for location, text in found
    ]
    more = f" (and {len(errors) - 1} more)" if len(errors) > 1 else ""
    return f"{errors[0]['field']}: {errors[0]['message']}{more}", errors


class EvSession(BaseModel):
    """A finished charging session, from plug-in to unplug, with what really happened."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False, frozen=True)

    start: AwareDatetime
    ready_by: AwareDatetime | None = None  # default: when the car was unplugged
    # Declared before the other lists: they must have the same length.
    ev_energy_wh: Annotated[list[EnergyWh], Field(min_length=4, max_length=288)]
    load_power_forecast: list[Watts]  # the house without the car
    pv_power_forecast: list[Watts]
    load_cost_forecast: list[Price]
    prod_price_forecast: list[Price]

    @field_validator("start")
    @classmethod
    def _on_a_quarter_hour(cls, value: datetime) -> datetime:
        return on_a_quarter_hour(value)

    @field_validator("ready_by")
    @classmethod
    def _ready_after_start(cls, value: datetime | None, info: ValidationInfo) -> datetime | None:
        start = info.data.get("start")  # missing if it was itself invalid
        if value is not None and start is not None and value <= start:
            raise ValueError("ready_by must be later than start")
        return value

    @field_validator("ev_energy_wh")
    @classmethod
    def _reasonable_sum(cls, value: list[float]) -> list[float]:
        if sum(value) > MAX_ENERGY_WH:
            raise ValueError(f"the sum of ev_energy_wh must be at most {MAX_ENERGY_WH}")
        return value

    @field_validator(
        "load_power_forecast", "pv_power_forecast", "load_cost_forecast", "prod_price_forecast"
    )
    @classmethod
    def _same_length(cls, value: list, info: ValidationInfo) -> list:
        energy = info.data.get("ev_energy_wh")  # missing if it was itself invalid
        if energy is not None and len(value) != len(energy):
            raise ValueError(
                f"{info.field_name} has {len(value)} items, expected {len(energy)} (ev_energy_wh)"
            )
        return value

    @property
    def prediction_horizon(self) -> int:
        return len(self.ev_energy_wh)

    @property
    def slot_hours(self) -> list[float]:
        """As in a plan request. All of them have passed, so they are whole."""
        return [SLOT_HOURS] * self.prediction_horizon

    @property
    def ev(self) -> EvRequest:
        """The same energy in planned mode. The car was unplugged when the lists end."""
        unplugged = self.start.astimezone(UTC) + self.prediction_horizon * timedelta(
            minutes=SLOT_MINUTES
        )
        return EvRequest(
            mode="planned",
            charging_now=False,
            energy_needed_wh=sum(self.ev_energy_wh),
            ready_by=min(self.ready_by or unplugged, unplugged),
        )


class Settings(BaseModel):
    """Add-on options."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)

    battery_capacity_wh: Annotated[float, Field(gt=0)] = 22560
    charge_efficiency: Efficiency = 0.95
    discharge_efficiency: Efficiency = 0.95
    max_discharge_w: Watts = 13684  # before losses
    soc_max: Fraction = 1.0
    wear_cost_per_kwh: Annotated[float, Field(ge=0)] = 0.20
    max_import_w: Watts = 13000
    max_export_w: Watts = 13000
    inverter_max_w: Watts = 13000
    mip_gap: Annotated[float, Field(ge=0, lt=1)] = 0.0001
    # Absolute gap. The only one used when a penalty is part of the objective.
    mip_gap_abs: Annotated[float, Field(ge=0)] = 0.001
    # In your currency per kWh missing up to the reserve, per hour. Never part of total_cost.
    reserve_shortfall_cost: Annotated[float, Field(ge=0)] = 0.10
    solver_timeout_s: Annotated[float, Field(gt=0)] = 20
    timezone: str = "Europe/Stockholm"
    # Optional tie-breaker for fewer switches between running and resting: in your currency per kW
    # of change in battery power between two quarter-hours. 0 = off. Never part of total_cost.
    power_change_cost: Annotated[float, Field(ge=0)] = 0
    # The battery rests or runs at least at this power, because it cannot follow a very low one.
    # 0 = off. The solver lowers it for a small solar surplus, a small load or a low limit.
    min_battery_power_w: Watts = 500
    ev_max_power_w: Watts = 11000  # 16 A, three phases
    ev_min_power_w: Watts = Field(default=4140, validate_default=True)  # 6 A, three phases
    # In your currency per kWh. A car that already charges goes on if now costs at most this
    # much more than the alternative. 0 = off. Never part of a cost.
    ev_keep_charging_margin: Annotated[float, Field(ge=0)] = 0.05

    @field_validator("ev_min_power_w")
    @classmethod
    def _at_most_the_highest(cls, value: float, info: ValidationInfo) -> float:
        if value > info.data.get("ev_max_power_w", value):  # missing if it was itself invalid
            raise ValueError("ev_min_power_w must not be above ev_max_power_w")
        return value

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (KeyError, ValueError, OSError) as err:
            raise ValueError(f"timezone {value!r} is not known") from err
        return value

    @property
    def max_discharge_house_w(self) -> float:
        """Highest discharge power on the house side, after losses."""
        return self.max_discharge_w * self.discharge_efficiency

    def discharge_limits_house_w(self, request: PlanRequest) -> list[float]:
        """Highest discharge power in each quarter-hour, on the house side, after losses."""
        if (limits := request.discharge_power_max_forecast) is not None:
            return [limit * self.discharge_efficiency for limit in limits]
        return [self.max_discharge_house_w] * request.prediction_horizon


EntityId = Annotated[str, Field(pattern=r"^[a-z0-9_]+\.[a-z0-9_]+$")]


class Sources(BaseModel):
    """The entities that the integration reads what is not in the request from. Not in the app.

    Not in Settings, because they do not affect the solver.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)

    buy_price: EntityId | None = None
    sell_price: EntityId | None = None
    load: EntityId | None = None
    solar: list[EntityId] = []
    solar_correction: EntityId | None = None  # multiplies the solar forecast
    battery_level: EntityId | None = None
    reserve: EntityId | None = None
    reserve_percent: Percent | None = None  # instead of the entity
    # A number, also with the entity below: what inverters report is low when the battery is nearly
    # full or resting, and says nothing about later.
    max_charge_w: Watts | None = None
    # What the inverter reports right now. Only used for the first part of a plan, see sources.py.
    charge_power: EntityId | None = None
    discharge_power: EntityId | None = None  # before losses, like max_discharge_w in Settings

    @field_validator("solar")
    @classmethod
    def _each_only_once(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("the same entity is there twice, and would be counted twice")
        return value

    @field_validator("reserve_percent")
    @classmethod
    def _one_reserve(cls, value: float | None, info: ValidationInfo) -> float | None:
        if value is not None and info.data.get("reserve"):
            raise ValueError("choose an entity or a fixed number for the reserve, not both")
        return value


class HouseSensors(BaseModel):
    """The entities whose history the integration learns the load from. Not in the app.

    All but the weather need long-term statistics.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    # The whole load. Always preferred: then the grid, the sun and the battery are not used.
    house_power: EntityId | None = None
    grid_import_power: EntityId | None = None
    grid_export_power: Annotated[EntityId | None, Field(validate_default=True)] = None
    solar_power: list[EntityId] = []
    battery_power: EntityId | None = None
    battery_power_positive: Annotated[
        Literal["charging", "discharging"] | None, Field(validate_default=True)
    ] = None
    # Car chargers. Taken away from the load, because the car is planned separately.
    car_power: list[EntityId] = []
    outdoor_temperature: EntityId | None = None
    weather: EntityId | None = None

    @field_validator("grid_export_power")
    @classmethod
    def _both_directions(cls, value: str | None, info: ValidationInfo) -> str | None:
        if "grid_import_power" in info.data and (value is None) != (
            info.data["grid_import_power"] is None
        ):
            raise ValueError("the power from the grid and to the grid are both needed")
        return value

    @field_validator("solar_power", "car_power")
    @classmethod
    def _each_only_once(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("the same entity is there twice, and would be counted twice")
        return value

    @field_validator("battery_power_positive")
    @classmethod
    def _known_sign(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None and info.data.get("battery_power"):
            raise ValueError("say if the battery power is positive when charging or discharging")
        return value

    @model_validator(mode="after")
    def _can_be_learned_from(self) -> Self:
        """The kinds of errors are also keys in the texts of the form."""
        chosen = [(name, value) for name, value in self if value]
        if chosen and not self.learns:
            raise PydanticCustomError(
                "no_load", "choose the house's total load, or the power from and to the grid"
            )
        field_of: dict[str, str] = {}
        for name, value in chosen:
            for entity_id in value if isinstance(value, list) else [value]:
                if (other := field_of.setdefault(entity_id, name)) != name:
                    raise PydanticCustomError(
                        "same_entity",
                        "{entity} is chosen for both {field} and {other}",
                        {"entity": entity_id, "field": other, "other": name},
                    )
        return self

    @property
    def learns(self) -> bool:
        return bool(self.house_power or self.grid_import_power)

    @property
    def with_statistics(self) -> list[tuple[str, str]]:
        """The chosen ones that are used, as field and entity ID."""
        unused = {"weather", "battery_power_positive"}
        if self.house_power:
            unused |= {"grid_import_power", "grid_export_power", "solar_power", "battery_power"}
        chosen = []
        for name in type(self).model_fields:
            value = getattr(self, name)
            if name not in unused:
                chosen += [(name, x) for x in (value if isinstance(value, list) else [value]) if x]
        return chosen

    @property
    def needed(self) -> list[str]:
        """Without one of these, the load would be wrong."""
        return [id_ for name, id_ in self.with_statistics if name != "outdoor_temperature"]


class Planning(BaseModel):
    """If the integration decides itself when to plan. Not in the app.

    Not in Settings, because it does not affect the solver.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    by_itself: bool = False

    def missing(self, sources: Sources, house: HouseSensors) -> str | None:
        """The first field in Sources that is needed and not there. The sun is not: a house without
        solar panels has no forecast."""
        there = {
            "buy_price": sources.buy_price,
            "sell_price": sources.sell_price,
            "load": sources.load or house.learns,
            "battery_level": sources.battery_level,
            "reserve": sources.reserve or sources.reserve_percent is not None,
            "max_charge_w": sources.max_charge_w is not None,
        }
        return next((name for name, value in there.items() if self.by_itself and not value), None)


class Broker(BaseModel):
    """How to reach the MQTT broker."""

    # Errors must not print the input: it may be the password.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    host: Annotated[str, Field(min_length=1)]
    port: Annotated[int, Field(ge=1, le=65535)] = 1883
    username: str | None = None
    password: SecretStr | None = None


Name = Annotated[str, Field(min_length=1)]


class SensorSettings(BaseModel):
    """How the sensors show up in Home Assistant."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    discovery_prefix: Annotated[str, Field(pattern=r"^[^#+]+$")] = "homeassistant"
    # ISO 4217. Only the unit of the cost sensor: nothing is ever converted.
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] = "SEK"
    # Display names. The entity IDs stay the same whatever the names are.
    name_battery_power: Name = "Battery power"
    name_grid_power: Name = "Grid power"
    name_soc: Name = "Battery level"
    name_cost: Name = "Cost"
    name_ev_power: Name = "Car power"
    name_status: Name = "Status"


class Slot(BaseModel):
    """One quarter-hour of a schedule."""

    start: datetime
    battery_w: float  # positive when discharging
    grid_w: float  # positive when importing
    soc: float  # level at the end of the quarter-hour
    cost: float
    ev_w: float | None = None  # the car, part of grid_w and cost. None without `ev`
    ev_limit_w: float | None = None  # charge power to set. None: no limit from WattPlan, never 0


class PlanResult(BaseModel):
    status: Literal["optimal", "feasible", "error"]
    message: str = ""
    total_cost: float | None = None
    baseline_cost: float | None = None
    savings: float | None = None  # against the baseline, corrected for the end level
    solve_ms: float = 0
    reserve_shortfall: float = 0  # largest gap below the reserve, 0-1
    soc_final_shortfall: float = 0  # how far below soc_final it ends, 0-1
    # The car. All None without `ev` in the request.
    ev_mode: EvMode | None = None
    ev_energy_wh: float | None = None  # to the car in this plan
    ev_sun_wh: float | None = None  # the part of it that comes from solar surplus
    ev_cost: float | None = None  # what that energy costs
    ev_shortfall_wh: float | None = None  # missing at ready_by
    ev_waiting_wh: float | None = None  # waits for prices that are not published yet
    ev_skipped_wh: float | None = None  # extra energy that was too expensive or did not fit
    schedule: list[Slot] = []


class SensorMemory(BaseModel):
    """What the sensors must remember to show the same after a restart."""

    plan: PlanResult | None = None
    calculated_at: AwareDatetime | None = None
    failure: str | None = None
    sources: dict[str, dict[str, str | None]] = {}  # only in the integration
    reason: str | None = None  # why the plan was made, when WattPlan plans by itself


class Violation(BaseModel):
    """A limit that a schedule breaks in one quarter-hour."""

    limit: str
    start: datetime
    value: float
    bound: float


class Evaluation(BaseModel):
    total_cost: float
    baseline_cost: float
    savings: float
    # The car. All None without `ev` in the request.
    ev_mode: EvMode | None = None
    ev_energy_wh: float | None = None  # to the car in this plan
    ev_sun_wh: float | None = None  # the part of it that comes from solar surplus
    ev_cost: float | None = None  # what that energy costs
    ev_shortfall_wh: float | None = None  # missing at ready_by
    ev_waiting_wh: float | None = None  # waits for prices that are not published yet
    ev_skipped_wh: float | None = None  # extra energy that was too expensive or did not fit
    schedule: list[Slot]
    violations: list[Violation]


class EvComparison(BaseModel):
    """What a session cost, and what planned mode would have made of it."""

    energy_wh: float
    actual_cost: float
    planned_cost: float  # for the same energy
    difference: float  # positive: planning would have been cheaper
    shortfall_wh: float  # would not have fitted before ready_by
