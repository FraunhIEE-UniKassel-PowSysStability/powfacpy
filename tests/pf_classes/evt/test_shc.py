"""Tests of the short-circuit event wrapper (`powfacpy.pf_classes.evt.shc`): the CIM fault mapping without PowerFactory (unit), and with PowerFactory that the events are accepted and fault the right phases in an unbalanced RMS simulation."""

import cmath
import math
from types import SimpleNamespace

import pytest

from powfacpy.applications.dynamic_simulation import DynamicSimulation
from powfacpy.applications.results import Results
from powfacpy.exceptions import PFInterfaceError
from powfacpy.pf_classes.evt.shc import (
    CLEAR,
    SINGLE_PHASE_TO_GROUND,
    THREE_PHASE,
    TWO_PHASE,
    TWO_PHASE_TO_GROUND,
    ShortCircuitEvent,
    clear_attributes,
    fault_attributes,
    fault_type,
)
from powfacpy.pf_classes.protocols import PFApp


class FakeEvtShc(SimpleNamespace):
    """Stand-in for an `EvtShc` with PowerFactory's defaults and `SetAttribute`."""

    def __init__(self) -> None:
        """An event with PowerFactory's default attributes (a bolted three-phase fault)."""
        super().__init__(i_shc=0, i_pspgf=0, i_p2psc=0, i_p2pgf=0, ZfaultInp=0, R_f=0.0, X_f=0.0)

    def SetAttribute(self, name: str, value) -> None:
        """Set the attribute."""
        setattr(self, name, value)


# ---- the mapping, without PowerFactory --------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    "kind, phases, expected",
    [
        ("lineToLine", "ABC", THREE_PHASE),
        ("lineToGround", "ABC", THREE_PHASE),
        ("lineToLineToGround", "ABC", THREE_PHASE),
        ("lineToLine", "BC", TWO_PHASE),
        ("lineToGround", "A", SINGLE_PHASE_TO_GROUND),
        ("lineToLineToGround", "AC", TWO_PHASE_TO_GROUND),
        ("lineToGround", "AB", None),
        ("lineToLine", "A", None),
        ("lineToLineToGround", "B", None),
    ],
)
def test_fault_type(kind, phases, expected):
    """CIM kind and phases give PowerFactory's fault type; three phases are a three-phase fault whatever the kind, and combinations PowerFactory has no type for give None."""
    assert fault_type(kind, phases) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    "kind, phases, selection",
    [
        ("lineToGround", "A", {"i_pspgf": 0}),
        ("lineToGround", "B", {"i_pspgf": 1}),
        ("lineToGround", "C", {"i_pspgf": 2}),
        ("lineToLine", "AB", {"i_p2psc": 0}),
        ("lineToLine", "BC", {"i_p2psc": 1}),
        ("lineToLine", "AC", {"i_p2psc": 2}),
        ("lineToLine", "CA", {"i_p2psc": 2}),
        ("lineToLineToGround", "AB", {"i_p2pgf": 0}),
        ("lineToLineToGround", "CB", {"i_p2pgf": 1}),
        ("lineToLineToGround", "ca", {"i_p2pgf": 2}),
        ("lineToLine", "ABC", {}),
    ],
)
def test_fault_attributes_select_the_phases(kind, phases, selection):
    """The phase selection goes to the attribute of the fault type (any order and case of the phase letters); a three-phase fault has none. The impedance is bolted and given as R and X."""
    attributes = fault_attributes(kind, phases)
    assert attributes == {"i_shc": fault_type(kind, phases), **selection, "ZfaultInp": 0, "R_f": 0.0, "X_f": 0.0}


