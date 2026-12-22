from __future__ import annotations

"""
Base classes for elm.
"""

import warnings
from abc import ABC
from typing import Callable
from powfacpy.exceptions import PFInvalidCondition, PFInterfaceError
from powfacpy.pf_classes.protocols import ElmComp, PFGeneral, ElmNet
from powfacpy.base.base import BaseChildStatic
from powfacpy.base.active_project import ActiveProject, ActiveProjectCached



class ElmBase(BaseChildStatic):
    """Base class of the wrappers of PowerFactory elements (`Elm*`): all attributes and methods of the wrapped object are available on the wrapper (see `BaseChildStatic`)."""

    __slots__ = ()

    def __init__(self, obj: PFGeneral) -> None:
        """Wrap a PowerFactory element."""
        super().__init__(obj)

    def set_out_of_service(self):
        """Put the element out of service (`outserv` = 1)."""
        self._obj.outserv = 1

    def set_into_service(self):
        """Put the element into service (`outserv` = 0)."""
        self._obj.outserv = 0

    def get_parent_grid(self) -> ElmNet:
        """The grid (`ElmNet`) the element is stored in."""
        act_prj = ActiveProject()
        return act_prj.get_upstream_obj(
            self._obj, lambda x: x.GetClassName() == "ElmNet"
        )


class TypedElementBase(ABC):
    """Mixin for network elements whose electrical data lives on a type (`typ_id`) that several elements can share, e.g. `ElmSym` / `TypSym`, `ElmTr2` / `TypTr2`.

    Changing a shared type in place would silently change every element that uses it. Setters that write the type therefore go through `_writable_type`, which raises for a shared type unless `copy_shared_type` is True, in which case the element first gets a private copy of its type.

    Always mixed together with `ElmBase`, so `self._obj` is the wrapped PowerFactory object. Put it before `SinglePortBase` in the bases, so its `_check_type_writable` replaces the no-op of `SinglePortBase`.

    Not meant for elements whose `typ_id` is a model definition that is shared on purpose (`ElmComp`, `ElmDsl`: a `BlkDef`).
    """

    __slots__ = ()

    #: PowerFactory classes of the elements that can use the same type as this element, e.g. ("ElmSym", "ElmAsm"). Empty: only elements of the element's own class.
    _classes_sharing_type: tuple[str, ...] = ()

    def get_elements_sharing_type(self) -> list[PFGeneral]:
        """Other calculation-relevant elements that use the same type as this element.

        Only the active network is considered, and elements are compared by their full names: `GetReferences()` of the type also returns variation-stage shadows of the element itself, and PowerFactory's `==` between such handles is unreliable.

        Returns:
            list[PFGeneral]: The other elements (empty if the element has no type or the type is private).
        """
        element_type = self._obj.typ_id
        if element_type is None:
            return []
        type_name = element_type.GetFullName()
        own_name = self._obj.GetFullName()
        act_prj = ActiveProjectCached()
        classes = self._classes_sharing_type or (self._obj.GetClassName(),)
        elements = [
            element
            for class_name in classes
            for element in act_prj.get_calc_relevant_obj(
                f"*.{class_name}", error_if_non_existent=False
            )
        ]
        return [
            element
            for element in elements
            if element.GetFullName() != own_name
            and element.typ_id is not None
            and element.typ_id.GetFullName() == type_name
        ]

    def _check_type_writable(self, copy_shared_type: bool) -> None:
        """Raise if the element's type cannot be modified in place.

        Args:
            copy_shared_type: Whether the caller allows giving the element a private copy of a shared type; if True, a shared type is not an error.

        Raises:
            PFInterfaceError: If the element has no type, or if the type is shared with other elements and `copy_shared_type` is False.
        """
        obj = self._obj
        if obj.typ_id is None:
            raise PFInterfaceError(
                f"'{obj.loc_name}' has no type ('typ_id'); its type cannot be modified."
            )
        others = self.get_elements_sharing_type()
        if others and not copy_shared_type:
            names = ", ".join(sorted(o.loc_name for o in others))
            raise PFInterfaceError(
                f"The type '{obj.typ_id.loc_name}' of '{obj.loc_name}' is shared with "
                f"{len(others)} other element(s) ({names}). Pass copy_shared_type=True "
                "to give this element a private copy of its type first."
            )

    def _writable_type(self, copy_shared_type: bool) -> PFGeneral:
        """Return the element's type, ready to be modified in place.

        Runs `_check_type_writable`; if the type is shared and `copy_shared_type` is True, the element is first given a private copy of its type (next to the original, named "<type> (<element>)") and `typ_id` is re-pointed to it.

        Args:
            copy_shared_type: Give the element a private copy of a shared type instead of raising.

        Returns:
            PFGeneral: The type to modify (the copy, or the original if it was private).
        """
        self._check_type_writable(copy_shared_type)
        element_type = self._obj.typ_id
        if self.get_elements_sharing_type():
            act_prj = ActiveProjectCached()
            # not use_existing: several elements can share both a type and a
            # loc_name (a fleet built from one template), and use_existing would
            # then hand them all the same "copy" - collapsing the private types
            # back into one. A name clash instead auto-suffixes "(1)", "(2)".
            element_type = act_prj.copy_single_obj(
                element_type,
                element_type.GetParent(),
                new_name=f"{element_type.loc_name} ({self._obj.loc_name})",
                overwrite=False,
                use_existing=False,
            )
            self._obj.typ_id = element_type
        return element_type

    def make_type_private(self) -> PFGeneral:
        """Give the element a private copy of its type if it currently shares one.

        The copy is created next to the original and `typ_id` is re-pointed to it. Call this once - e.g. on a fleet built from a single template - before changing each element's type data individually.

        Returns:
            PFGeneral: The element's type (the copy, or the original if it was already private).
        """
        return self._writable_type(copy_shared_type=True)


