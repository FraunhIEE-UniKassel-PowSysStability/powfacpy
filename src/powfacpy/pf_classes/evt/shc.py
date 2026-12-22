"""Short-circuit events (`EvtShc`) of dynamic simulations, described with the CIM fault vocabulary.

A fault is given as in CIM's `Fault` class: its `kind` (`PhaseConnectedFaultKind`), the faulted `phases` (`PhaseCode`) and its impedance (`FaultImpedance`, in ohm). `fault_attributes` translates such a description into the `EvtShc` attributes (fault type `i_shc`, the phase selection, the fault impedance `R_f`, `X_f`); it needs no PowerFactory, so simulator-independent code (e.g. a test plan) can use it. `ShortCircuitEvent` wraps an `EvtShc` and writes and reads the fault in these terms.

Example:

    from powfacpy.pf_classes.evt.shc import ShortCircuitEvent, fault_attributes

    fault_attributes("lineToGround", "B", r_ground=2.0)
    # {'i_shc': 2, 'i_pspgf': 1, 'ZfaultInp': 0, 'R_f': 2.0, 'X_f': 0.0}

    event = ShortCircuitEvent(evt_shc)
    event.set_fault("lineToLine", "BC")
    event.fault                             # ('lineToLine', 'BC')
"""

from __future__ import annotations

from typing import Literal

from powfacpy.base.base import BaseChildStatic
from powfacpy.exceptions import PFInterfaceError
from powfacpy.pf_classes.protocols import EvtShc

#: Kinds of short circuit, as CIM `PhaseConnectedFaultKind` (without `lineOpen`, an open conductor, which is no short circuit).
FaultKind = Literal["lineToGround", "lineToLine", "lineToLineToGround"]

#: Faulted phases, the three-phase subset of CIM `PhaseCode`.
PhaseCode = Literal["ABC", "AB", "BC", "AC", "A", "B", "C"]

#: PowerFactory fault types (`EvtShc.i_shc`). PowerFactory has further types for networks modelled with a neutral conductor, which are not mapped.
THREE_PHASE, TWO_PHASE, SINGLE_PHASE_TO_GROUND, TWO_PHASE_TO_GROUND, CLEAR = 0, 1, 2, 3, 4

#: Phase selection of a single-phase fault (`EvtShc.i_pspgf`).
_SINGLE_PHASE: dict[str, int] = {"A": 0, "B": 1, "C": 2}
#: Phase selection of a two-phase fault, with or without ground (`EvtShc.i_p2psc`, `i_p2pgf`: a-b, b-c, c-a).
_TWO_PHASES: dict[str, int] = {"AB": 0, "BC": 1, "AC": 2}
#: The attribute holding the phase selection, by fault type.
_PHASE_ATTRIBUTE: dict[int, str] = {SINGLE_PHASE_TO_GROUND: "i_pspgf", TWO_PHASE: "i_p2psc", TWO_PHASE_TO_GROUND: "i_p2pgf"}
#: Fault impedance input as resistance and reactance (`EvtShc.ZfaultInp`), so that `R_f` and `X_f` are the inputs.
_IMPEDANCE_AS_R_X = 0


def _normalised_phases(phases: str) -> str:
    """The phases in CIM order ("CA" -> "AC", "ba" -> "AB").

    Raises:
        PFInterfaceError: If `phases` is empty or names other phases than A, B, C, or one twice.
    """
    letters = phases.upper()
    if not letters or set(letters) - set("ABC") or len(set(letters)) != len(letters):
        raise PFInterfaceError(f"Invalid phases {phases!r}; expected a CIM PhaseCode such as 'ABC', 'AB' or 'A'.")
    return "".join(sorted(letters))


def fault_type(kind: FaultKind, phases: PhaseCode | str) -> int | None:
    """PowerFactory's fault type (`EvtShc.i_shc`) for a CIM fault.

    A fault on all three phases is a three-phase fault, whatever the kind.

    Args:
        kind: The kind of fault (CIM `PhaseConnectedFaultKind`).

        phases: The faulted phases (CIM `PhaseCode`, e.g. "ABC", "BC", "A").

    Returns:
        int | None: The fault type, or None if PowerFactory has none for the combination (e.g. "lineToGround" on two phases, "lineToLine" on one).

    Raises:
        PFInterfaceError: If `phases` is not a valid phase code.
    """
    count = len(_normalised_phases(phases))
    if count == 3:
        return THREE_PHASE
    if kind == "lineToLine" and count == 2:
        return TWO_PHASE
    if kind == "lineToGround" and count == 1:
        return SINGLE_PHASE_TO_GROUND
    if kind == "lineToLineToGround" and count == 2:
        return TWO_PHASE_TO_GROUND
    return None


