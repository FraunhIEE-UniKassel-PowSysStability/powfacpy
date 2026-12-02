"""Network templates (`IntTemplate`): inserting them into a grid."""

from __future__ import annotations

from math import isclose

from powfacpy.base.base import BaseChildStatic
from powfacpy.exceptions import PFInterfaceError
from powfacpy.pf_classes.protocols import ElmTerm, IntTemplate, PFGeneral, StaCubic


class Template(BaseChildStatic):
    """A network template (`IntTemplate`) of the project or the global library.

    Get one with `Networks.get_template` (by name in the project, or by the
    path the GUI shows in the global library) and insert it with `insert`.
    """

    __slots__ = ()

    def __init__(self, obj: IntTemplate) -> None:
        """Wrap the `IntTemplate` `obj`."""
        super().__init__(obj)
        self._obj: IntTemplate

    def __new__(cls, *args, **kwargs) -> IntTemplate | Template:
        """Implemented only to add type hints for the created instance.

        Returns:
            IntTemplate | Template: New instance
        """
        instance = super().__new__(cls)
        return instance

    def insert(
        self,
        terminal: ElmTerm | str,
        target_folder: PFGeneral,
        adapt_voltage: bool = True,
        diagram: PFGeneral | None = None,
    ) -> StaCubic:
        """Insert the template and connect it to a terminal (PowerFactory 2026 and later).

        Uses `IntTemplate.InsertTemplate`. The template's open connection - a
        branch element with one free side, e.g. a breaker or the HV side of a
        unit transformer - is connected to a vacant cubicle of `terminal`
        (given the terminal itself, `InsertTemplate` leaves it open;
        PowerFactory 2026 SP3; where `InsertTemplate` leaves the cubicle open,
        the one inserted branch with a free side is wired to it). A template
        without an open connection - e.g. a generator at its own terminal - is
        connected through a closed coupler (`ElmCoup` ``connector`` in
        `target_folder`) from its terminal of the highest nominal voltage.

        With `adapt_voltage`, the template's side of the connection takes
        `terminal`'s nominal voltage (`Networks.adapt_to_terminal_voltage`).

        Args:
            terminal: the `ElmTerm` (or its path) to connect to.
            target_folder: where the template's elements go, e.g. a grid (`ElmNet`).
            adapt_voltage: rate the template's side of the connection for `terminal`.
            diagram: also insert the template graphically into this diagram.

        Returns:
            StaCubic: the cubicle of `terminal` the template is connected through.

        Raises:
            PFInterfaceError: if PowerFactory has no `InsertTemplate`, the
                template has no open connection and no unique highest-voltage
                terminal, or a three-winding transformer would need adapting.
        """
        from powfacpy.applications.networks import Networks

        networks = Networks()
        terminal = networks.act_prj._handle_single_pf_object_or_path_input(terminal)
        if not hasattr(self._obj, "InsertTemplate"):
            raise PFInterfaceError("IntTemplate.InsertTemplate needs PowerFactory 2026 or later.")
        before = {obj.GetFullName() for obj in target_folder.GetContents("*", 1)}
        cubicle = networks.get_vacant_cubicle_of_terminal(terminal)
        if diagram is None:
            self._obj.InsertTemplate(target_folder, cubicle)
        else:
            self._obj.InsertTemplate(target_folder, cubicle, None, diagram)
        inserted = [obj for obj in target_folder.GetContents("*", 1) if obj.GetFullName() not in before]
        if cubicle.obj_id is None:
            self._connect_open_branch(inserted, cubicle) or self._connect_highest_voltage_terminal(
                inserted, cubicle, target_folder
            )
            inserted.append(cubicle.obj_id)
        if adapt_voltage:
            networks.adapt_to_terminal_voltage(terminal, inserted)
        return cubicle

    @staticmethod
    def _connect_open_branch(inserted: list[PFGeneral], cubicle: StaCubic) -> bool:
        """Wire the one inserted branch element with a free side to `cubicle`.

        `InsertTemplate` leaves `cubicle` open for some templates although
        they have an open connection, e.g. the unit transformer's HV side of
        a plant inside a substation folder (``WECC Large-scale PV Plant``;
        PowerFactory 2026 SP3). Returns False if there is no such element or
        more than one.
        """
        from powfacpy.applications.networks import BRANCH_BUS_ATTRIBUTES

        open_sides = [
            (obj, attribute)
            for obj in inserted
            if obj.GetClassName().startswith("Elm")
            for attribute in BRANCH_BUS_ATTRIBUTES
            if obj.HasAttribute(attribute) and obj.GetAttribute(attribute) is None
        ]
        if len(open_sides) != 1:
            return False
        branch, attribute = open_sides[0]
        branch.SetAttribute(attribute, cubicle)
        return True

    def _connect_highest_voltage_terminal(
        self, inserted: list[PFGeneral], cubicle: StaCubic, target_folder: PFGeneral
    ) -> None:
        """Connect the inserted terminal of the highest nominal voltage to
        `cubicle` through a closed coupler ``connector`` in `target_folder`.

        Raises:
            PFInterfaceError: if nothing was inserted with a terminal, or
                several terminals share the highest voltage.
        """
        terminals = [obj for obj in inserted if obj.GetClassName() == "ElmTerm"]
        if not terminals:
            raise PFInterfaceError(
                f"Template '{self._obj.loc_name}' has neither an open connection nor a terminal."
            )
        top = max(t.uknom for t in terminals)
        candidates = [t for t in terminals if isclose(t.uknom, top)]
        if len(candidates) > 1:
            raise PFInterfaceError(
                f"Template '{self._obj.loc_name}' has no open connection and "
                f"{len(candidates)} terminals at {top:g} kV "
                f"({', '.join(t.loc_name for t in candidates)}); connect it by hand."
            )
        coupler = target_folder.CreateObject("ElmCoup", "connector")
        coupler.bus1 = cubicle
        coupler.bus2 = candidates[0].CreateObject("StaCubic", "connector")
        coupler.on_off = 1
