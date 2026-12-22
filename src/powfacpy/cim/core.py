"""CIM package Core: `IdentifiedObject`, `PowerSystemResource`, `Equipment`, `ConductingEquipment`, `Connector`, `ConnectivityNode`, `BaseVoltage`, and the `DerivedIdentity` mixin."""

from __future__ import annotations

from typing import TYPE_CHECKING

from powfacpy.cim.base import CimView, cim_attribute

if TYPE_CHECKING:
    from powfacpy.cim.operational_limits import VoltageLimit


class IdentifiedObject(CimView):
    """Root class of the CIM objects: identification and naming."""

    __slots__ = ()

    @cim_attribute("EQ", source="cimRdfId[0]")
    def mRID(self) -> str | None:
        """Master resource identifier: PowerFactory's CIM RDF id of the object (`cimRdfId`), without the leading underscore. None if the object has none yet (PowerFactory assigns one on the first CGMES export)."""
        ids = self._obj.cimRdfId
        if not ids or not ids[0]:
            return None
        return ids[0].lstrip("_")

    @cim_attribute("EQ", source="loc_name")
    def name(self) -> str:
        """Name of the object (`loc_name`)."""
        return self._obj.loc_name

    @name.setter
    def name(self, value: str) -> None:
        """Rename the object."""
        self._obj.loc_name = value


class DerivedIdentity(IdentifiedObject):
    """Mixin for views of CIM objects that have no PowerFactory object of their own (e.g. the `GeneratingUnit` of a machine): PowerFactory derives their mRID during the CGMES export, so `mRID` is None here. Put it first among the bases: `class GeneratingUnit(DerivedIdentity, Equipment)`."""

    __slots__ = ()

    @cim_attribute("EQ")
    def mRID(self) -> None:
        """None: PowerFactory derives the mRID of this object during the CGMES export."""
        return None


class PowerSystemResource(IdentifiedObject):
    """A power system resource: an item of equipment, a container, or a control (e.g. a regulating control)."""

    __slots__ = ()


class Equipment(PowerSystemResource):
    """Parts of the power system that are physical devices."""

    __slots__ = ()

    @cim_attribute("SSH", source="not outserv")
    def inService(self) -> bool:
        """Whether the equipment is in service (PowerFactory: not out of service, `outserv`)."""
        return not self._obj.outserv

    @inService.setter
    def inService(self, value: bool) -> None:
        """Put the element into service (True) or out of service (False)."""
        self._obj.outserv = 0 if value else 1


class ConductingEquipment(Equipment):
    """Equipment that carries current and is connected to the network at terminals."""

    __slots__ = ()


class Connector(ConductingEquipment):
    """A conductor, or group of conductors, with negligible impedance that connects other conducting equipment (busbar sections and junctions)."""

    __slots__ = ()


class ConnectivityNode(IdentifiedObject):
    """A point where terminals of conducting equipment are connected with zero impedance: a PowerFactory terminal (`ElmTerm`).

    PowerFactory exports a terminal as a connectivity node (with the terminal's mRID), the busbar section or junction it represents (`Connector`), a voltage level and a topological node of the same name, and its voltage limits (`VoltageLimits`).
    """

    __slots__ = ()

    @property
    def BaseVoltage(self) -> BaseVoltage:
        """The base voltage of the terminal (its nominal voltage)."""
        return BaseVoltage(self._wrapper)

    @property
    def Connector(self) -> Connector | None:
        """The equipment the terminal represents, by its usage (`iUsage`): a `BusbarSection` for a busbar (0), a `Junction` for a junction node (1), else None."""
        from powfacpy.cim.wires import CONNECTOR_CLASSES

        connector_class = CONNECTOR_CLASSES.get(self._obj.iUsage)
        return connector_class(self._wrapper) if connector_class is not None else None

    @property
    def VoltageLimits(self) -> list[VoltageLimit]:
        """The voltage limits of the terminal, as PowerFactory exports them: none for a terminal without `Connector` (internal node); else the high limit (`vmax`, even if 0) and, if a minimum voltage (`vmin`) is set, the low limit."""
        from powfacpy.cim.operational_limits import VoltageLimit

        if self.Connector is None:
            return []
        limits = [VoltageLimit(self._wrapper, "high")]
        if self._obj.vmin > 0:
            limits.append(VoltageLimit(self._wrapper, "low"))
        return limits


class BaseVoltage(DerivedIdentity):
    """A base voltage, used by all equipment of the same nominal voltage. PowerFactory derives one per nominal voltage; the view is that of a terminal's nominal voltage."""

    __slots__ = ()

    @cim_attribute("EQ")
    def name(self) -> str:
        """Name, as PowerFactory exports it: the nominal voltage with two decimals, e.g. "16.50 kV"."""
        return f"{self._obj.uknom:.2f} kV"

    @cim_attribute("EQ", "kV", source="uknom")
    def nominalVoltage(self) -> float:
        """Nominal line-to-line voltage of the terminal (`uknom`). Setting it changes the nominal voltage of this terminal only."""
        return self._obj.uknom

    @nominalVoltage.setter
    def nominalVoltage(self, value: float) -> None:
        """Set the nominal voltage of the terminal (`uknom`)."""
        self._obj.uknom = value
