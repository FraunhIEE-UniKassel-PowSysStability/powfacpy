"""CIM package Dynamics (DY profile): `DynamicsFunctionBlock`, `RotatingMachineDynamics`, `SynchronousMachineDynamics`, `SynchronousMachineDetailed`, `SynchronousMachineTimeConstantReactance`.

PowerFactory exports the dynamic model of an `ElmSym` as a `SynchronousMachineTimeConstantReactance` built from the machine type (`TypSym`). Per-unit values are on the machine's rating. The mapping follows PowerFactory's own CGMES 3.0 export (checked against it in `tests/cim/test_cim_export.py`).

Setters write the machine type and raise if it is shared with other machines (see `make_type_private` of the wrapper).
"""

from __future__ import annotations

from typing import Any, Literal

from powfacpy.cim.base import CimAttribute, cim_attribute
from powfacpy.cim.core import DerivedIdentity

RotorKind = Literal["roundRotor", "salientPole"]


class DynamicsFunctionBlock(DerivedIdentity):
    """Base of the dynamic models."""

    __slots__ = ()

    @property
    def _type(self) -> Any:
        """The machine type (`typ_id`)."""
        return self._obj.typ_id

    def _set_type_attribute(self, attribute: str, value: Any) -> None:
        """Write an attribute of the machine type; raises `PFInterfaceError` if the type is shared."""
        self._wrapper._writable_type(copy_shared_type=False).SetAttribute(attribute, value)

    @cim_attribute("DY", source="c_pmod.loc_name or loc_name")
    def name(self) -> str:
        """Name of the machine's composite model (plant model, `c_pmod`), or of the machine if it has none."""
        frame = self._obj.c_pmod
        return frame.loc_name if frame else self._obj.loc_name

    @cim_attribute("DY")
    def enabled(self) -> bool:
        """Always True."""
        return True


class RotatingMachineDynamics(DynamicsFunctionBlock):
    """Dynamic model of a rotating machine."""

    __slots__ = ()

    @cim_attribute("DY", "s", source="typ_id.h")
    def inertia(self) -> float:
        """Inertia constant H, on the machine's rating."""
        return self._type.h

    @inertia.setter
    def inertia(self, value: float) -> None:
        """Set the inertia constant H of the machine type (`h`)."""
        self._wrapper.set_inertia(value)

    @cim_attribute("DY", "pu", source="typ_id.xl")
    def statorLeakageReactance(self) -> float:
        """Stator leakage reactance xl."""
        return self._type.xl

    @statorLeakageReactance.setter
    def statorLeakageReactance(self, value: float) -> None:
        """Set the stator leakage reactance of the machine type (`xl`)."""
        self._set_type_attribute("xl", value)

    @cim_attribute("DY", "pu", source="typ_id.rstr")
    def statorResistance(self) -> float:
        """Stator resistance rstr."""
        return self._type.rstr

    @statorResistance.setter
    def statorResistance(self, value: float) -> None:
        """Set the stator resistance of the machine type (`rstr`)."""
        self._set_type_attribute("rstr", value)


class SynchronousMachineDynamics(RotatingMachineDynamics):
    """Dynamic model of a synchronous machine."""

    __slots__ = ()


class SynchronousMachineDetailed(SynchronousMachineDynamics):
    """Detailed (standard parameter) synchronous machine model."""

    __slots__ = ()


def _type_reactance(attribute: str, doc: str) -> CimAttribute:
    """A read/write per-unit DY attribute stored on the machine type.

    Args:
        attribute: The `TypSym` attribute, e.g. "xd".

        doc: Docstring of the CIM attribute.

    Returns:
        CimAttribute: The attribute.
    """

    def fget(self) -> float:
        """Read the type attribute."""
        return self._type.GetAttribute(attribute)

    def fset(self, value: float) -> None:
        """Write the type attribute (raises if the type is shared)."""
        self._set_type_attribute(attribute, value)

    fget.__doc__ = doc
    return cim_attribute("DY", "pu", source=f"typ_id.{attribute}")(fget).setter(fset)


def _type_time_constant(attribute: str, doc: str) -> CimAttribute:
    """A read-only open-circuit time constant of the machine type. Read-only because PowerFactory derives the open-circuit from the short-circuit time constants or vice versa, depending on the type's input.

    Args:
        attribute: The `TypSym` attribute, e.g. "tds0".

        doc: Docstring of the CIM attribute.

    Returns:
        CimAttribute: The attribute.
    """

    def fget(self) -> float:
        """Read the type attribute."""
        return self._type.GetAttribute(attribute)

    fget.__doc__ = doc
    return cim_attribute("DY", "s", source=f"typ_id.{attribute}")(fget)


class SynchronousMachineTimeConstantReactance(SynchronousMachineDetailed):
    """Synchronous machine model with time constants and reactances, as PowerFactory exports `ElmSym` with its `TypSym`."""

    __slots__ = ()

    @cim_attribute("DY", source="typ_id.iturbo")
    def rotorType(self) -> RotorKind:
        """"roundRotor" for a round rotor machine (`iturbo` 1), "salientPole" otherwise."""
        return "roundRotor" if self._type.iturbo else "salientPole"

    @rotorType.setter
    def rotorType(self, value: RotorKind) -> None:
        """Set the rotor type of the machine type (`iturbo`)."""
        self._set_type_attribute("iturbo", 1 if value == "roundRotor" else 0)

    xDirectSync = _type_reactance("xd", "Direct-axis synchronous reactance xd.")
    xDirectTrans = _type_reactance("xds", "Direct-axis transient reactance xd'.")
    xDirectSubtrans = _type_reactance("xdss", "Direct-axis subtransient reactance xd''.")
    xQuadSync = _type_reactance("xq", "Quadrature-axis synchronous reactance xq.")
    xQuadTrans = _type_reactance("xqs", "Quadrature-axis transient reactance xq'.")
    xQuadSubtrans = _type_reactance("xqss", "Quadrature-axis subtransient reactance xq''.")
    tpdo = _type_time_constant("tds0", "Direct-axis transient open-circuit time constant Td0'.")
    tppdo = _type_time_constant("tdss0", "Direct-axis subtransient open-circuit time constant Td0''.")
    tpqo = _type_time_constant("tqs0", "Quadrature-axis transient open-circuit time constant Tq0'.")
    tppqo = _type_time_constant("tqss0", "Quadrature-axis subtransient open-circuit time constant Tq0''.")
