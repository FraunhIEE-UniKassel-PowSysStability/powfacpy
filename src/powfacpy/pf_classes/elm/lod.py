from __future__ import annotations

from powfacpy import cim
from powfacpy.pf_classes.protocols import ElmLod
from powfacpy.pf_classes.elm.elm_base import ElmBase


class Load(ElmBase):
    """Wrapper for `ElmLod` (general load)."""

    __slots__ = ()

    def __init__(self, obj: ElmLod) -> None:
        """Wrap the `ElmLod` object `obj`."""
        super().__init__(obj)
        self._obj: ElmLod

    def __new__(cls, *args, **kwargs) -> ElmLod | Load:
        """Implemented only to add type hints for the created instance."""
        instance = super().__new__(cls)
        return instance

    @property
    def cim(self) -> cim.ConformLoad | cim.NonConformLoad:
        """CIM / CGMES 3.0 view of the load: a `powfacpy.cim.ConformLoad` if it is adjusted by load scaling (`i_scale`), else a `powfacpy.cim.NonConformLoad`, as PowerFactory exports it. E.g. `load.cim.p` (MW, the actual value), `load.cim.q`, `load.cim.LoadResponse.exponentModel`."""
        return cim.energy_consumer_class(self._obj)(self)
