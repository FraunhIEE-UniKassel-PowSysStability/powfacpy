from __future__ import annotations

from powfacpy import cim
from powfacpy.pf_classes.protocols import ElmGenstat
from powfacpy.pf_classes.elm.elm_base import (
    ElmBase,
    SinglePortBase,
    QVCharacteristicBase,
    ElmPlantControlledBase,
)


class StaticGenerator(
    ElmBase, SinglePortBase, QVCharacteristicBase, ElmPlantControlledBase
):
    """Wrapper for `ElmGenstat` (static generator).

    In PowerFactory `ElmGenstat` models non-synchronous units - PV, wind, battery storage, fuel cells, ... - distinguished by their plant category (`aCategory`). The dispatch, limit and rating helpers are provided by `SinglePortBase`; the Q(V) droop by `QVCharacteristicBase`; the plant-model helpers by `ElmPlantControlledBase`.
    """

    __slots__ = ()

    def __init__(self, obj: ElmGenstat) -> None:
        """Wrap the `ElmGenstat` object `obj`."""
        super().__init__(obj)
        self._obj: ElmGenstat

    def __new__(cls, *args, **kwargs) -> ElmGenstat | StaticGenerator:
        """Implemented only to add type hints for the created instance."""
        instance = super().__new__(cls)
        return instance

    @property
    def cim(self) -> cim.PowerElectronicsConnection:
        """CIM / CGMES 3.0 view of the static generator (`powfacpy.cim.PowerElectronicsConnection`): CIM attribute names, CGMES units and the CGMES load sign convention, e.g. `element.cim.ratedS`, `element.cim.p`, `element.cim.PowerElectronicsUnit.maxP`."""
        return cim.PowerElectronicsConnection(self)
