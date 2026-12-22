"""CIM package Production: `GeneratingUnit` (of synchronous machines) and `PowerElectronicsUnit` (behind a `PowerElectronicsConnection`).

The mapping follows PowerFactory's own CGMES 3.0 export (checked against it in `tests/cim/test_cim_export.py`).
"""

from __future__ import annotations

from typing import Literal

from powfacpy.cim.base import cim_attribute
from powfacpy.cim.core import DerivedIdentity, Equipment
from powfacpy.cim.wires import _actual, _per_unit, _total
from powfacpy.exceptions import PFInterfaceError

BatteryStateKind = Literal["discharging", "full", "waiting", "charging", "empty"]

#: CIM class of the generating unit by PowerFactory plant category (`aCategory`), as PowerFactory exports it. Other categories (e.g. "othg", "dies", "pv", "stor", "waste", "fc") are exported as plain `GeneratingUnit`.
GENERATING_UNIT_CLASSES: dict[str, str] = {
    "coal": "ThermalGeneratingUnit",
    "oil": "ThermalGeneratingUnit",
    "gas": "ThermalGeneratingUnit",
    "bgas": "ThermalGeneratingUnit",
    "peat": "ThermalGeneratingUnit",
    "nuc": "NuclearGeneratingUnit",
    "hydr": "HydroGeneratingUnit",
    "pump": "HydroGeneratingUnit",
    "wgen": "WindGeneratingUnit",
    "sol": "SolarGeneratingUnit",
}

_MOTOR = 1


class _ActivePowerLimits(DerivedIdentity, Equipment):
    """Shared helpers of the units whose active power limits are the element's operational limits (`Pmin_uc`, `Pmax_uc`) capped by its rating (`P_max`)."""

    __slots__ = ()

    def _upper(self) -> float:
        """Upper active power limit per unit in the element's power unit: the operational limit `Pmax_uc`, capped by the rating `P_max` (which includes the rating factor; 0 for a condenser)."""
        return min(self._obj.Pmax_uc, self._obj.P_max)

    def _set_upper(self, value: float) -> None:
        """Set the operational upper limit per unit (`Pmax_uc`) in the element's power unit.

        Raises:
            PFInterfaceError: If `value` exceeds the rating `P_max` (the export would cap it).
        """
        if value > self._obj.P_max:
            raise PFInterfaceError(
                f"'{self._obj.loc_name}': {_total(self._obj, value)} MW exceeds the active power rating ({_total(self._obj, self._obj.P_max)} MW)."
            )
        minimum, _ = self._wrapper.get_active_power_operational_limits()
        self._wrapper.set_active_power_operational_limits(minimum, value)

    def _set_lower(self, value: float) -> None:
        """Set the operational lower limit per unit (`Pmin_uc`) in the element's power unit."""
        _, maximum = self._wrapper.get_active_power_operational_limits()
        self._wrapper.set_active_power_operational_limits(value, maximum)


class GeneratingUnit(_ActivePowerLimits):
    """A single or set of synchronous machines converting mechanical power into alternating-current power.

    PowerFactory keeps the generating unit's data on the machine element (`ElmSym`), so this is a view on the same element as the machine's `SynchronousMachine` view. Its CIM class (`cim_class`) follows the plant category, see `GENERATING_UNIT_CLASSES`.

    The operating limits are in generator orientation; for a motor (`i_mot` 1), whose PowerFactory limits are the power it draws, they are negated (so `maxOperatingP` is minus the minimum power drawn).
    """

    __slots__ = ()

    @property
    def cim_class(self) -> str:
        """The CIM class PowerFactory exports the unit as, by plant category (`aCategory`, see `GENERATING_UNIT_CLASSES`)."""
        category = self._obj.aCategory if self._obj.HasAttribute("aCategory") else None
        return GENERATING_UNIT_CLASSES.get(category, "GeneratingUnit")

    @property
    def _is_motor(self) -> bool:
        """Whether the machine is a motor (`i_mot` 1)."""
        return self._obj.i_mot == _MOTOR

    @cim_attribute("EQ", "MW", source="min(Pmax_uc, P_max) * ngnum (motor: -Pmin_uc * ngnum)")
    def maxOperatingP(self) -> float:
        """Maximum active power of all parallel units: the operational limit, capped by the rating. Setting it above the rating raises."""
        n = self._obj.ngnum
        return -self._obj.Pmin_uc * n if self._is_motor else self._upper() * n

    @maxOperatingP.setter
    def maxOperatingP(self, value: float) -> None:
        """Set the maximum active power of all parallel units (for a motor: the negated minimum power drawn)."""
        n = self._obj.ngnum
        if self._is_motor:
            self._set_lower(-value / n)
        else:
            self._set_upper(value / n)

    @cim_attribute("EQ", "MW", source="Pmin_uc * ngnum (motor: -min(Pmax_uc, P_max) * ngnum)")
    def minOperatingP(self) -> float:
        """Minimum active power of all parallel units (operational limit)."""
        n = self._obj.ngnum
        return -self._upper() * n if self._is_motor else self._obj.Pmin_uc * n

    @minOperatingP.setter
    def minOperatingP(self, value: float) -> None:
        """Set the minimum active power of all parallel units (for a motor: the negated maximum power drawn)."""
        n = self._obj.ngnum
        if self._is_motor:
            self._set_upper(-value / n)
        else:
            self._set_lower(value / n)


