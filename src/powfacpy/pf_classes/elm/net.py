from __future__ import annotations



from powfacpy.exceptions import PFInterfaceError
from powfacpy.pf_classes.protocols import ElmNet
from powfacpy.pf_classes.elm.elm_base import (
    ElmBase,

)
from powfacpy.result_variables import ResVar

LDF = ResVar.LF_Bal


class Network(ElmBase):

    __slots__ = ()

    def __init__(self, obj: ElmNet) -> None:
        super().__init__(obj)
        self._obj: ElmNet

    def __new__(cls, *args, **kwargs) -> ElmNet | Network:
        """Implemented only to add type hints for the created instance.

        Returns:
            ElmNet | Network: New instance
        """
        instance = super().__new__(cls)
        return instance
    
    def show_grafic(self):
        """Show the grid's single-line diagram."""
        self.pDiagram.Show()

    def delete(self, delete_diagram: bool = True) -> None:
        """Delete the grid with everything in it.

        The grid is deactivated first (PowerFactory does not delete an active
        grid). The cubicles its elements occupy at terminals of other grids -
        e.g. where a device was connected to a test bench - would stay behind
        empty; they are deleted too, so the terminals are as before the
        device was connected.

        Args:
            delete_diagram: also delete the grid's single-line diagram (`pDiagram`).

        Raises:
            PFInterfaceError: if PowerFactory does not delete the grid.
        """
        from powfacpy.applications.networks import BRANCH_BUS_ATTRIBUTES

        grid = self._obj
        inside = grid.GetFullName() + "\\"
        outside_cubicles = []
        for element in grid.GetContents("*", 1):
            for attribute in BRANCH_BUS_ATTRIBUTES:
                cubicle = element.GetAttribute(attribute) if element.HasAttribute(attribute) else None
                if cubicle is not None and not cubicle.GetFullName().startswith(inside):
                    outside_cubicles.append(cubicle)
        diagram = grid.GetAttribute("pDiagram") if delete_diagram else None
        grid.Deactivate()
        if grid.Delete():
            raise PFInterfaceError(f"Could not delete the grid '{grid.loc_name}'.")
        if diagram is not None:
            diagram.Delete()
        for cubicle in outside_cubicles:
            if not cubicle.IsDeleted():
                cubicle.Delete()