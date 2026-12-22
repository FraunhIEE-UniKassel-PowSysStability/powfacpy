from __future__ import annotations

from powfacpy import cim
from powfacpy.pf_classes.protocols import ElmPvsys
from powfacpy.pf_classes.elm.elm_base import (
    ElmBase,
    SinglePortBase,
    QVCharacteristicBase,
    ElmPlantControlledBase,
)


class PVSystem(ElmBase, SinglePortBase, QVCharacteristicBase, ElmPlantControlledBase):
    """Wrapper for `ElmPvsys` (PV system).

    The dispatch, limit and rating helpers are provided by `SinglePortBase`; the Q(V) droop by `QVCharacteristicBase`; the plant-model helpers by `ElmPlantControlledBase`. Note `ElmPvsys` has no `cSubCategory` and its `mode_inp` field is labelled "Operating Point Reactive Power/Voltage: Input Mode".
    """

    __slots__ = ()

    def __init__(self, obj: ElmPvsys) -> None:
        """Wrap the `ElmPvsys` object `obj`."""
        super().__init__(obj)
        self._obj: ElmPvsys

    def __new__(cls, *args, **kwargs) -> ElmPvsys | PVSystem:
        """Implemented only to add type hints for the created instance."""
        instance = super().__new__(cls)
        return instance

    @property
    def cim(self) -> cim.PowerElectronicsConnection:
        """CIM / CGMES 3.0 view of the PV system (`powfacpy.cim.PowerElectronicsConnection`): CIM attribute names, CGMES units (converted from the element's kW/kvar/kVA) and the CGMES load sign convention, e.g. `element.cim.ratedS`, `element.cim.p`, `element.cim.PowerElectronicsUnit.maxP`."""
        return cim.PowerElectronicsConnection(self)