@pytest.mark.unit
@pytest.mark.parametrize(
    "kind, phases, impedance, expected",
    [
        ("lineToGround", "C", {"r_ground": 2.5, "x_ground": 4.0}, 2.5 + 4.0j),
        ("lineToLine", "BC", {"r_line_to_line": 3.0, "x_line_to_line": 1.0}, 3.0 + 1.0j),
        ("lineToLine", "ABC", {"r_line_to_line": 3.0, "x_line_to_line": 6.0}, 1.0 + 2.0j),
        ("lineToGround", "ABC", {"r_ground": 3.0, "x_ground": 1.0}, 3.0 + 1.0j),
        ("lineToLineToGround", "ABC", {"r_ground": 2.0, "r_line_to_line": 6.0}, 1.0),
        ("lineToLineToGround", "ABC", {"r_ground": 2.0}, 0.0),
        ("lineToLineToGround", "BC", {"r_line_to_line": 5.0}, 0.0),
    ],
)
def test_fault_impedance(kind, phases, impedance, expected):
    """PowerFactory's fault impedance for a CIM impedance: the ground part phase to ground, the line-to-line part between two phases, a third of the line-to-line delta per phase of a three-phase fault, both in parallel for a three-phase fault to ground, and nothing (bolted) where a bolted part shorts the impedance."""
    attributes = fault_attributes(kind, phases, **impedance)
    assert complex(attributes["R_f"], attributes["X_f"]) == pytest.approx(expected)


@pytest.mark.unit
@pytest.mark.parametrize(
    "kind, phases, impedance",
    [
        ("lineToLineToGround", "AB", {"r_ground": 1.0}),
        ("lineToGround", "A", {"x_line_to_line": 1.0}),
        ("lineToGround", "ABC", {"r_line_to_line": 1.0}),
        ("lineToLine", "BC", {"r_ground": 1.0}),
    ],
)
def test_impedances_that_cannot_be_mapped_raise(kind, phases, impedance):
    """A two-phase-to-ground fault with a ground impedance (PowerFactory has no line-to-line connection then), and an impedance part the kind has no use for, raise."""
    with pytest.raises(PFInterfaceError):
        fault_attributes(kind, phases, **impedance)


@pytest.mark.unit
@pytest.mark.parametrize("kind, phases", [("lineToGround", "AB"), ("lineToLine", "D"), ("lineToLine", "AAB"), ("lineToLine", "")])
def test_invalid_faults_raise(kind, phases):
    """Combinations without a PowerFactory fault type and invalid phase codes raise."""
    with pytest.raises(PFInterfaceError):
        fault_attributes(kind, phases)


@pytest.mark.unit
@pytest.mark.parametrize(
    "kind, phases, read",
    [
        ("lineToLine", "ABC", ("lineToLine", "ABC")),
        ("lineToGround", "ABC", ("lineToLine", "ABC")),
        ("lineToGround", "B", ("lineToGround", "B")),
        ("lineToLine", "CA", ("lineToLine", "AC")),
        ("lineToLineToGround", "BC", ("lineToLineToGround", "BC")),
    ],
)
def test_wrapper_round_trip(kind, phases, read):
    """`set_fault` writes the event, `fault` reads it back (three-phase faults as "lineToLine" on "ABC", phases in CIM order)."""
    event = ShortCircuitEvent(FakeEvtShc())
    event.set_fault(kind, phases)
    assert event.fault == read and not event.is_clearing


@pytest.mark.unit
def test_clearing_event():
    """A clearing event has fault type "clear" and no fault."""
    event = ShortCircuitEvent(FakeEvtShc())
    event.set_clear()
    assert event.is_clearing and event.fault is None
    assert clear_attributes() == {"i_shc": CLEAR}


# ---- with PowerFactory ---------------------------------------------------------

STUDY_CASE = r"Study Cases\2.1 Simulation Fault Bus 16 Stable"
BUS = r"Network Model\Network Data\Grid\Bus 16"


@pytest.fixture
def simulation(pf_app: PFApp, activate_39_bus_new_england_test_project):
    """The dynamic simulation interface on the 39-bus project, with a copy of the study case activated and its events cleared; the copy is deleted afterwards, so the study case keeps its events (the tutorials use them)."""
    sim = DynamicSimulation(pf_app)
    original = sim.act_prj.activate_study_case(STUDY_CASE)
    case = sim.act_prj.copy_single_obj(original, original.GetParent(), new_name="powfacpy short-circuit test")
    case.Activate()
    sim.clear_all_dyn_sim_events()
    yield sim
    original.Activate()
    case.Delete()


