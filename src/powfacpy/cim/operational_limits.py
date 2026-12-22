"""CIM package OperationalLimits: `OperationalLimit`, `VoltageLimit`.

The mapping follows PowerFactory's own CGMES 3.0 export (checked against it in `tests/cim/test_cim_export.py`).
"""

from __future__ import annotations

from typing import Any, Literal

from powfacpy.cim.base import cim_attribute
from powfacpy.cim.core import DerivedIdentity

LimitDirection = Literal["high", "low"]

#: PowerFactory attribute (per unit of the nominal voltage) of each limit direction.
_VOLTAGE_LIMIT_ATTRIBUTES: dict[str, str] = {"high": "vmax", "low": "vmin"}


class OperationalLimit(DerivedIdentity):
    """A value of an operational limit (e.g. a voltage or current limit) of a set of operational limits."""

    __slots__ = ()


class VoltageLimit(OperationalLimit):
    """The high or low voltage limit of a terminal (`ElmTerm.vmax`, `ElmTerm.vmin`), in kV.

    PowerFactory exports each limit of a terminal in an operational limit set "Voltage limits for <terminal>" (its mRID derived) whose limit type is "highVoltage" or "lowVoltage".
    """

    __slots__ = ("_direction",)

    def __init__(self, wrapper: Any, direction: LimitDirection) -> None:
        """Create the view of the `direction` ("high" or "low") voltage limit of a terminal wrapper."""
        super().__init__(wrapper)
        self._direction = direction

    @property
    def direction(self) -> LimitDirection:
        """Whether this is the "high" or the "low" voltage limit."""
        return self._direction

    @property
    def _attr(self) -> str:
        """The PowerFactory attribute of the limit, `vmax` or `vmin`."""
        return _VOLTAGE_LIMIT_ATTRIBUTES[self._direction]

    @cim_attribute("EQ")
    def name(self) -> str:
        """Name, as PowerFactory exports it: "high limit for <terminal>" or "low limit for <terminal>"."""
        return f"{self._direction} limit for {self._obj.loc_name}"

    @cim_attribute("EQ", "kV", source="vmax | vmin * uknom")
    def normalValue(self) -> float:
        """Normal value of the limit: the limit in per unit (`vmax`, `vmin`) times the terminal's nominal voltage."""
        return self._obj.GetAttribute(self._attr) * self._obj.uknom

    @normalValue.setter
    def normalValue(self, value: float) -> None:
        """Set the limit (`vmax` or `vmin` = value / `uknom`)."""
        self._obj.SetAttribute(self._attr, value / self._obj.uknom)

    @cim_attribute("SSH", "kV", source="vmax | vmin * uknom")
    def value(self) -> float:
        """Value of the limit in the current state: the same as `normalValue` (PowerFactory has one limit)."""
        return self.normalValue

    @value.setter
    def value(self, value: float) -> None:
        """Set the limit (`vmax` or `vmin` = value / `uknom`)."""
        self.normalValue = value