class PowerElectronicsUnit(_ActivePowerLimits):
    """A generating or storage unit connected to the network through a `PowerElectronicsConnection` (PV array, wind turbine, battery).

    PowerFactory keeps the unit's data on the converter element (`ElmGenstat`, `ElmPvsys`), so this is a view on the same element as its `PowerElectronicsConnection` view. The subclass (and so the CIM class) follows the plant category, see `POWER_ELECTRONICS_UNIT_CLASSES`. For `ElmPvsys` the view converts from kW.
    """

    __slots__ = ()

    @cim_attribute("EQ", "MW", source="min(Pmax_uc, P_max) * ngnum")
    def maxP(self) -> float:
        """Maximum active power of all parallel units: the operational limit, capped by the rating. Setting it above the rating raises."""
        return _total(self._obj, self._upper())

    @maxP.setter
    def maxP(self, value: float) -> None:
        """Set the maximum active power of all parallel units (`Pmax_uc` = value / `ngnum`)."""
        self._set_upper(_per_unit(self._obj, value))

    @cim_attribute("EQ", "MW", source="Pmin_uc * ngnum")
    def minP(self) -> float:
        """Minimum active power of all parallel units (operational limit)."""
        return _total(self._obj, self._obj.Pmin_uc)

    @minP.setter
    def minP(self, value: float) -> None:
        """Set the minimum active power of all parallel units (`Pmin_uc` = value / `ngnum`)."""
        self._set_lower(_per_unit(self._obj, value))


class PhotoVoltaicUnit(PowerElectronicsUnit):
    """A photovoltaic device or an aggregation of such devices (plant category "pv")."""

    __slots__ = ()


class PowerElectronicsWindUnit(PowerElectronicsUnit):
    """A wind generating unit connected through power electronics (plant category "wgen")."""

    __slots__ = ()


class BatteryUnit(PowerElectronicsUnit):
    """An electrochemical energy storage unit (plant category "stor").

    The rated and stored energy (`ratedE`, `storedE`) are not provided: `ElmGenstat` has no energy data, PowerFactory exports 0 for both.
    """

    __slots__ = ()

    @cim_attribute("SSH", source="pgini_a")
    def batteryState(self) -> BatteryStateKind:
        """State of the battery as PowerFactory exports it, from the actual active power dispatch (`pgini_a`): "discharging" when feeding the network, "charging" when consuming, "empty" at zero power."""
        dispatch = _actual(self._obj, "pgini")
        if dispatch > 0:
            return "discharging"
        if dispatch < 0:
            return "charging"
        return "empty"


#: View class of the power electronics unit by PowerFactory plant category (`aCategory`), as PowerFactory exports it. For other categories (e.g. "othg", "fc") PowerFactory exports no unit.
POWER_ELECTRONICS_UNIT_CLASSES: dict[str, type[PowerElectronicsUnit]] = {
    "pv": PhotoVoltaicUnit,
    "wgen": PowerElectronicsWindUnit,
    "stor": BatteryUnit,
}
