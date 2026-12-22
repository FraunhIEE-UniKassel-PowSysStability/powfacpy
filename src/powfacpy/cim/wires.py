"""CIM package Wires: `RegulatingCondEq`, `RegulatingControl`, `RotatingMachine`, `SynchronousMachine`, `PowerElectronicsConnection`, `EnergyConsumer`, `BusbarSection`, `Junction`, `PowerTransformer`, `PowerTransformerEnd`, `RatioTapChanger`, `TapChangerControl`.

Power flows follow the CGMES load sign convention: positive values flow from the network into the equipment, so a generator feeding the grid has a negative `p`. PowerFactory's dispatch (`pgini`, `qgini`) is per parallel unit and, for a generator, in generator orientation; the views convert both. Powers are in MW/Mvar/MVA; `ElmPvsys` stores kW/kvar/kVA, which the views convert.

Like PowerFactory's export, the views read the actual dispatch (`pgini_a`, `qgini_a`, `cosgini_a`): the input value modified by characteristics assigned to it. The setters write the input value (`pgini`, ...), so with a characteristic assigned the view still shows the characteristic's value afterwards.

The mapping follows PowerFactory's own CGMES 3.0 export (checked against it in `tests/cim/test_cim_export.py`).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Literal

from powfacpy.cim.base import CimAttribute, cim_attribute
from powfacpy.cim.core import BaseVoltage, ConductingEquipment, Connector, DerivedIdentity, PowerSystemResource
from powfacpy.exceptions import PFInterfaceError

if TYPE_CHECKING:
    from powfacpy.cim.dynamics import SynchronousMachineTimeConstantReactance
    from powfacpy.cim.load_model import LoadResponseCharacteristic
    from powfacpy.cim.production import GeneratingUnit, PowerElectronicsUnit

SynchronousMachineKind = Literal[
    "generator",
    "condenser",
    "generatorOrCondenser",
    "motor",
    "generatorOrMotor",
    "motorOrCondenser",
    "generatorOrCondenserOrMotor",
]
SynchronousMachineOperatingMode = Literal["generator", "condenser", "motor"]
WindingConnection = Literal["D", "Y", "Z", "Yn", "Zn", "A", "I"]
RegulatingControlModeKind = Literal[
    "voltage", "activePower", "reactivePower", "currentFlow", "admittance", "timeScheduled", "temperature", "powerFactor"
]

#: PowerFactory `i_mot` codes of `ElmSym` ("Generator/Motor").
_GENERATOR, _MOTOR, _CONDENSER = 0, 1, 2
_OPERATING_MODES: dict[int, SynchronousMachineOperatingMode] = {_GENERATOR: "generator", _MOTOR: "motor", _CONDENSER: "condenser"}

#: CIM regulating control mode of a PowerFactory local controller (`av_mode`); all other controlling modes (voltage or current droop, Q(P) and Q(V) characteristics) are exported as "reactivePower". "constq" (constant Q) has no regulating control.
_CONTROL_MODES: dict[str, RegulatingControlModeKind] = {"constv": "voltage", "constc": "powerFactor"}
_UNIT_MULTIPLIERS = {"voltage": "k", "reactivePower": "M", "powerFactor": "none"}


def _load_sign(obj: Any) -> float:
    """Factor from PowerFactory's dispatch (`pgini`, `qgini`) to the CGMES load sign convention: a motor's dispatch is already the power it draws (+1), a generator's, condenser's or converter's the power it supplies (-1).

    Args:
        obj: The PowerFactory element (`i_mot`, if it has one, gives its usage).

    Returns:
        float: +1.0 or -1.0.
    """
    return 1.0 if obj.HasAttribute("i_mot") and obj.i_mot == _MOTOR else -1.0


def _power_scale(obj: Any) -> float:
    """Factor from the element's power unit to MW/Mvar/MVA: 1e-3 for `ElmPvsys` (kW/kvar/kVA), else 1.

    Args:
        obj: The PowerFactory element.

    Returns:
        float: The factor.
    """
    return 1e-3 if obj.GetClassName() == "ElmPvsys" else 1.0


def _actual(obj: Any, name: str) -> float:
    """The actual value of a dispatch input (e.g. `pgini_a` for `pgini`): the input modified by characteristics assigned to it, as PowerFactory exports it. Falls back to the input if the element has no actual value.

    Args:
        obj: The PowerFactory element.

        name: The input attribute (`pgini`, `qgini`, `cosgini`).

    Returns:
        float: The actual value.
    """
    actual = f"{name}_a"
    return obj.GetAttribute(actual) if obj.HasAttribute(actual) else obj.GetAttribute(name)


def _total(obj: Any, value: float) -> float:
    """Convert a per-unit power of the element (one of its `ngnum` parallel units, in the element's power unit) to the total of all units in MW/Mvar/MVA."""
    return value * obj.ngnum * _power_scale(obj)


def _per_unit(obj: Any, total: float) -> float:
    """Convert a total power of all parallel units in MW/Mvar/MVA to the per-unit power in the element's power unit (inverse of `_total`)."""
    return total / (obj.ngnum * _power_scale(obj))


def _load_sign_power(obj: Any, name: str) -> float:
    """The actual dispatch `name` (`pgini`, `qgini`) of all parallel units in MW/Mvar, in the CGMES load sign convention. A zero dispatch gives 0.0, not -0.0.

    Args:
        obj: The PowerFactory element.

        name: The dispatch input attribute, "pgini" or "qgini".

    Returns:
        float: The power.
    """
    return _load_sign(obj) * _total(obj, _actual(obj, name)) + 0.0


def _reactive_power_limit(attr: str, doc: str) -> CimAttribute:
    """A reactive power limit (`maxQ`, `minQ`) of all parallel units from the element's own limit `attr` (`cQ_max`, `cQ_min`), in generator orientation as in CGMES; setting it switches the limits to the element's own (not the type's).

    Args:
        attr: The PowerFactory limit attribute, "cQ_max" or "cQ_min".

        doc: The docstring of the attribute.

    Returns:
        CimAttribute: The read/write attribute (EQ profile, Mvar).
    """

    def fget(self) -> float:
        """The limit of all parallel units."""
        return _total(self._obj, self._obj.GetAttribute(attr))

    def fset(self, value: float) -> None:
        """Set the limit (`attr` = value / `ngnum`)."""
        minimum, maximum = self._wrapper.get_reactive_power_operational_limits()
        limit = _per_unit(self._obj, value)
        if attr == "cQ_max":
            self._wrapper.set_reactive_power_operational_limits(minimum, limit)
        else:
            self._wrapper.set_reactive_power_operational_limits(limit, maximum)

    return CimAttribute(fget, fset, doc=doc, profile="EQ", unit="Mvar", source=f"{attr} * ngnum")


class RegulatingCondEq(ConductingEquipment):
    """Equipment that can regulate a quantity (voltage, reactive power, power factor) through a regulating control."""

    __slots__ = ()

    @cim_attribute("SSH", source="av_mode != 'constq'")
    def controlEnabled(self) -> bool:
        """Whether the regulating control is enabled: True unless the local controller is constant reactive power (`av_mode` "constq")."""
        return self._obj.av_mode != "constq"

    @property
    def RegulatingControl(self) -> RegulatingControl | None:
        """The regulating control, or None if the control is not enabled. PowerFactory has no separate object for it: it is a view on the same element."""
        return RegulatingControl(self._wrapper) if self.controlEnabled else None


class RegulatingControl(DerivedIdentity, PowerSystemResource):
    """The control of a regulating equipment (`RegulatingCondEq.RegulatingControl`): its mode and target value, from the element's local controller and dispatch.

    PowerFactory keeps this data on the element, so the view reads and writes the element.
    """

    __slots__ = ()

    @cim_attribute("EQ", source="av_mode")
    def mode(self) -> RegulatingControlModeKind:
        """"voltage" for voltage control (`av_mode` "constv"), "powerFactor" for power factor control ("constc"), else "reactivePower" (droops and characteristics)."""
        return _CONTROL_MODES.get(self._obj.av_mode, "reactivePower")

    @cim_attribute("SSH")
    def enabled(self) -> bool:
        """Always True: the view exists only for an enabled control (see `RegulatingCondEq.RegulatingControl`)."""
        return True

    @cim_attribute("SSH")
    def discrete(self) -> bool:
        """Always False: the control of a machine is continuous."""
        return False

    @cim_attribute("SSH", source="usetp * bus1.cterm.uknom | cosgini_a (negative if pf_recap) | -qgini_a * ngnum")
    def targetValue(self) -> float:
        """Target value in the unit of `targetValueUnitMultiplier`: the voltage setpoint in kV (`usetp` times the nominal voltage of the element's terminal), the power factor (`cosgini`, negative if capacitive, `pf_recap` 1) or the reactive power in Mvar (of all parallel units, load sign convention like `RotatingMachine.q`)."""
        mode = self.mode
        obj = self._obj
        if mode == "voltage":
            return obj.usetp * obj.bus1.cterm.uknom
        if mode == "powerFactor":
            return -_actual(obj, "cosgini") if obj.pf_recap else _actual(obj, "cosgini")
        return _load_sign_power(obj, "qgini")

    @targetValue.setter
    def targetValue(self, value: float) -> None:
        """Set the voltage setpoint (kV) or the power factor (negative for capacitive); raises `PFInterfaceError` for a reactive power control."""
        mode = self.mode
        if mode == "voltage":
            self._obj.usetp = value / self._obj.bus1.cterm.uknom
        elif mode == "powerFactor":
            self._obj.cosgini = abs(value)
            self._obj.pf_recap = 1 if value < 0 else 0
        else:
            raise PFInterfaceError(f"'{self._obj.loc_name}': setting the target value of a '{mode}' control is not supported.")

    @cim_attribute("SSH")
    def targetValueUnitMultiplier(self) -> str:
        """Unit multiplier of `targetValue`: "k" (kV) for voltage, "M" (Mvar) for reactive power, "none" for power factor."""
        return _UNIT_MULTIPLIERS[self.mode]


class RotatingMachine(RegulatingCondEq):
    """A rotating machine whose shaft is driven or drives."""

    __slots__ = ()

    @property
    def _type(self) -> Any:
        """The machine type (`typ_id`)."""
        return self._obj.typ_id

    @property
    def _usage(self) -> int:
        """PowerFactory `i_mot`: 0 generator, 1 motor, 2 condenser."""
        return self._obj.i_mot

    @cim_attribute("EQ", "MVA", source="typ_id.sgn * ngnum")
    def ratedS(self) -> float:
        """Rated apparent power of all parallel machines. Setting it changes the machine type (raises if the type is shared, see `make_type_private` of the wrapper)."""
        return self._wrapper.rated_apparent_power

    @ratedS.setter
    def ratedS(self, value: float) -> None:
        """Set the rated apparent power of all parallel machines (type `sgn` = value / `ngnum`)."""
        self._wrapper.set_rated_apparent_power(value)

    @cim_attribute("EQ", "kV", source="typ_id.ugn")
    def ratedU(self) -> float:
        """Rated line-to-line voltage. Setting it changes the machine type (raises if the type is shared)."""
        return self._type.ugn

    @ratedU.setter
    def ratedU(self, value: float) -> None:
        """Set the rated voltage of the machine type (`ugn`)."""
        self._wrapper._writable_type(copy_shared_type=False).ugn = value

    @cim_attribute("EQ", source="typ_id.cosn")
    def ratedPowerFactor(self) -> float:
        """Rated power factor. Setting it changes the machine type (raises if the type is shared)."""
        return self._type.cosn

    @ratedPowerFactor.setter
    def ratedPowerFactor(self, value: float) -> None:
        """Set the rated power factor of the machine type (`cosn`)."""
        self._wrapper._writable_type(copy_shared_type=False).cosn = value

    @cim_attribute("SSH", "MW", source="-pgini_a * ngnum (generator), pgini_a * ngnum (motor), 0 (condenser)")
    def p(self) -> float:
        """Active power of all parallel machines, load sign convention: negative for a generator, positive for a motor (whose `pgini` is the power it draws), 0 for a condenser. Setting it widens the active power operational limits if needed."""
        if self._usage == _CONDENSER:
            return 0.0
        return _load_sign_power(self._obj, "pgini")

    @p.setter
    def p(self, value: float) -> None:
        """Set the active power dispatch (`pgini`) from the load-sign total; raises `PFInterfaceError` for a condenser."""
        if self._usage == _CONDENSER:
            raise PFInterfaceError(f"'{self._obj.loc_name}' is a condenser: its active power is 0.")
        self._wrapper.set_power_dispatch(_load_sign(self._obj) * value / self._obj.ngnum)

    @cim_attribute("SSH", "Mvar", source="-qgini_a * ngnum (motor: qgini_a * ngnum)")
    def q(self) -> float:
        """Reactive power of all parallel machines, load sign convention (negative when supplying reactive power to the network; a motor's `qgini` is already in that orientation). Setting it switches the input mode to P/Q (`mode_inp` "PQ") and widens the reactive power operational limits if needed."""
        return _load_sign_power(self._obj, "qgini")

    @q.setter
    def q(self, value: float) -> None:
        """Set the reactive power dispatch (`qgini`) from the load-sign total."""
        self._wrapper.set_power_dispatch(self._obj.pgini, _load_sign(self._obj) * value / self._obj.ngnum)

    @property
    def GeneratingUnit(self) -> GeneratingUnit:
        """The generating unit the machine belongs to. PowerFactory has no separate object for it: it is a view on the same element."""
        from powfacpy.cim.production import GeneratingUnit

        return GeneratingUnit(self._wrapper)


class SynchronousMachine(RotatingMachine):
    """An electromechanical device that operates with the shaft rotating synchronously with the network (`ElmSym`)."""

    __slots__ = ()

    @cim_attribute("EQ", source="i_mot, Pmin_uc, outServPzero")
    def type(self) -> SynchronousMachineKind:
        """Kind of machine: "motor" or "condenser" by the element's usage (`i_mot`); a generator whose minimum active power (`Pmin_uc`) is 0 and that is not switched off at zero active power (`outServPzero`) can also run as a condenser ("generatorOrCondenser"), otherwise "generator"."""
        usage = self._usage
        if usage == _MOTOR:
            return "motor"
        if usage == _CONDENSER:
            return "condenser"
        return "generatorOrCondenser" if self._obj.Pmin_uc <= 0 and not self._obj.outServPzero else "generator"

    @cim_attribute("SSH", source="i_mot, pgini_a")
    def operatingMode(self) -> SynchronousMachineOperatingMode:
        """Current mode of operation, from the element's usage (`i_mot`): "generator", "motor" or "condenser". As in PowerFactory's export, a generator that can run as a condenser (`type` "generatorOrCondenser") is in condenser mode while its actual active power dispatch (`pgini_a`) is 0."""
        if self._usage == _GENERATOR and _actual(self._obj, "pgini") == 0 and self.type == "generatorOrCondenser":
            return "condenser"
        return _OPERATING_MODES[self._usage]

    @operatingMode.setter
    def operatingMode(self, value: SynchronousMachineOperatingMode) -> None:
        """Set the element's usage (`i_mot`); raises `PFInterfaceError` for an unknown mode. A generator with zero dispatch still reads "condenser" afterwards (see the getter)."""
        codes = {mode: code for code, mode in _OPERATING_MODES.items()}
        if value not in codes:
            raise PFInterfaceError(f"Unknown operating mode {value!r}; expected one of {sorted(codes)}.")
        self._obj.i_mot = codes[value]

    @cim_attribute("SSH", source="ip_ctrl")
    def referencePriority(self) -> int:
        """Priority as the reference (slack) machine: 1 if the element is the reference machine (`ip_ctrl`), else 0 (not a reference). Setting a value > 0 makes it the reference machine."""
        return 1 if self._obj.ip_ctrl else 0

    @referencePriority.setter
    def referencePriority(self, value: int) -> None:
        """Make the element the reference machine (value > 0) or not (0)."""
        self._obj.ip_ctrl = 1 if value > 0 else 0

    maxQ = _reactive_power_limit("cQ_max", "Maximum reactive power limit of all parallel machines (generator orientation, as in CGMES). Setting it switches the limits to the element's own (not the type's).")
    minQ = _reactive_power_limit("cQ_min", "Minimum reactive power limit of all parallel machines (generator orientation, as in CGMES). Setting it switches the limits to the element's own (not the type's).")

    @property
    def SynchronousMachineDynamics(self) -> SynchronousMachineTimeConstantReactance:
        """The dynamic model of the machine (DY profile), from its machine type. PowerFactory exports it as a `SynchronousMachineTimeConstantReactance`; the view reads and writes the machine and its type."""
        from powfacpy.cim.dynamics import SynchronousMachineTimeConstantReactance

        return SynchronousMachineTimeConstantReactance(self._wrapper)


class PowerElectronicsConnection(RegulatingCondEq):
    """A connection to the AC network for energy production or consumption that uses power electronics rather than rotating machines (`ElmGenstat`, `ElmPvsys`).

    The power electronics units behind the connection (PV array, wind turbine, battery) are given by `PowerElectronicsUnit`. PowerFactory keeps all data on the element; for `ElmPvsys` the views convert from kW/kvar/kVA.
    """

    __slots__ = ()

    @cim_attribute("EQ", "MVA", source="sgn * ngnum")
    def ratedS(self) -> float:
        """Rated apparent power of all parallel units (inverters)."""
        return _total(self._obj, self._obj.sgn)

    @ratedS.setter
    def ratedS(self, value: float) -> None:
        """Set the rated apparent power of all parallel units (`sgn` = value / `ngnum`)."""
        self._wrapper.set_rated_apparent_power(value / _power_scale(self._obj))

    @cim_attribute("EQ", "kV", source="bus1.cterm.uknom")
    def ratedU(self) -> float:
        """Rated voltage: the nominal voltage of the element's terminal (the element has no rated voltage of its own)."""
        return self._obj.bus1.cterm.uknom

    maxQ = _reactive_power_limit("cQ_max", "Maximum reactive power limit of all parallel units (generator orientation, as in CGMES).")
    minQ = _reactive_power_limit("cQ_min", "Minimum reactive power limit of all parallel units (generator orientation, as in CGMES).")

    @cim_attribute("SSH", "MW", source="-pgini_a * ngnum")
    def p(self) -> float:
        """Active power of all parallel units, load sign convention: negative when feeding the network, positive when consuming (e.g. a charging battery). Setting it widens the active power operational limits if needed."""
        return _load_sign_power(self._obj, "pgini")

    @p.setter
    def p(self, value: float) -> None:
        """Set the active power dispatch (`pgini`) from the load-sign total."""
        self._wrapper.set_power_dispatch(_load_sign(self._obj) * _per_unit(self._obj, value))

    @cim_attribute("SSH", "Mvar", source="-qgini_a * ngnum")
    def q(self) -> float:
        """Reactive power of all parallel units, load sign convention (negative when supplying reactive power to the network). Setting it switches the input mode to P/Q (`mode_inp` "PQ") and widens the reactive power operational limits if needed."""
        return _load_sign_power(self._obj, "qgini")

    @q.setter
    def q(self, value: float) -> None:
        """Set the reactive power dispatch (`qgini`) from the load-sign total."""
        self._wrapper.set_power_dispatch(self._obj.pgini, _load_sign(self._obj) * _per_unit(self._obj, value))

    @property
    def PowerElectronicsUnit(self) -> PowerElectronicsUnit | None:
        """The power electronics unit behind the connection, by plant category (see `POWER_ELECTRONICS_UNIT_CLASSES`), or None for other categories (PowerFactory exports no unit for them). PowerFactory has no separate object for it: it is a view on the same element."""
        from powfacpy.cim.production import POWER_ELECTRONICS_UNIT_CLASSES

        category = self._obj.aCategory if self._obj.HasAttribute("aCategory") else None
        unit_class = POWER_ELECTRONICS_UNIT_CLASSES.get(category)
        return unit_class(self._wrapper) if unit_class is not None else None


#: Input modes of `ElmLod` (`mode_inp`) in which the active power `plini` is an input; in the others it is derived from other inputs.
_LOAD_MODES_WITH_P_INPUT = ("DEF", "PC")


class EnergyConsumer(ConductingEquipment):
    """A generic user of energy at a point of the network: a load (`ElmLod`).

    PowerFactory exports a load as a `ConformLoad` (adjusted by load scaling) or a `NonConformLoad` (not adjusted, `i_scale` 0), the subclasses the `cim` property of `powfacpy.pf_classes.elm.lod.Load` returns. Its voltage dependence is given by `LoadResponse`.
    """

    __slots__ = ()

    @cim_attribute("SSH", "MW", source="plini_a")
    def p(self) -> float:
        """Active power drawn from the network (load sign convention: positive when consuming). It is the actual value (`plini_a`), as PowerFactory exports it: the input modified by the load's scaling factor (`scale0`), the scaling of its zone and characteristics assigned to it; for an unbalanced load the sum of the phases. Setting it writes the input `plini` (see the setter)."""
        return self._obj.plini_a + 0.0

    @p.setter
    def p(self, value: float) -> None:
        """Set the active power input (`plini`). With input mode P, cos(phi) ("PC") the power factor is kept; in modes without an active power input the mode is switched to P, Q ("DEF"), keeping the reactive power. Raises `PFInterfaceError` for an unbalanced load (its phase powers are the inputs)."""
        obj = self._unbalanced_check()
        if obj.mode_inp not in _LOAD_MODES_WITH_P_INPUT:
            reactive_power = obj.qlini
            obj.mode_inp = "DEF"
            obj.qlini = reactive_power
        obj.plini = value

    @cim_attribute("SSH", "Mvar", source="qlini_a")
    def q(self) -> float:
        """Reactive power drawn from the network (load sign convention: positive for an inductive load, negative for a capacitive one). The actual value (`qlini_a`), like `p`. Setting it writes the input `qlini` (see the setter)."""
        return self._obj.qlini_a + 0.0

    @q.setter
    def q(self, value: float) -> None:
        """Set the reactive power input (`qlini`), switching the input mode to P, Q ("DEF") and keeping the active power. Raises `PFInterfaceError` for an unbalanced load."""
        obj = self._unbalanced_check()
        if obj.mode_inp != "DEF":
            active_power = obj.plini
            obj.mode_inp = "DEF"
            obj.plini = active_power
        obj.qlini = value

    def _unbalanced_check(self) -> Any:
        """The load, after checking that it is balanced (the setters cannot distribute a power over the phases of an unbalanced load).

        Returns:
            Any: The PowerFactory load.
        """
        obj = self._obj
        if obj.i_sym:
            raise PFInterfaceError(f"'{obj.loc_name}' is an unbalanced load: set the powers of its phases (plinir, qlinir, ...).")
        return obj

    @property
    def LoadResponse(self) -> LoadResponseCharacteristic:
        """The voltage dependence of the load, from its load type (`TypLod`); constant impedance for a load without a type, as PowerFactory exports it."""
        from powfacpy.cim.load_model import LoadResponseCharacteristic

        return LoadResponseCharacteristic(self._wrapper)


class BusbarSection(DerivedIdentity, Connector):
    """A conductor of negligible impedance that connects other equipment within a substation: a busbar terminal (`ElmTerm`, `iUsage` 0). PowerFactory derives its mRID; the terminal itself is the `ConnectivityNode`."""

    __slots__ = ()


class Junction(DerivedIdentity, Connector):
    """A point where one or more conducting equipment are connected with zero resistance: a junction terminal (`ElmTerm`, `iUsage` 1). PowerFactory derives its mRID; the terminal itself is the `ConnectivityNode`."""

    __slots__ = ()


#: View class of the equipment a terminal represents, by its usage (`ElmTerm.iUsage`). PowerFactory exports none for internal nodes (2).
CONNECTOR_CLASSES: dict[int, type[Connector]] = {0: BusbarSection, 1: Junction}

#: CIM winding connection of a PowerFactory vector group side (`TypTr2.tr2cn_h`, `tr2cn_l`).
_WINDING_CONNECTIONS: dict[str, WindingConnection] = {"Y": "Y", "YN": "Yn", "Z": "Z", "ZN": "Zn", "D": "D"}


class PowerTransformer(ConductingEquipment):
    """An electrical device of two or more coupled windings: a two-winding transformer (`ElmTr2`).

    Its windings are the two `PowerTransformerEnd` (1: HV side, 2: LV side), which carry the rating, the impedance and the tap changer. PowerFactory keeps all data on the element and its type (`TypTr2`); setters that change the type raise if it is shared with other transformers (see `make_type_private` of the wrapper).
    """

    __slots__ = ()

    @cim_attribute("EQ", source="ntnum > 1", declared_by="Equipment")
    def aggregate(self) -> bool:
        """Whether the transformer stands for several parallel transformers (`ntnum` > 1). PowerFactory omits the attribute when False."""
        return self._obj.ntnum > 1

    @property
    def PowerTransformerEnd(self) -> tuple[PowerTransformerEnd, PowerTransformerEnd]:
        """The two windings: end 1 on the HV side, end 2 on the LV side."""
        return PowerTransformerEnd(self._wrapper, 1), PowerTransformerEnd(self._wrapper, 2)


class TransformerEnd(DerivedIdentity):
    """A winding of a transformer, connected at one of its terminals."""

    __slots__ = ("_end",)

    def __init__(self, wrapper: Any, end: int) -> None:
        """Create the view of winding `end` (1: HV side, 2: LV side) of a transformer wrapper."""
        super().__init__(wrapper)
        self._end = end

    @property
    def _type(self) -> Any:
        """The transformer type (`typ_id`)."""
        return self._obj.typ_id

    @property
    def _side(self) -> str:
        """Suffix of the type attributes of this winding: "h" (HV) or "l" (LV)."""
        return "h" if self._end == 1 else "l"

    def _writable_type(self) -> Any:
        """The transformer type, for writing (raises if it is shared, see the wrapper's `make_type_private`)."""
        return self._wrapper._writable_type(copy_shared_type=False)

    @cim_attribute("EQ")
    def endNumber(self) -> int:
        """Number of the winding: 1 for the HV side, 2 for the LV side."""
        return self._end

    @property
    def BaseVoltage(self) -> BaseVoltage:
        """The base voltage of the winding: that of the terminal it is connected to."""
        bus = self._obj.bushv if self._end == 1 else self._obj.buslv
        return BaseVoltage(_TerminalHandle(bus.cterm))

    @property
    def RatioTapChanger(self) -> RatioTapChanger | None:
        """The ratio tap changer of the winding, if the transformer type has a tap changer (`itapch`) of the ratio kind (`tapchtype` 0) on this side (`tap_side`) with more than one tap position (`ntpmn` < `ntpmx`), else None. Phase shifting tap changers are not mapped."""
        t = self._type
        if not t.itapch or t.tapchtype != 0 or t.tap_side + 1 != self._end or t.ntpmn == t.ntpmx:
            return None
        return RatioTapChanger(self._wrapper, self._end)


class _TerminalHandle:
    """Minimal stand-in of a wrapper for views that only read a PowerFactory object (`_obj`), e.g. the `BaseVoltage` of a transformer winding's terminal."""

    __slots__ = ("_obj",)

    def __init__(self, obj: Any) -> None:
        """Hold the PowerFactory object `obj`."""
        self._obj = obj


class PowerTransformerEnd(TransformerEnd):
    """A winding of a power transformer (`PowerTransformer.PowerTransformerEnd`).

    As PowerFactory exports it, the series impedance (`r`, `x`) and the magnetising admittance (`g`, `b`) of the whole transformer are on end 1 (HV side) in ohm and siemens, referred to its rated voltage and to the rating of all parallel transformers; end 2 has zeros.
    """

    __slots__ = ()

    @property
    def _rated_s(self) -> float:
        """Rated apparent power of all parallel transformers [MVA]."""
        return self._type.strn * self._obj.ntnum

    @property
    def _z_base(self) -> float:
        """Impedance base of end 1 [ohm]: HV rated voltage squared over the rated power of all parallel transformers."""
        return self._type.utrn_h**2 / self._rated_s

    def _check_end_1(self, name: str) -> None:
        """Raise `PFInterfaceError` if this is not end 1, which carries the impedance and admittance of the transformer."""
        if self._end != 1:
            raise PFInterfaceError(f"'{self._obj.loc_name}': {name} of end 2 is always 0; set it on end 1 (HV side).")

    def _set_type_attribute(self, attr: str, value: float) -> None:
        """Write a type attribute and check that PowerFactory kept it.

        Raises:
            PFInterfaceError: If the type is shared, or PowerFactory did not take the value (some type attributes are derived and cannot be written, see `TransformerTwoWinding`).
        """
        transformer_type = self._writable_type()
        transformer_type.SetAttribute(attr, value)
        if not math.isclose(transformer_type.GetAttribute(attr), value, rel_tol=1e-5, abs_tol=1e-12):
            raise PFInterfaceError(f"'{self._obj.loc_name}': PowerFactory did not accept {attr} = {value} on the transformer type.")

    @cim_attribute("EQ", "MVA", source="typ_id.strn * ntnum")
    def ratedS(self) -> float:
        """Rated apparent power of all parallel transformers (the same on both ends). Setting it changes the type (see `TransformerTwoWinding.set_rated_apparent_power`)."""
        return self._rated_s

    @ratedS.setter
    def ratedS(self, value: float) -> None:
        """Set the rated apparent power of all parallel transformers."""
        self._wrapper.set_rated_apparent_power(value)

    @cim_attribute("EQ", "kV", source="typ_id.utrn_h | utrn_l")
    def ratedU(self) -> float:
        """Rated voltage of the winding (`utrn_h` for end 1, `utrn_l` for end 2). Setting it changes the type."""
        return self._type.GetAttribute(f"utrn_{self._side}")

    @ratedU.setter
    def ratedU(self, value: float) -> None:
        """Set the rated voltage of the winding on the type."""
        self._writable_type().SetAttribute(f"utrn_{self._side}", value)

    @cim_attribute("EQ", source="typ_id.tr2cn_h | tr2cn_l")
    def connectionKind(self) -> WindingConnection:
        """Winding connection from the vector group (`tr2cn_h`, `tr2cn_l`): "Y", "Yn", "Z", "Zn" or "D". Setting it changes the type."""
        return _WINDING_CONNECTIONS[self._type.GetAttribute(f"tr2cn_{self._side}").strip()]

    @connectionKind.setter
    def connectionKind(self, value: WindingConnection) -> None:
        """Set the winding connection on the type; raises `PFInterfaceError` for a connection PowerFactory has no code for."""
        codes = {kind: code for code, kind in _WINDING_CONNECTIONS.items()}
        if value not in codes:
            raise PFInterfaceError(f"Unknown winding connection {value!r}; expected one of {sorted(codes)}.")
        self._writable_type().SetAttribute(f"tr2cn_{self._side}", codes[value])

    @cim_attribute("EQ", "ohm", source="typ_id.r1pu * utrn_h**2 / (strn * ntnum)")
    def r(self) -> float:
        """Positive sequence series resistance of the transformer (end 1; 0 on end 2). Setting it writes the type's per-unit resistance `r1pu` (the copper losses follow)."""
        return self._type.r1pu * self._z_base if self._end == 1 else 0.0

    @r.setter
    def r(self, value: float) -> None:
        """Set the series resistance (`r1pu` = value / impedance base)."""
        self._check_end_1("r")
        self._set_type_attribute("r1pu", value / self._z_base)

    @cim_attribute("EQ", "ohm", source="typ_id.x1pu * utrn_h**2 / (strn * ntnum)")
    def x(self) -> float:
        """Positive sequence series reactance of the transformer (end 1; 0 on end 2). Setting it writes the type's per-unit reactance `x1pu` (the short-circuit voltage follows)."""
        return self._type.x1pu * self._z_base if self._end == 1 else 0.0

    @x.setter
    def x(self, value: float) -> None:
        """Set the series reactance (`x1pu` = value / impedance base)."""
        self._check_end_1("x")
        self._set_type_attribute("x1pu", value / self._z_base)

    def _magnetising_admittance(self) -> float:
        """Magnitude of the magnetising admittance of end 1 [S] from the no-load current (`curmg` %)."""
        return self._type.curmg / 100.0 / self._z_base

    @cim_attribute("EQ", "S", source="typ_id.pfe * ntnum / utrn_h**2")
    def g(self) -> float:
        """Magnetising conductance from the no-load losses (`pfe`, kW per transformer) (end 1; 0 on end 2). Setting it keeps `b`."""
        if self._end != 1:
            return 0.0
        return self._type.pfe * 1e-3 * self._obj.ntnum / self._type.utrn_h**2

    @g.setter
    def g(self, value: float) -> None:
        """Set the magnetising conductance (`pfe`), and the no-load current (`curmg`) so that `b` stays."""
        self._check_end_1("g")
        b = self.b
        self._set_type_attribute("pfe", value * self._type.utrn_h**2 * 1e3 / self._obj.ntnum)
        self._set_type_attribute("curmg", math.hypot(value, b) * self._z_base * 100.0)

    @cim_attribute("EQ", "S", source="-sqrt((typ_id.curmg / 100 / z_base)**2 - g**2)")
    def b(self) -> float:
        """Magnetising susceptance (negative: inductive) from the no-load current (`curmg` %) and the conductance (end 1; 0 on end 2). Setting it keeps `g`."""
        if self._end != 1:
            return 0.0
        y, g = self._magnetising_admittance(), self.g
        return 0.0 - math.sqrt(max(y * y - g * g, 0.0))

    @b.setter
    def b(self, value: float) -> None:
        """Set the magnetising susceptance (the no-load current `curmg`); raises `PFInterfaceError` for a positive (capacitive) value."""
        self._check_end_1("b")
        if value > 0:
            raise PFInterfaceError(f"'{self._obj.loc_name}': the magnetising susceptance must not be positive.")
        self._set_type_attribute("curmg", math.hypot(self.g, value) * self._z_base * 100.0)


class TapChanger(DerivedIdentity, PowerSystemResource):
    """A mechanism to change the winding ratio of a transformer: tap changer 1 of the transformer type, on its tap side."""

    __slots__ = ("_end",)

    def __init__(self, wrapper: Any, end: int) -> None:
        """Create the view of the tap changer on winding `end` (1: HV side, 2: LV side) of a transformer wrapper."""
        super().__init__(wrapper)
        self._end = end

    @property
    def _type(self) -> Any:
        """The transformer type (`typ_id`)."""
        return self._obj.typ_id

    def _set_type_attribute(self, attr: str, value: Any) -> None:
        """Write a type attribute (raises if the type is shared, see the wrapper's `make_type_private`)."""
        self._wrapper._writable_type(copy_shared_type=False).SetAttribute(attr, value)

    @cim_attribute("EQ", source="typ_id.ntpmx")
    def highStep(self) -> int:
        """Highest tap position (`ntpmx`). Setting it changes the type."""
        return self._type.ntpmx

    @highStep.setter
    def highStep(self, value: int) -> None:
        """Set the highest tap position on the type."""
        self._set_type_attribute("ntpmx", int(value))

    @cim_attribute("EQ", source="typ_id.ntpmn")
    def lowStep(self) -> int:
        """Lowest tap position (`ntpmn`). Setting it changes the type."""
        return self._type.ntpmn

    @lowStep.setter
    def lowStep(self, value: int) -> None:
        """Set the lowest tap position on the type."""
        self._set_type_attribute("ntpmn", int(value))

    @cim_attribute("EQ", source="typ_id.nntap0")
    def neutralStep(self) -> int:
        """Neutral tap position (`nntap0`), at which the winding has its rated voltage. Setting it changes the type."""
        return self._type.nntap0

    @neutralStep.setter
    def neutralStep(self, value: int) -> None:
        """Set the neutral tap position on the type."""
        self._set_type_attribute("nntap0", int(value))

    @cim_attribute("EQ", "kV", source="typ_id.utrn_h | utrn_l")
    def neutralU(self) -> float:
        """Voltage at the neutral tap position: the rated voltage of the winding."""
        return self._type.utrn_h if self._end == 1 else self._type.utrn_l

    @cim_attribute("EQ", source="nntap")
    def normalStep(self) -> int:
        """Normal tap position: as PowerFactory exports it, the current tap position (`nntap`), see `step`."""
        return self._obj.nntap

    @cim_attribute("EQ", source="ntrcn")
    def ltcFlag(self) -> bool:
        """Whether the tap changer changes taps under load: as PowerFactory exports it, whether automatic tap changing is on (`ntrcn`), see `controlEnabled`."""
        return bool(self._obj.ntrcn)

    @cim_attribute("SSH", source="ntrcn")
    def controlEnabled(self) -> bool:
        """Whether the tap changer is controlled automatically (`ntrcn`)."""
        return bool(self._obj.ntrcn)

    @controlEnabled.setter
    def controlEnabled(self, value: bool) -> None:
        """Switch automatic tap changing on or off (`ntrcn`)."""
        self._obj.ntrcn = 1 if value else 0

    @cim_attribute("SSH", source="nntap")
    def step(self) -> float:
        """Current tap position (`nntap`). Setting it rounds to an integer position (not clamped to the range)."""
        return self._obj.nntap

    @step.setter
    def step(self, value: float) -> None:
        """Set the tap position (`nntap`)."""
        self._obj.nntap = int(round(value))

    @property
    def TapChangerControl(self) -> TapChangerControl | None:
        """The control of the tap changer if it is controlled automatically (`ntrcn`), else None."""
        return TapChangerControl(self._wrapper) if self._obj.ntrcn else None

    @property
    def TransformerEnd(self) -> PowerTransformerEnd:
        """The winding the tap changer is on."""
        return PowerTransformerEnd(self._wrapper, self._end)


class RatioTapChanger(TapChanger):
    """A tap changer that changes the voltage ratio only (`TypTr2.tapchtype` 0)."""

    __slots__ = ()

    @cim_attribute("EQ", "%", source="typ_id.dutap")
    def stepVoltageIncrement(self) -> float:
        """Voltage change per tap step in percent of the neutral voltage (`dutap`). Setting it changes the type."""
        return self._type.dutap

    @stepVoltageIncrement.setter
    def stepVoltageIncrement(self, value: float) -> None:
        """Set the voltage change per tap step on the type."""
        self._set_type_attribute("dutap", value)


#: PowerFactory `ElmTr2.t2ldc`: the controlled node is at the HV side, the LV side or an external branch (`p_cub`).
_CONTROLLED_HV, _CONTROLLED_LV, _CONTROLLED_EXTERNAL = 0, 1, 2


class TapChangerControl(RegulatingControl):
    """The automatic voltage control of a transformer's tap changer (`ElmTr2.ntrcn`): a voltage setpoint (`usetp`) with a deadband (`usp_low` to `usp_up`) at the controlled node (`t2ldc`)."""

    __slots__ = ()

    @property
    def _controlled_terminal(self) -> Any:
        """The terminal whose voltage is controlled: of the HV side, the LV side or the external branch (`t2ldc`, `p_cub`)."""
        location = self._obj.t2ldc
        if location == _CONTROLLED_HV:
            return self._obj.bushv.cterm
        if location == _CONTROLLED_LV:
            return self._obj.buslv.cterm
        return self._obj.p_cub.cterm

    @cim_attribute("EQ")
    def mode(self) -> RegulatingControlModeKind:
        """Always "voltage"."""
        return "voltage"

    @cim_attribute("SSH", source="i_cont")
    def discrete(self) -> bool:
        """Whether the tap changer is modelled with discrete steps (`i_cont` 0) rather than continuously."""
        return not self._obj.i_cont

    @cim_attribute("SSH", "kV", source="usetp * controlled terminal uknom")
    def targetValue(self) -> float:
        """Voltage setpoint at the controlled node: `usetp` times the node's nominal voltage."""
        return self._obj.usetp * self._controlled_terminal.uknom

    @targetValue.setter
    def targetValue(self, value: float) -> None:
        """Set the voltage setpoint (`usetp` = value / nominal voltage), keeping the deadband around it."""
        half_band = (self._obj.usp_up - self._obj.usp_low) / 2.0
        self._obj.usetp = value / self._controlled_terminal.uknom
        self._obj.usp_low, self._obj.usp_up = self._obj.usetp - half_band, self._obj.usetp + half_band

    @cim_attribute("SSH", "kV", source="(usp_up - usp_low) * controlled terminal uknom", declared_by="RegulatingControl")
    def targetDeadband(self) -> float | None:
        """Width of the voltage band in which no tap changes happen: from the lower to the upper voltage bound (`usp_low`, `usp_up`) times the node's nominal voltage. None for a continuous tap changer (`i_cont` 1), which has no deadband (PowerFactory exports none)."""
        if self._obj.i_cont:
            return None
        return (self._obj.usp_up - self._obj.usp_low) * self._controlled_terminal.uknom

    @targetDeadband.setter
    def targetDeadband(self, value: float) -> None:
        """Set the voltage bounds symmetrically around the setpoint."""
        half_band = value / 2.0 / self._controlled_terminal.uknom
        self._obj.usp_low, self._obj.usp_up = self._obj.usetp - half_band, self._obj.usetp + half_band

    @cim_attribute("SSH")
    def targetValueUnitMultiplier(self) -> str:
        """Always "k" (kV)."""
        return "k"
