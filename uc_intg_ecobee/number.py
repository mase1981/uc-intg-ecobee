"""ecobee number entities - fan minimum on time and target humidity (Remote firmware 2.14.0+)."""

import logging
from typing import Any, Awaitable, Callable

from ucapi import StatusCodes, number
from ucapi_framework import NumberEntity

from uc_intg_ecobee.config import EcobeeConfig
from uc_intg_ecobee.const import HUMIDITY_MAX, HUMIDITY_MIN
from uc_intg_ecobee.device import EcobeeAccount

_LOG = logging.getLogger(__name__)

ValueFn = Callable[[dict], Any]
SetFn = Callable[[EcobeeAccount, str, int], Awaitable[None]]


class EcobeeNumber(NumberEntity):
    """One integer setting of a thermostat."""

    def __init__(
        self,
        device_config: EcobeeConfig,
        device: EcobeeAccount,
        meta: dict,
        sub_id: str,
        label: str,
        minimum: int,
        maximum: int,
        unit: str,
        value_fn: ValueFn,
        set_fn: SetFn,
    ) -> None:
        self._device = device
        self._tid = meta["id"]
        self._min = minimum
        self._max = maximum
        self._value_fn = value_fn
        self._set_fn = set_fn
        super().__init__(
            f"number.{device_config.identifier}.{self._tid}_{sub_id}",
            f"{meta.get('name', 'ecobee')} {label}",
            [],
            {number.Attributes.STATE: number.States.UNKNOWN, number.Attributes.VALUE: None},
            options={
                number.Options.MIN: minimum,
                number.Options.MAX: maximum,
                number.Options.STEP: 1,
                number.Options.DECIMALS: 0,
                number.Options.UNIT: unit,
                number.Options.DISPLAY_MODE: number.DisplayMode.SLIDER,
            },
            cmd_handler=self._handle_command,
        )
        self.subscribe_to_device(device)

    def _current(self) -> int | None:
        data = self._device.thermostat(self._tid)
        if data is None:
            return None
        try:
            return int(self._value_fn(data))
        except (TypeError, ValueError):
            return None

    async def sync_state(self) -> None:
        if not self._device.available(self._tid):
            self.update({number.Attributes.STATE: number.States.UNAVAILABLE})
            return
        self.update({number.Attributes.STATE: number.States.ON, number.Attributes.VALUE: self._current()})

    async def _handle_command(self, entity: Any, cmd_id: str, params: dict | None = None, *_a: Any) -> StatusCodes:
        params = params or {}
        current = self._current()
        if current is None:
            current = self._min
        step = params.get("step") or 1
        try:
            if cmd_id == number.Commands.SET_VALUE and "value" in params:
                target = float(params["value"])
            elif cmd_id == number.Commands.INCREMENT:
                target = current + float(step)
            elif cmd_id == number.Commands.DECREMENT:
                target = current - float(step)
            else:
                return StatusCodes.NOT_IMPLEMENTED
            await self._set_fn(self._device, self._tid, max(self._min, min(self._max, round(target))))
            return StatusCodes.OK
        except (TypeError, ValueError):
            return StatusCodes.BAD_REQUEST
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Number command error (%s): %s", entity.id, cmd_id, err)
            return StatusCodes.SERVER_ERROR


def create_numbers(device_config: EcobeeConfig, device: EcobeeAccount) -> list[NumberEntity]:
    entities: list[NumberEntity] = []
    for meta in device_config.thermostats:
        entities.append(
            EcobeeNumber(
                device_config, device, meta, "fan_min_on_time", "Fan Min On Time", 0, 60, "min/hour",
                lambda t: t.get("settings", {}).get("fanMinOnTime"),
                lambda d, tid, v: d.set_fan_min_on_time(tid, v),
            )
        )
        if meta.get("humidifier"):
            entities.append(
                EcobeeNumber(
                    device_config, device, meta, "target_humidity", "Target Humidity",
                    HUMIDITY_MIN, HUMIDITY_MAX, "%",
                    lambda t: t.get("runtime", {}).get("desiredHumidity"),
                    lambda d, tid, v: d.set_humidity(tid, v),
                )
            )
    return entities