def fault_attributes(
    kind: FaultKind = "lineToLine",
    phases: PhaseCode | str = "ABC",
    *,
    r_ground: float = 0.0,
    x_ground: float = 0.0,
    r_line_to_line: float = 0.0,
    x_line_to_line: float = 0.0,
) -> dict[str, int | float]:
    """The `EvtShc` attributes for a CIM fault: fault type, phase selection and fault impedance.

    The impedance follows CIM's `FaultImpedance` (ohm): the ground part between each faulted phase and ground, the line-to-line part between each pair of faulted phases; a part of 0 is bolted. PowerFactory's event has one fault impedance Zf = `R_f` + j`X_f`, which sits, by fault type (determined by RMS and EMT simulation, PowerFactory 2026 SP3):

    - single-phase-to-ground: between the phase and ground, so Zf is the ground part;
    - two-phase: between the two phases (the whole loop impedance), so Zf is the line-to-line part;
    - three-phase: in each phase, to a common star point, so Zf is the ground part for a "lineToGround" fault, the star equivalent (a third) of the line-to-line delta for a "lineToLine" fault, and the two in parallel for a "lineToLineToGround" fault (exact for balanced fault currents);
    - two-phase-to-ground: in each faulted phase, to a common point bolted to ground, i.e. each phase to ground through Zf and nothing between the phases. A CIM fault cannot describe that unless the ground part is 0 (both phases bolted to ground; the line-to-line part then carries no current), so a ground part raises: model the impedance as a branch to the fault location, or set `R_f`, `X_f` of the event directly.

    A part the kind has no use for (the line-to-line part of a "lineToGround" fault, the ground part of a "lineToLine" fault) raises.

    Args:
        kind: The kind of fault (CIM `PhaseConnectedFaultKind`). Defaults to "lineToLine", which with the default phases is a three-phase fault.

        phases: The faulted phases (CIM `PhaseCode`). Defaults to "ABC".

        r_ground: Resistance between each faulted phase and ground, ohm.

        x_ground: Reactance between each faulted phase and ground, ohm.

        r_line_to_line: Resistance between the faulted phases, ohm.

        x_line_to_line: Reactance between the faulted phases, ohm.

    Returns:
        dict[str, int | float]: The attributes: `i_shc`, the phase selection (`i_pspgf`, `i_p2psc` or `i_p2pgf`; none for a three-phase fault), `ZfaultInp`, `R_f`, `X_f`.

    Raises:
        PFInterfaceError: If PowerFactory has no fault type for `kind` on `phases`, if the kind has no use for a given impedance part, or for a two-phase-to-ground fault with a ground impedance (see above).
    """
    normalised = _normalised_phases(phases)
    shc_type = fault_type(kind, normalised)
    if shc_type is None:
        raise PFInterfaceError(f"PowerFactory has no short-circuit type for a {kind!r} fault on phases {phases!r}.")
    ground = complex(r_ground, x_ground)
    line_to_line = complex(r_line_to_line, x_line_to_line)
    if kind == "lineToGround" and line_to_line:
        raise PFInterfaceError("A 'lineToGround' fault has no line-to-line impedance.")
    if kind == "lineToLine" and ground:
        raise PFInterfaceError("A 'lineToLine' fault has no ground impedance.")
    if shc_type == SINGLE_PHASE_TO_GROUND:
        impedance = ground
    elif shc_type == TWO_PHASE:
        impedance = line_to_line
    elif shc_type == TWO_PHASE_TO_GROUND:
        if ground:
            raise PFInterfaceError(
                f"PowerFactory's two-phase-to-ground fault puts its impedance in each faulted phase, joined at a point bolted to ground, "
                f"which no CIM fault impedance with a ground part describes ({kind!r} on {phases!r}): model the impedance as a branch to the "
                "fault location, or set R_f and X_f of the event directly."
            )
        impedance = 0j  # both phases bolted to ground: the line-to-line part carries no current
    elif kind == "lineToGround":
        impedance = ground
    elif kind == "lineToLine":
        impedance = line_to_line / 3.0  # the star equivalent of the delta between the phases
    else:
        impedance = _parallel(ground, line_to_line / 3.0)
    attributes: dict[str, int | float] = {"i_shc": shc_type}
    if shc_type in _PHASE_ATTRIBUTE:
        selection = _SINGLE_PHASE if shc_type == SINGLE_PHASE_TO_GROUND else _TWO_PHASES
        attributes[_PHASE_ATTRIBUTE[shc_type]] = selection[normalised]
    attributes.update(ZfaultInp=_IMPEDANCE_AS_R_X, R_f=float(impedance.real), X_f=float(impedance.imag))
    return attributes


