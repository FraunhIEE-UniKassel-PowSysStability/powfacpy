"""Tests for `QVCharacteristicBase.set_qv_characteristic` (Q(V) droop of `StaticGenerator` / `PVSystem` in the load flow, without a station controller).

The load-flow tests build a small synthetic feeder (slack - line - unit) inside the ``39_bus_with_der`` copy and check the solved reactive power against the droop law Q = qgini - S_r * 100 / droop * (u - u_ref).
"""

import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, r".\src")

from powfacpy.base.active_project import ActiveProject
from powfacpy.applications.networks import Networks
from powfacpy.pf_classes.elm.genstat import StaticGenerator
from powfacpy.pf_classes.elm.pvsys import PVSystem
from powfacpy.exceptions import PFInterfaceError


@pytest.fixture
def feeder(pf_app, activate_39_bus_with_der_test_project):
    """Slack (20 kV) - 10 km line - terminal with a 10 MVA static generator and a 10 MVA PV system (PV system out of service by default)."""
    act_prj = ActiveProject(pf_app)
    act_prj.activate_study_case(r"Study Cases\QDS")
    networks = Networks(pf_app)
    net_data = act_prj.network_data_folder

    def cleanup():
        for leftover in net_data.GetContents("QV Test.ElmNet"):
            leftover.Delete()

    cleanup()

    net = act_prj.create_in_folder("QV Test.ElmNet", net_data)
    net.Activate()
    bus_a = act_prj.create_in_folder("A.ElmTerm", net)
    bus_b = act_prj.create_in_folder("B.ElmTerm", net)
    bus_a.uknom = bus_b.uknom = 20.0
    slack = act_prj.create_in_folder("Slack.ElmXnet", net)
    slack.bus1 = networks.get_vacant_cubicle_of_terminal(bus_a)
    slack.bustp = "SL"
    slack.usetp = 1.0
    line_type = act_prj.create_in_folder("Line.TypLne", net)
    line_type.uline, line_type.sline = 20.0, 1.0
    line_type.rline, line_type.xline = 0.1, 0.4
    line = act_prj.create_in_folder("Line.ElmLne", net)
    line.typ_id, line.dline = line_type, 10.0
    line.bus1 = networks.get_vacant_cubicle_of_terminal(bus_a)
    line.bus2 = networks.get_vacant_cubicle_of_terminal(bus_b)

    def add(class_name, name, scale):
        elm = act_prj.create_in_folder(f"{name}.{class_name}", net)
        elm.bus1 = networks.get_vacant_cubicle_of_terminal(bus_b)
        elm.sgn, elm.pgini, elm.qgini = 10.0 * scale, 8.0 * scale, 0.0
        return elm

    gen = add("ElmGenstat", "Gen", 1.0)  # MVA / MW
    pv = add("ElmPvsys", "PV", 1000.0)  # kVA / kW
    pv.outserv = 1
    act_prj.activate_study_case(r"Study Cases\QDS")  # refresh calc-relevant set

    def run_load_flow():
        assert pf_app.GetFromStudyCase("ComLdf").Execute() == 0
        return bus_b.GetAttribute("m:u")

    yield SimpleNamespace(
        gen=gen, pv=pv, slack=slack, bus=bus_b, run_load_flow=run_load_flow
    )
    cleanup()


def reactive_power(elm) -> float:
    """Solved reactive power [Mvar], generator orientation."""
    return elm.GetAttribute("m:Q:bus1")


def test_droop_without_deadband(feeder):
    gen = StaticGenerator(feeder.gen)
    gen.set_qv_characteristic(5.0)
    assert feeder.gen.av_mode == "qvchar"

    u = feeder.run_load_flow()
    assert u > 1.0  # the unit raises the feeder voltage, so it absorbs Q
    assert reactive_power(feeder.gen) == pytest.approx(-10.0 * 100 / 5.0 * (u - 1.0), rel=1e-3)


def test_gain_equals_droop_and_rated_power_includes_parallel_units(feeder):
    feeder.gen.ngnum = 2  # S_r = 20 MVA
    gen = StaticGenerator(feeder.gen)
    gen.set_qv_characteristic(gain=40.0, reference_voltage=1.01)
    assert feeder.gen.ddroop == pytest.approx(2.5)

    u = feeder.run_load_flow()
    assert reactive_power(feeder.gen) == pytest.approx(-20.0 * 40.0 * (u - 1.01), rel=1e-3)


def test_dispatched_reactive_power_shifts_the_characteristic(feeder):
    gen = StaticGenerator(feeder.gen)
    gen.set_power_dispatch(8.0, 1.0)
    gen.set_qv_characteristic(5.0)

    u = feeder.run_load_flow()
    assert reactive_power(feeder.gen) == pytest.approx(1.0 - 200.0 * (u - 1.0), rel=1e-3)


def test_deadband(feeder):
    gen = StaticGenerator(feeder.gen)
    gen.set_qv_characteristic(5.0, deadband=(0.98, 1.02))
    feeder.run_load_flow()
    assert reactive_power(feeder.gen) == pytest.approx(0.0, abs=1e-6)  # u inside band

    feeder.slack.usetp = 1.04  # push u above the upper limit
    u = feeder.run_load_flow()
    assert u > 1.02
    assert reactive_power(feeder.gen) == pytest.approx(-200.0 * (u - 1.02), rel=1e-3)


def test_reactive_power_limits(feeder):
    gen = StaticGenerator(feeder.gen)
    gen.set_qv_characteristic(1.0, reactive_power_limits=(-0.5, 0.5))
    feeder.run_load_flow()
    assert reactive_power(feeder.gen) == pytest.approx(-0.5, rel=1e-3)


def test_pv_system(feeder):
    feeder.gen.outserv, feeder.pv.outserv = 1, 0
    pv = PVSystem(feeder.pv)
    pv.set_qv_characteristic(5.0)
    assert feeder.pv.av_mode == "qvchar"

    u = feeder.run_load_flow()
    assert reactive_power(feeder.pv) == pytest.approx(-200.0 * (u - 1.0), rel=1e-3)


@pytest.mark.unit
@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"droop": 5.0, "gain": 20.0},
        {"droop": 0.0},
        {"gain": -1.0},
        {"droop": 5.0, "deadband": (1.02, 0.98)},
        {"droop": 5.0, "reactive_power_limits": (1.0, -1.0)},
    ],
)
def test_invalid_arguments_raise_before_writing(kwargs):
    obj = SimpleNamespace(av_mode="constq")
    with pytest.raises(PFInterfaceError):
        StaticGenerator(obj).set_qv_characteristic(**kwargs)
    assert obj.av_mode == "constq"


if __name__ == "__main__":
    pytest.main([__file__])
