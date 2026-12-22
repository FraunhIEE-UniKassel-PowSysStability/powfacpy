from __future__ import annotations

from fnmatch import fnmatch

import numpy as np

from powfacpy.base.active_project import ActiveProjectCached
from powfacpy import cim
from powfacpy.pf_classes.protocols import ElmSym, PFGeneral, TypSym, ElmTerm, ElmDsl
from powfacpy.pf_classes.elm.elm_base import (
    ElmBase,
    ElmPlantControlledBase,
    SinglePortBase,
    TypedElementBase,
)
from powfacpy.pf_classes.elm.term import Terminal
from powfacpy.result_variables import ResVar
from powfacpy.engineering_helpers import get_weighted_average

LDF = ResVar.LF_Bal


class SynchronousMachine(ElmBase, TypedElementBase, SinglePortBase, ElmPlantControlledBase):
    """Wrapper for `ElmSym` (synchronous machine).

    The rating (`sgn`) and the inertia (`h`) live on the machine type (`TypSym`), which several machines may share; setters that change it raise for a shared type unless `copy_shared_type` is True (see `TypedElementBase`). `cim` gives the CIM / CGMES view of the machine.
    """

    __slots__ = ()
    _classes_sharing_type = ("ElmSym", "ElmAsm")

    def __init__(self, obj: ElmSym) -> None:
        """Wrap an `ElmSym`."""
        super().__init__(obj)
        self._obj: ElmSym

    def __new__(cls, *args, **kwargs) -> ElmSym | SynchronousMachine:
        """Implemented only to add type hints for the created instance.

        Returns:
            ElmSym | SynchronousMachine: New instance
        """
        instance = super().__new__(cls)
        return instance

    @property
    def cim(self) -> cim.SynchronousMachine:
        """CIM / CGMES 3.0 view of the machine (`powfacpy.cim.SynchronousMachine`): CIM attribute names, CGMES units and the CGMES load sign convention, e.g. `machine.cim.ratedS`, `machine.cim.p`, `machine.cim.GeneratingUnit.maxOperatingP`."""
        return cim.SynchronousMachine(self)

    @property
    def ratedS(self) -> float:
        "Apparent power [MVA]. Parallel machines are considered. 'ratedS' is CGMES conform."
        return self._obj.typ_id.sgn * self._obj.ngnum

    @property
    def rated_apparent_power(self) -> float:
        """Rated apparent power [MVA] of the whole station (parallel machines included); same as `ratedS`."""
        return self.ratedS

    def get_machines_sharing_type(self) -> list[ElmSym]:
        """Other calculation-relevant machines (`ElmSym` / `ElmAsm`) that use the same `TypSym`; changing the type in place (e.g. its rated power) would affect all of them. Same as `get_elements_sharing_type`.

        Returns:
            list[ElmSym]: The other machines.
        """
        return self.get_elements_sharing_type()

    def set_rated_apparent_power(
        self,
        apparent_power: float,
        *,
        scale_setpoints: bool = False,
        scale_limits: bool = False,
        scale_step_up_transformer: bool = False,
        copy_shared_type: bool = False,
    ) -> None:
        """Set the rated apparent power [MVA] of the whole station.

        For `ElmSym` the rating (`sgn`) lives on the machine type (`TypSym`). If that type is shared with other machines, changing it in place would silently re-rate all of them, so this raises unless `copy_shared_type` is True - in which case the machine is first given a private copy of its type.

        Args:
            apparent_power: New station rating; the type's `sgn` is set to `apparent_power / ngnum`.

            scale_setpoints: Also scale the active/reactive power dispatch setpoints by the same ratio.

            scale_limits: Also scale the active power operational limits (`Pmin_uc` / `Pmax_uc`) by the same ratio.

            scale_step_up_transformer: Also resize the machine's step-up transformer to the new rating.

            copy_shared_type: Give the machine a private copy of its type before changing the rating (required when the type is shared).
        """
        obj = self._obj
        machine_type = self._writable_type(copy_shared_type)
        old = machine_type.sgn * obj.ngnum
        machine_type.sgn = apparent_power / obj.ngnum
        if old:
            ratio = apparent_power / old
            if scale_limits:
                self._scale_active_power_limits(ratio)
            if scale_setpoints:
                self.scale_power_dispatch(ratio)
        if scale_step_up_transformer and self.get_step_up_transformer() is not None:
            self.rescale_step_up_transformer()

    def set_inertia(
        self,
        inertia_constant_seconds: float,
        *,
        copy_shared_type: bool = False,
    ) -> None:
        """Set the inertia constant H [s] of the machine type (`TypSym.h`).

        H is per unit of the type's rated apparent power. Like the rating, it lives on the (possibly shared) `TypSym`, so this raises for a shared type unless `copy_shared_type` is True.

        Args:
            inertia_constant_seconds: new H [s].

            copy_shared_type: give the machine a private copy of its type first (required when the type is shared).
        """
        self._writable_type(copy_shared_type).h = inertia_constant_seconds

    def scale_inertia(
        self, factor: float, *, copy_shared_type: bool = False
    ) -> None:
        """Scale the inertia constant H by `factor` (see `set_inertia`)."""
        machine_type = self._writable_type(copy_shared_type)
        machine_type.h = machine_type.h * factor

    @property
    def H_in_seconds_based_on_Snom(self) -> float:
        "Inertia constant [s]"
        return self._obj.typ_id.h

    @property
    def H_in_MWs(self) -> float:
        "Inertia constant [MWs]"
        return self._obj.typ_id.h * self.ratedS

    @property
    def J(self) -> float:
        "Moment of Inertia [kgm^2]. Parallel machines are considered."
        obj = self._obj
        return obj.typ_id.J * obj.ngnum

    def get_averaged_internal_reactance(
        self, base_apparent_power_MVA: float | None = None
    ) -> float:
        """Get average of the d-and q-axis subtransient reactances: xG = 0.5 (x''d + x''q).

        Args:
            base_apparent_power_MVA: Base apparent power [MVA] of the per-unit value. Defaults to None (the machine's rating).

        Returns:
            float: internal reactance [pu]
        """
        typ: TypSym = self._obj.typ_id
        x = 0.5 * (typ.xdss + typ.xqss)
        if base_apparent_power_MVA is None:
            return x
        else:
            return x / (self.ratedS / base_apparent_power_MVA)

    def get_averaged_internal_susceptance(
        self, base_apparent_power_MVA: float | None = None
    ) -> float:
        """Inverse of `get_averaged_internal_reactance`.

        Args:
            base_apparent_power_MVA: Base apparent power [MVA] of the per-unit value. Defaults to None (the machine's rating).

        Returns:
            float: internal susceptance [pu]
        """
        return 1 / self.get_averaged_internal_reactance(base_apparent_power_MVA)

    def get_approximate_internal_voltage(self) -> complex:
        """Get approximate internal voltage from power supply, terminal voltage and internal reactance.

        This is one way a system operator could approximate the internal voltage based on measurements at the point of connection.

        Returns:
            complex: approximate internal voltage
        """
        p = self._obj.GetAttribute(LDF.ElmSym.m_Psum_bus1.value) / self.ratedS
        q = self._obj.GetAttribute(LDF.ElmSym.m_Qsum_bus1.value) / self.ratedS
        terminal: ElmTerm = self._obj.bus1.cterm
        u_bus = terminal.GetAttribute("m:ur") + 1j * terminal.GetAttribute("m:ui")
        x = self.get_averaged_internal_reactance()
        return u_bus + (q * x + 1j * p * x) / u_bus

    def get_H_in_seconds(self, base_apparent_power_MVA: float | None = None) -> float:
        """Inertia constant H [s].

        Args:
            base_apparent_power_MVA: Base apparent power [MVA]. Defaults to None (the machine type's rating).

        Returns:
            float: H on the given base.
        """
        if base_apparent_power_MVA is None:
            return self._obj.typ_id.h
        else:
            return self._obj.typ_id.h * (self.ratedS / base_apparent_power_MVA)

    def get_connecting_transformer(
        self, transformer_class: str = "ElmTr*"
    ) -> PFGeneral:
        """Get the first transformer connected to the machine's terminal (unlike `GetStepupTransformer`, which needs a voltage level to stop the search).

        Args:
            transformer_class (str, optional): Class name pattern of the transformer. Defaults to "ElmTr*" (two- and three-winding transformers).

        Returns:
            PFGeneral: The transformer.
        """
        return Terminal(self.bus1.cterm).get_connected_elements(
            condition=lambda x: fnmatch(x.GetClassName(), transformer_class)
        )[0]

    def get_terminal_of_transformer_hv_side(
        self, transformer_class: str = "ElmTr*"
    ) -> ElmTerm:
        """The terminal on the high-voltage side of the machine's connecting transformer (see `get_connecting_transformer`).

        Args:
            transformer_class (str, optional): Class name pattern of the transformer. Defaults to "ElmTr*".

        Returns:
            ElmTerm: The terminal.
        """
        return self.get_connecting_transformer(transformer_class).bushv.cterm

    def add_external_station_controller(
        self,
        parent_folder: PFGeneral | None = None,
        controlled_terminal: ElmTerm | None = None,
    ) -> PFGeneral:
        """Add an external station controller (`ElmStactrl`) and assign the machine to it.

        Args:
            parent_folder (PFGeneral | None, optional): Parent folder of station controller. Defaults to None (same folder as ElmSym is used).

            controlled_terminal (ElmTerm | None, optional): target terminal. Defaults to None.

        Returns:
            PFGeneral: The station controller.
        """
        if parent_folder is None:
            parent_folder = self._obj.GetParent()
        act_prj = ActiveProjectCached()
        station_ctrl = act_prj.create_in_folder(
            self._obj.loc_name + " station ctrl.ElmStactrl", parent_folder
        )
        self._obj.c_pstac = station_ctrl
        if controlled_terminal is not None:
            station_ctrl.rembar = controlled_terminal
        return station_ctrl

    def get_governor(self, error_if_non_existent: bool = True) -> ElmDsl | None:
        """The governor of the machine's plant model: the DSL model whose type name starts with "gov_".

        Args:
            error_if_non_existent: Raise `PFInvalidCondition` if there is none. Defaults to True.

        Returns:
            ElmDsl | None: The governor, or None if there is none and `error_if_non_existent` is False.
        """
        list_with_one_obj = self.get_network_elements_of_plant_model(
            lambda x: x.typ_id.loc_name.startswith("gov_"),
            error_if_non_existent=error_if_non_existent,
        )
        if list_with_one_obj:
            return list_with_one_obj[0]
        else:
            return None

    def get_avr(self, error_if_non_existent: bool = True) -> ElmDsl | None:
        """The automatic voltage regulator of the machine's plant model: the DSL model whose type name starts with "avr_".

        Args:
            error_if_non_existent: Raise `PFInvalidCondition` if there is none. Defaults to True.

        Returns:
            ElmDsl | None: The AVR, or None if there is none and `error_if_non_existent` is False.
        """
        list_with_one_obj = self.get_network_elements_of_plant_model(
            lambda x: x.typ_id.loc_name.startswith("avr_"),
            error_if_non_existent=error_if_non_existent,
        )
        if list_with_one_obj:
            return list_with_one_obj[0]
        else:
            return None

    def get_pss(self, error_if_non_existent: bool = True) -> ElmDsl | None:
        """The power system stabiliser of the machine's plant model: the DSL model whose type name starts with "pss_".

        Args:
            error_if_non_existent: Raise `PFInvalidCondition` if there is none. Defaults to True.

        Returns:
            ElmDsl | None: The PSS, or None if there is none and `error_if_non_existent` is False.
        """
        list_with_one_obj = self.get_network_elements_of_plant_model(
            lambda x: x.typ_id.loc_name.startswith("pss_"),
            error_if_non_existent=error_if_non_existent,
        )
        if list_with_one_obj:
            return list_with_one_obj[0]
        else:
            return None

    @staticmethod
    def get_cgmes_mapping() -> dict[str, str]:
        """CGMES name -> `TypSym` attribute of the inertia constant. Superseded by the CIM view: `machine.cim.SynchronousMachineDynamics.inertia` (and `cim_attributes()` for all mapped attributes)."""
        return {"inertia": "h"}


def weight_by_apparent_power_of_synchronous_machines(
    values: list[float],
    synchronous_machines: list[SynchronousMachine] | list[ElmSym],
    return_sum_of_weights: bool = False,
) -> float:
    """Average of `values` weighted by the rated apparent power of the corresponding machines.

    Args:
        values: One value per machine.

        synchronous_machines: The machines (wrappers or `ElmSym`).

        return_sum_of_weights: Also return the sum of the weights (the total rated power). Defaults to False.

    Returns:
        float: The weighted average (see `get_weighted_average` for the return value with `return_sum_of_weights`).
    """
    if not isinstance(synchronous_machines[0], SynchronousMachine):
        synchronous_machines = [SynchronousMachine(sm) for sm in synchronous_machines]
    values = np.array(values)
    apparent_power = np.array([sm.ratedS for sm in synchronous_machines])
    return get_weighted_average(
        values, apparent_power, return_sum_of_weights=return_sum_of_weights
    )