def _parallel(first: complex, second: complex) -> complex:
    """Two impedances in parallel; a bolted one (0) shorts the other."""
    if not first or not second:
        return 0j
    return first * second / (first + second)


def clear_attributes() -> dict[str, int]:
    """The `EvtShc` attributes of an event that clears the short circuit at its target."""
    return {"i_shc": CLEAR}


class ShortCircuitEvent(BaseChildStatic):
    """A short-circuit event (`EvtShc`) of a dynamic simulation, written and read with the CIM fault vocabulary (see the module docstring).

    The event's target (`p_target`, a terminal or a line), its time (`time`) and its other attributes are reached through the wrapper as usual. Create the event with `DynamicSimulation.create_short_circuit_event`.
    """

    __slots__ = ()

    def __init__(self, obj: EvtShc) -> None:
        """Wrap the `EvtShc` `obj`."""
        super().__init__(obj)
        self._obj: EvtShc

    def __new__(cls, *args, **kwargs) -> EvtShc | ShortCircuitEvent:
        """Implemented only to add type hints for the created instance.

        Returns:
            EvtShc | ShortCircuitEvent: New instance
        """
        instance = super().__new__(cls)
        return instance

    def set_fault(
        self,
        kind: FaultKind = "lineToLine",
        phases: PhaseCode | str = "ABC",
        *,
        r_ground: float = 0.0,
        x_ground: float = 0.0,
        r_line_to_line: float = 0.0,
        x_line_to_line: float = 0.0,
    ) -> None:
        """Make the event apply a fault, given as in CIM (see `fault_attributes` for the arguments and the supported impedances).

        Raises:
            PFInterfaceError: If PowerFactory has no fault type for the combination, or the impedance cannot be mapped.
        """
        attributes = fault_attributes(
            kind, phases, r_ground=r_ground, x_ground=x_ground, r_line_to_line=r_line_to_line, x_line_to_line=x_line_to_line
        )
        for name, value in attributes.items():
            self._obj.SetAttribute(name, value)

    def set_clear(self) -> None:
        """Make the event clear the short circuit at its target."""
        self._obj.SetAttribute("i_shc", CLEAR)

    @property
    def is_clearing(self) -> bool:
        """Whether the event clears a short circuit (fault type "clear")."""
        return self._obj.i_shc == CLEAR

    @property
    def fault(self) -> tuple[FaultKind, PhaseCode] | None:
        """The fault the event applies as (CIM kind, phases), or None if the event clears a short circuit or has a fault type that is not mapped (e.g. one with a neutral conductor). A three-phase fault reads ("lineToLine", "ABC")."""
        shc_type = self._obj.i_shc
        if shc_type == THREE_PHASE:
            return "lineToLine", "ABC"
        if shc_type == SINGLE_PHASE_TO_GROUND:
            return "lineToGround", _key(_SINGLE_PHASE, self._obj.i_pspgf)
        if shc_type == TWO_PHASE:
            return "lineToLine", _key(_TWO_PHASES, self._obj.i_p2psc)
        if shc_type == TWO_PHASE_TO_GROUND:
            return "lineToLineToGround", _key(_TWO_PHASES, self._obj.i_p2pgf)
        return None


def _key(mapping: dict[str, int], code: int) -> str:
    """The key of `mapping` whose value is `code`."""
    return next(key for key, value in mapping.items() if value == code)