def test_created_events_are_accepted(simulation: DynamicSimulation):
    """Every mapped fault is accepted by PowerFactory and reads back the same; the clearing event follows the fault."""
    for kind, phases in [("lineToLine", "ABC"), ("lineToGround", "C"), ("lineToLine", "AB"), ("lineToLineToGround", "AC")]:
        fault, clear = simulation.create_short_circuit_event("fault", BUS, 0.1, kind, phases, clear_time=0.2)
        expected = fault_attributes(kind, phases)
        assert {name: fault.GetAttribute(name) for name in expected} == expected
        assert fault.fault == ShortCircuitEvent(fault._obj).fault
        assert clear.is_clearing and clear.time == pytest.approx(0.2) and clear.p_target == fault.p_target
    fault, = simulation.create_short_circuit_event("fault", BUS, 0.1, "lineToGround", "A", r_ground=3.0, x_ground=1.5)
    assert (fault.R_f, fault.X_f) == (pytest.approx(3.0), pytest.approx(1.5))
    with pytest.raises(PFInterfaceError):
        simulation.create_short_circuit_event("fault", BUS, 0.2, clear_time=0.1)


@pytest.mark.parametrize("phase", ["A", "B", "C"])
def test_single_phase_fault_hits_the_selected_phase(simulation: DynamicSimulation, phase: str):
    """In an unbalanced RMS simulation, a bolted single-phase-to-ground fault on `phase` collapses that phase's voltage at the bus and not the others'."""
    act_prj = simulation.act_prj
    variables = ["m:u:A", "m:u:B", "m:u:C"]
    act_prj.add_results_variable(BUS, variables)
    simulation.create_short_circuit_event("fault", BUS, 0.05, "lineToGround", phase, clear_time=0.2)
    simulation.initialize_and_run_sim({"iopt_net": "rst", "tstart": 0.0}, {"tstop": 0.1})
    results = Results(act_prj.app)
    during_fault = {variable[-1]: results.get_list_with_results_of_variable_from_elmres(BUS, variable)[-1] for variable in variables}
    assert during_fault[phase] < 0.05
    assert all(value > 0.5 for name, value in during_fault.items() if name != phase)


# ---- the fault impedance in a simulation ---------------------------------------

BENCH_PROJECT = "powfacpy_fault_impedance_test"
#: Nominal voltage of the bench, kV.
BENCH_VOLTAGE = 10.0
Z_GROUND = 3.0 + 1.0j
Z_LINE_TO_LINE = 4.0 + 2.0j


@pytest.fixture(scope="module")
def fault_bench_project(pf_app: PFApp):
    """A throwaway project with one terminal fed by an external grid (Z1 = Z2 = Z0, star point grounded), deleted afterwards."""
    user = pf_app.GetCurrentUser()
    for old in user.GetContents(BENCH_PROJECT + ".IntPrj"):
        old.Deactivate()
        old.Delete()
    project = pf_app.CreateProject(BENCH_PROJECT, "Grid")
    project.Activate()
    grid = pf_app.GetCalcRelevantObjects("*.ElmNet")[0]
    terminal = grid.CreateObject("ElmTerm", "F")
    terminal.uknom = BENCH_VOLTAGE
    source = grid.CreateObject("ElmXnet", "Source")
    source.bus1 = terminal.CreateObject("StaCubic", "Cub_1")
    for name, value in {"bustp": "SL", "usetp": 1.0, "snss": 100.0, "rntxn": 0.1, "z2tz1": 1.0, "x0tx1": 1.0, "r0tx0": 0.1, "cgnd": 0}.items():
        source.SetAttribute(name, value)
    yield project, terminal, source
    project.Deactivate()
    project.Delete()