class SinglePortBase(ABC):
    """Mixin for network elements with a single terminal connection and an active/reactive power dispatch (`ElmSym`, `ElmGenstat`, `ElmPvsys`, ...).

    Always mixed together with `ElmBase`, so `self._obj` is the wrapped PowerFactory object.

    The dispatch and limit setters operate per parallel unit, i.e. they write `pgini`/`qgini`/`sgn` as is (consistent with PowerFactory and with the `p`/`q` properties). Use `powfacpy.pf_classes.elm.unit_collection.UnitCollection` to work with station/plant totals.
    """

    __slots__ = ()

    @property
    def terminal(self):
        """The terminal (`ElmTerm`) the element is connected to."""
        return self.bus1.cterm

    @property
    def number_of_parallel_units(self) -> int:
        """Number of parallel units (`ngnum`)."""
        return self._obj.ngnum

    @property
    def p(self):
        """Active power dispatch per parallel unit (`pgini`), generator orientation."""
        return self._obj.pgini

    @p.setter
    def p(self, p: float):
        """Set the active power dispatch per parallel unit (`pgini`)."""
        self._obj.pgini = p

    @property
    def q(self) -> float:
        """Reactive power dispatch per parallel unit (`qgini`), generator orientation."""
        return self._obj.qgini

    @q.setter
    def q(self, q: float):
        """Set the reactive power dispatch per parallel unit (`qgini`)."""
        self._obj.qgini = q

    @property
    def rated_apparent_power(self) -> float:
        """Rated apparent power [MVA] of the whole station (parallel units included)."""
        return self._obj.sgn * self._obj.ngnum

    # ---- dispatch -----------------------------------------------------------
    def set_power_dispatch(
        self,
        active_power: float,
        reactive_power: float | None = None,
        *,
        power_factor: float | None = None,
        capacitive: bool = False,
        adapt_limits: bool = True,
    ) -> None:
        """Set the active power dispatch setpoint, optionally with reactive power or power factor.

        `active_power` and `reactive_power` are per parallel unit (written to `pgini`/`qgini`).

        Args:
            active_power: Active power setpoint `pgini` [MW].

            reactive_power: Reactive power setpoint `qgini` [Mvar]. Mutually exclusive with `power_factor`. Switches `mode_inp` to "PQ".

            power_factor: Power factor `cosgini`. Mutually exclusive with `reactive_power`. Switches `mode_inp` to "PC".

            capacitive: Only relevant together with `power_factor`: whether the power factor is capacitive/overexcited (sets `pf_recap`).

            adapt_limits: Widen the active and reactive power operational limits (`Pmax_uc`/`Pmin_uc`, `cQ_min`/`cQ_max`) when the setpoint falls outside. Never narrows them. Defaults to True.
        """
        if reactive_power is not None and power_factor is not None:
            raise PFInterfaceError(
                "Pass either 'reactive_power' or 'power_factor', not both."
            )
        obj = self._obj
        # Widen the limits before writing the setpoints: PowerFactory clamps
        # 'qgini' to the reactive power operational limits on assignment.
        if adapt_limits:
            self._adapt_active_power_limits(active_power)
            if reactive_power is not None:
                self._adapt_reactive_power_limits(reactive_power)
        obj.pgini = active_power
        if power_factor is not None:
            obj.mode_inp = "PC"
            obj.cosgini = abs(power_factor)
            obj.pf_recap = 1 if capacitive else 0
        elif reactive_power is not None:
            obj.mode_inp = "PQ"
            obj.qgini = reactive_power

    def scale_power_dispatch(self, factor: float, *, adapt_limits: bool = True) -> None:
        """Scale the active and reactive power dispatch setpoints by `factor` (keeps the power factor)."""
        self.set_power_dispatch(
            self._obj.pgini * factor,
            self._obj.qgini * factor,
            adapt_limits=adapt_limits,
        )

    # ---- operational limits -----------------------------------------------
    def get_active_power_operational_limits(self) -> tuple[float, float]:
        """(`Pmin_uc`, `Pmax_uc`) [MW]."""
        return self._obj.Pmin_uc, self._obj.Pmax_uc

    def set_active_power_operational_limits(
        self, minimum: float, maximum: float
    ) -> None:
        """Set the active power operational limits per parallel unit (`Pmin_uc`, `Pmax_uc`) [MW]."""
        self._obj.Pmin_uc = minimum
        self._obj.Pmax_uc = maximum

    def get_reactive_power_operational_limits(self) -> tuple[float, float]:
        """(`cQ_min`, `cQ_max`) [Mvar]."""
        return self._obj.cQ_min, self._obj.cQ_max

    def set_reactive_power_operational_limits(
        self, minimum: float, maximum: float
    ) -> None:
        """Set the reactive power operational limits per parallel unit (`cQ_min`, `cQ_max`) [Mvar]. If the limits were taken from the machine type (`iqtype` = 1), switches to the element's own limits (with a warning)."""
        obj = self._obj
        if obj.HasAttribute("iqtype") and obj.iqtype == 1:
            warnings.warn(
                f"'{obj.loc_name}': reactive power limits were configured to be taken "
                "from the machine type ('iqtype' = 1); switching to element limits."
            )
            obj.iqtype = 0
        obj.cQ_min = minimum
        obj.cQ_max = maximum

    def _adapt_active_power_limits(self, active_power: float) -> None:
        """Widen (never narrow) the active power operational limits to include `active_power`."""
        minimum, maximum = self.get_active_power_operational_limits()
        widened = (min(minimum, active_power), max(maximum, active_power))
        if widened != (minimum, maximum):
            self.set_active_power_operational_limits(*widened)

    def _adapt_reactive_power_limits(self, reactive_power: float) -> None:
        """Widen (never narrow) the reactive power operational limits to include `reactive_power`; does nothing (with a warning) if the element has a capability curve."""
        if self._obj.pQlimType is not None:
            warnings.warn(
                f"'{self._obj.loc_name}' has a reactive power capability curve "
                "('pQlimType'); not adapting its reactive power limits automatically."
            )
            return
        minimum, maximum = self.get_reactive_power_operational_limits()
        widened = (min(minimum, reactive_power), max(maximum, reactive_power))
        if widened != (minimum, maximum):
            self.set_reactive_power_operational_limits(*widened)

    def _scale_active_power_limits(self, ratio: float) -> None:
        """Scale the active power operational limits (`Pmin_uc` / `Pmax_uc`) by `ratio`.

        The reactive power operational limits are stored per unit of `sgn` and therefore already track a rating change - only the active power limits (absolute MW) need scaling.
        """
        minimum, maximum = self.get_active_power_operational_limits()
        self.set_active_power_operational_limits(minimum * ratio, maximum * ratio)

    # ---- rated power ------------------------------------------------------
    def _check_type_writable(self, copy_shared_type: bool) -> None:
        """Raise if a setter that modifies this element's type cannot be applied. No-op by default; `TypedElementBase` replaces it for elements whose data lives on a possibly shared type (e.g. `SynchronousMachine`: rating and inertia on `TypSym`)."""
        del copy_shared_type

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

        Args:
            apparent_power: New station rating; `sgn` is set to `apparent_power / ngnum`.

            scale_setpoints: Also scale the active/reactive power dispatch setpoints by the same ratio.

            scale_limits: Also scale the active power operational limits (`Pmin_uc` / `Pmax_uc`) by the same ratio, so the unit's headroom relative to its rating is preserved.

            scale_step_up_transformer: Also resize the unit's step-up transformer to the new rating (`rescale_step_up_transformer`, `margin=0.0`).

            copy_shared_type: Ignored here; only meaningful for elements whose rating lives on a shared type (see `SynchronousMachine`).
        """
        del copy_shared_type
        old = self.rated_apparent_power
        self._obj.sgn = apparent_power / self._obj.ngnum
        if old:
            ratio = apparent_power / old
            if scale_limits:
                self._scale_active_power_limits(ratio)
            if scale_setpoints:
                self.scale_power_dispatch(ratio)
        if scale_step_up_transformer and self.get_step_up_transformer() is not None:
            self.rescale_step_up_transformer()

    def scale_rated_apparent_power(
        self,
        factor: float,
        *,
        scale_setpoints: bool = False,
        scale_limits: bool = False,
        scale_step_up_transformer: bool = False,
        copy_shared_type: bool = False,
    ) -> None:
        """Scale the rated apparent power of the whole station by `factor` (see `set_rated_apparent_power` for the arguments)."""
        self.set_rated_apparent_power(
            self.rated_apparent_power * factor,
            scale_setpoints=scale_setpoints,
            scale_limits=scale_limits,
            scale_step_up_transformer=scale_step_up_transformer,
            copy_shared_type=copy_shared_type,
        )

    # ---- step-up transformer -------------------------------------------
    def get_step_up_transformer(self):
        """The two-winding transformer (`ElmTr2`) directly on the unit's terminal, or `None`.

        A unit typically has exactly one step-up transformer; the first one found is returned.
        """
        from powfacpy.pf_classes.elm.term import Terminal

        connected = Terminal(self.terminal).get_connected_elements(
            condition=lambda x: x.GetClassName() == "ElmTr2"
        )
        return connected[0] if connected else None

    def rescale_step_up_transformer(
        self, *, margin: float = 0.0, copy_shared_type: bool = True
    ):
        """Resize the unit's step-up transformer to the unit's rating times `(1 + margin)`.

        Args:
            margin: fractional headroom over the unit's rated apparent power - `0.0` (default) gives an equal rating, `0.15` a 15 % larger transformer (e.g. for reactive power supply).

            copy_shared_type: give the transformer a private `TypTr2` copy first if its type is shared (default True - transformer types are almost always shared across a fleet).

        Returns:
            TransformerTwoWinding | None: the resized transformer, or `None` if the unit has no step-up transformer.
        """
        from powfacpy.pf_classes.elm.tr2 import TransformerTwoWinding

        transformer = self.get_step_up_transformer()
        if transformer is None:
            warnings.warn(
                f"'{self._obj.loc_name}' has no step-up transformer; nothing to rescale."
            )
            return None
        wrapped = TransformerTwoWinding(transformer)
        wrapped.set_rated_apparent_power(
            self.rated_apparent_power * (1.0 + margin),
            copy_shared_type=copy_shared_type,
        )
        return wrapped


class QVCharacteristicBase(ABC):
    """Mixin for elements with PowerFactory's "Q(V)-Characteristic" local controller (`ElmGenstat`, `ElmPvsys`): reactive power droop on the terminal voltage in the load flow, without a station controller.

    Always mixed together with `ElmBase`, so `self._obj` is the wrapped PowerFactory object.
    """

    __slots__ = ()

    def set_qv_characteristic(
        self,
        droop: float | None = None,
        *,
        gain: float | None = None,
        reference_voltage: float = 1.0,
        deadband: tuple[float, float] | None = None,
        reactive_power_limits: tuple[float, float] | None = None,
    ) -> None:
        """Switch the local controller to the Q(V)-characteristic (`av_mode` = "qvchar") and define the droop on the element.

        Load flow behaviour (generator orientation, `S_r` = `sgn * ngnum`, `u` = terminal voltage):

            Q = qgini - S_r * (100 / droop) * (u - u_ref)

        where `u_ref` is `reference_voltage`, or with a `deadband` the nearer deadband limit while `u` is outside the band (`Q = qgini` inside it). So Q is absorbed at overvoltage and injected at undervoltage; the dispatched reactive power `qgini` shifts the characteristic (set it e.g. with `set_power_dispatch`). The result is limited by `reactive_power_limits` and by the element's reactive power operational limits.

        Any Q(V)-curve object (`pQVcurve`) and separate over-/underexcited droops (`iopt_tdr`) are cleared, so the characteristic defined here is the one used.

        Powers are in the element's own units: MVA/Mvar for `ElmGenstat`, kVA/kvar for `ElmPvsys`.

        Args:
            droop: Droop `ddroop` [%]: the voltage deviation [% of nominal] that changes Q by `S_r`. Mutually exclusive with `gain`.

            gain: Droop gain k [p.u./p.u.] in Q = k * (u_ref - u), with Q in p.u. of `S_r`; equivalent to `droop = 100 / gain`. Mutually exclusive with `droop`.

            reference_voltage: Voltage [p.u.] at which Q equals `qgini` if no `deadband` is given. Defaults to 1.0.

            deadband: Voltage deadband (lower, upper) [p.u.] (`udeadblow`, `udeadbup`). Overrides `reference_voltage`.

            reactive_power_limits: (minimum, maximum) reactive power of the characteristic (`Qfu_min`, `Qfu_max`). If None, the limits are left unchanged.
        """
        if (droop is None) == (gain is None):
            raise PFInterfaceError("Pass exactly one of 'droop' and 'gain'.")
        if droop is None:
            if gain <= 0:
                raise PFInterfaceError(f"'gain' must be positive, got {gain}.")
            droop = 100.0 / gain
        elif droop <= 0:
            raise PFInterfaceError(f"'droop' must be positive, got {droop}.")
        lower, upper = deadband if deadband is not None else (reference_voltage,) * 2
        if lower > upper:
            raise PFInterfaceError(
                f"The lower deadband limit ({lower}) must not exceed the upper one ({upper})."
            )
        if reactive_power_limits is not None and not (
            reactive_power_limits[0] < reactive_power_limits[1]
        ):
            raise PFInterfaceError(
                f"Reactive power limits {reactive_power_limits} must be (minimum, maximum) with minimum < maximum."
            )
        obj = self._obj
        obj.av_mode = "qvchar"
        obj.pQVcurve = None
        obj.iopt_tdr = 0
        obj.ddroop = droop
        obj.udeadblow, obj.udeadbup = lower, upper
        if reactive_power_limits is not None:
            obj.Qfu_min, obj.Qfu_max = reactive_power_limits


class ElmPlantControlledBase(ABC):
    """Elm that can be part of DSL frame (has attribute 'c_pmod' that points to a composite frame, i.e. a plant model)."""

    __slots__ = ()

    @property
    def composite_frame(self) -> ElmComp:
        """The composite model (plant model) the element belongs to (`c_pmod`), or None."""
        return self._obj.c_pmod

    @composite_frame.setter
    def composite_frame(self, frame: ElmComp) -> None:
        """Set `c_pmod`. PowerFactory 2026 refuses this (`c_pmod` is read-only there); assign the element to a slot of the composite model instead (e.g. `CompositeModel.fill_free_slot`)."""
        self._obj.c_pmod = frame

    def get_network_elements_of_plant_model(
        self, condition: Callable | None = None, error_if_non_existent: bool = True
    ) -> list[PFGeneral]:
        """
        Get network elements of plant model (composite frame) on condition.

        Args:
            condition (Callable | None, optional): Condition to select network elements, e.g. 'lambda x: x.typ_id.loc_name.startswith("gov_")' to get governors. Defaults to None.
            error_if_non_existent (bool, optional): Raise exception if no objects that satisfy condition are found. Defaults to True.

        Raises:
            PFInvalidCondition: If no objects that satisfy condition are found.

        Returns:
            list[PFGeneral]: Network elements
        """
        # Imported lazily: 'comp' imports back from this module.
        from powfacpy.pf_classes.elm.comp import CompositeModel

        elmcomp = CompositeModel(self.composite_frame)
        if condition is None:
            return elmcomp.get_network_elms()
        netelms = []
        for netelm in elmcomp.get_network_elms():
            if netelm and condition(netelm):
                netelms.append(netelm)
        if error_if_non_existent and not netelms:
            raise PFInvalidCondition("No network element found.")
        return netelms