@pytest.fixture
def fault_bench(pf_app: PFApp, fault_bench_project):
    """Run a fault on the bench: a function of the `EvtShc` attributes returning the phase voltages (kV, line to ground) at the fault and the currents into it (kA) during the fault, as complex phasors from an unbalanced RMS simulation."""
    project, terminal, source = fault_bench_project
    project.Activate()
    inc, sim = pf_app.GetFromStudyCase("ComInc"), pf_app.GetFromStudyCase("ComSim")
    events, results = pf_app.GetFromStudyCase("IntEvt"), pf_app.GetFromStudyCase("ElmRes")
    inc.SetAttribute("iopt_sim", "rms")
    inc.SetAttribute("iopt_net", "rst")
    inc.tstart, inc.dtgrd, inc.p_resvar, inc.p_event = 0.0, 0.001, results, events
    sim.tstop = 0.2
    for phase in "ABC":
        for variable in (f"m:ur:{phase}", f"m:ui:{phase}"):
            results.AddVariable(terminal, variable)
        for variable in (f"m:I:bus1:{phase}", f"m:phii:bus1:{phase}"):
            results.AddVariable(source, variable)

    def run(attributes: dict) -> tuple[dict[str, complex], dict[str, complex]]:
        """Apply the fault from 0.1 s and return (voltages, currents) per phase at 0.15 s."""
        found = events.GetContents("fault.EvtShc")  # reused: deleting an event of the active study case does not remove it
        event = found[0] if found else events.CreateObject("EvtShc", "fault")
        event.p_target, event.time = terminal, 0.1
        for name, value in attributes.items():
            event.SetAttribute(name, value)
        assert inc.Execute() == 0 and sim.Execute() == 0
        results.Load()
        rows = results.GetNumberOfRows()
        row = min(range(rows), key=lambda r: abs(results.GetValue(r, -1)[1] - 0.15))

        def value(obj, variable: str) -> float:
            """The result of `variable` of `obj` in the selected row."""
            return results.GetValue(row, results.FindColumn(obj, variable))[1]

        base = BENCH_VOLTAGE / math.sqrt(3.0)
        voltages = {p: complex(value(terminal, f"m:ur:{p}"), value(terminal, f"m:ui:{p}")) * base for p in "ABC"}
        # the source current is reported out of the source, i.e. into the fault
        currents = {p: cmath.rect(value(source, f"m:I:bus1:{p}"), math.radians(value(source, f"m:phii:bus1:{p}"))) for p in "ABC"}
        results.Release()
        return voltages, currents

    return run


@pytest.mark.parametrize(
    "kind, phases, z_ground, z_line_to_line",
    [
        ("lineToGround", "B", Z_GROUND, 0j),
        ("lineToLine", "BC", 0j, Z_LINE_TO_LINE),
        ("lineToLine", "ABC", 0j, Z_LINE_TO_LINE),
        ("lineToGround", "ABC", Z_GROUND, 0j),
        ("lineToLineToGround", "ABC", Z_GROUND, Z_LINE_TO_LINE),
    ],
)
def test_fault_impedance_is_the_cim_impedance(fault_bench, kind, phases, z_ground, z_line_to_line):
    """The simulated fault currents are those of the CIM fault circuit: each faulted phase draws its voltage over the ground part to ground and its voltage differences over the line-to-line part to the other faulted phases; healthy phases draw nothing."""
    attributes = fault_attributes(kind, phases, r_ground=z_ground.real, x_ground=z_ground.imag, r_line_to_line=z_line_to_line.real, x_line_to_line=z_line_to_line.imag)
    voltages, currents = fault_bench(attributes)
    for phase in "ABC":
        expected = 0j
        if phase in phases:
            if z_ground:
                expected += voltages[phase] / z_ground
            if z_line_to_line:
                expected += sum((voltages[phase] - voltages[other]) / z_line_to_line for other in phases if other != phase)
        assert abs(currents[phase] - expected) < 1e-3 * max(abs(c) for c in currents.values()), phase


def test_two_phase_fault_to_ground_is_bolted_to_ground(fault_bench):
    """A two-phase-to-ground fault with only a line-to-line impedance bolts both phases to ground, as in the CIM circuit (the line-to-line part carries no current)."""
    voltages, currents = fault_bench(fault_attributes("lineToLineToGround", "BC", r_line_to_line=4.0, x_line_to_line=2.0))
    assert abs(voltages["B"]) < 1e-3 and abs(voltages["C"]) < 1e-3
    assert abs(currents["A"]) < 1e-3 < abs(currents["B"])
