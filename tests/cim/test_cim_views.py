"""Unit tests of the CIM views (no PowerFactory): the `CimAttribute` machinery, the conversions of the `SynchronousMachine` view (units, load sign convention, parallel machines, motors and condensers) on a fake `ElmSym`, of the `PowerElectronicsConnection` view on fake `ElmGenstat` / `ElmPvsys` elements, of the `ConnectivityNode` and `PowerTransformer` views on a fake `ElmTerm` and `ElmTr2`, and of the load views (`ConformLoad` / `NonConformLoad`, `LoadResponseCharacteristic`) on a fake `ElmLod` and `TypLod`.

That the conversions match PowerFactory's own CGMES export is checked in `test_cim_export.py`.
"""

from types import SimpleNamespace

import math

import pytest

from powfacpy import cim
from powfacpy.cim import CimAttribute, CimView, cim_attribute
from powfacpy.exceptions import PFInterfaceError, PFSharedTypeError
from powfacpy.pf_classes.elm.genstat import StaticGenerator
from powfacpy.pf_classes.elm.lod import Load
from powfacpy.pf_classes.elm.pvsys import PVSystem
from powfacpy.pf_classes.elm.sym import SynchronousMachine
from powfacpy.pf_classes.elm.term import Terminal
from powfacpy.pf_classes.elm.tr2 import TransformerTwoWinding


class FakePF(SimpleNamespace):
    """Stand-in for a PowerFactory object: attributes plus `HasAttribute` / `GetAttribute` / `SetAttribute` / `GetClassName` (from the attribute `class_name`)."""

    def GetClassName(self) -> str:
        """The PowerFactory class name."""
        return self.class_name

    def HasAttribute(self, name: str) -> bool:
        """Whether the fake has the attribute."""
        return hasattr(self, name)

    def GetAttribute(self, name: str):
        """The attribute's value."""
        return getattr(self, name)

    def SetAttribute(self, name: str, value) -> None:
        """Set the attribute."""
        setattr(self, name, value)


def fake_elm_sym(**overrides) -> FakePF:
    """A fake `ElmSym`: 3 parallel 300 MVA generators of a nuclear plant in voltage control, with a fake `TypSym`.

    Args:
        **overrides: Attributes that replace the defaults.

    Returns:
        FakePF: The fake machine.
    """
    attributes = dict(
        class_name="ElmSym",
        loc_name="G 02",
        cimRdfId=["_4f1c7a52-0d7e-4b1e-9a3d-2b2f5b6c7d8e"],
        outserv=0,
        ngnum=3,
        pgini=200.0,
        qgini=50.0,
        mode_inp="PQ",
        Pmin_uc=10.0,
        Pmax_uc=250.0,
        P_max=240.0,
        outServPzero=0,
        cQ_min=-100.0,
        cQ_max=120.0,
        pQlimType=None,
        iqtype=0,
        av_mode="constv",
        usetp=1.02,
        cosgini=0.95,
        pf_recap=0,
        ip_ctrl=0,
        i_mot=0,
        aCategory="nuc",
        bus1=SimpleNamespace(cterm=SimpleNamespace(uknom=20.0)),
        c_pmod=SimpleNamespace(loc_name="Power Plant 02"),
        typ_id=FakePF(
            loc_name="Nuclear 300 MVA", sgn=300.0, ugn=16.5, cosn=0.85, h=4.3, xl=0.2, rstr=0.003, iturbo=1,
            xd=2.0, xds=0.4, xdss=0.3, xq=1.9, xqs=0.6, xqss=0.3, tds0=6.0, tdss0=0.05, tqs0=1.5, tqss0=0.035,
        ),
    )
    attributes.update(overrides)
    return FakePF(**attributes)


def view_of(**overrides) -> cim.SynchronousMachine:
    """The CIM view of a fake machine (see `fake_elm_sym` for the arguments)."""
    return SynchronousMachine(fake_elm_sym(**overrides)).cim


# ---- machinery ---------------------------------------------------------------


class Base(CimView):
    """A view with one writable attribute `a`."""

    __slots__ = ()

    @cim_attribute("EQ", "kV", source="a")
    def a(self) -> float:
        "Attribute a."
        return self._obj.a

    @a.setter
    def a(self, value: float) -> None:
        """Set attribute a."""
        self._obj.a = value


class Derived(Base):
    """A view adding a read-only attribute `b`."""

    __slots__ = ()

    @cim_attribute("SSH", "MW")
    def b(self) -> float:
        """Attribute b."""
        return self._obj.b


class Overriding(Derived):
    """A view that computes the inherited attribute `a` differently."""

    __slots__ = ()

    @cim_attribute("EQ", "kV")
    def a(self) -> float:
        """Twice the object's a."""
        return 2 * self._obj.a


def view(cls=Derived, **attributes):
    """A view of class `cls` on a fake wrapper whose object has `attributes`."""
    return cls(SimpleNamespace(_obj=SimpleNamespace(**attributes)))


@pytest.mark.unit
def test_attribute_metadata_names_the_declaring_class():
    """The metadata of an attribute, and its qualified name from the class that declares it (not the one it is looked up on)."""
    a = Derived.cim_attributes()["a"]
    assert isinstance(a, CimAttribute)
    assert (a.name, a.cim_class, a.qualified_name) == ("a", "Base", "Base.a")
    assert (a.profile, a.unit, a.source, a.__doc__) == ("EQ", "kV", "a", "Attribute a.")
    assert a.writable
    assert not Derived.cim_attributes()["b"].writable
    assert Derived.cim_attributes()["b"].qualified_name == "Derived.b"


@pytest.mark.unit
def test_overridden_attribute_keeps_declaring_class_and_position():
    """An attribute redefined in a subclass keeps the qualified name and the position of the original, with the new getter."""
    assert Overriding.cim_attributes()["a"].qualified_name == "Base.a"
    assert list(Overriding.cim_attributes()) == ["a", "b"]
    assert view(Overriding, a=1.0, b=2.0).a == 2.0


@pytest.mark.unit
def test_cim_attributes_order_and_profile_filter():
    """Inherited attributes come first; the profile filter selects one profile's attributes."""
    assert list(Derived.cim_attributes()) == ["a", "b"]
    assert list(Derived.cim_attributes("SSH")) == ["b"]
    assert Derived.cim_attributes("DY") == {}


@pytest.mark.unit
def test_to_dict_and_setter():
    """`to_dict` by name and by qualified name; setters write the object; attributes without a setter are read-only."""
    v = view(a=1.0, b=2.0)
    assert v.to_dict() == {"a": 1.0, "b": 2.0}
    assert v.to_dict("EQ", qualified=True) == {"Base.a": 1.0}
    v.a = 5.0
    assert v._obj.a == 5.0
    with pytest.raises(AttributeError):
        v.b = 1.0
    assert v.cim_class == "Derived"


@pytest.mark.unit
def test_views_have_no_instance_dict():
    """Views are slotted: assigning an unknown attribute fails instead of silently storing it."""
    with pytest.raises(AttributeError):
        view(a=1.0, b=2.0).c = 1.0


# ---- SynchronousMachine view -----------------------------------------------


@pytest.mark.unit
def test_wrapper_returns_views():
    """The wrapper's `cim` property and the associated views (generating unit, regulating control, dynamics)."""
    machine = SynchronousMachine(fake_elm_sym())
    assert isinstance(machine.cim, cim.SynchronousMachine)
    assert machine.cim.cim_class == "SynchronousMachine"
    assert isinstance(machine.cim.GeneratingUnit, cim.GeneratingUnit)
    assert isinstance(machine.cim.RegulatingControl, cim.RegulatingControl)
    assert isinstance(machine.cim.SynchronousMachineDynamics, cim.SynchronousMachineTimeConstantReactance)


@pytest.mark.unit
def test_synchronous_machine_values():
    """Values of a generator: totals over the parallel machines, load sign convention, mRID without underscore."""
    v = view_of()
    assert v.mRID == "4f1c7a52-0d7e-4b1e-9a3d-2b2f5b6c7d8e"
    assert v.name == "G 02"
    assert v.inService is True
    assert v.ratedS == pytest.approx(900.0)  # 3 parallel machines
    assert v.ratedU == 16.5
    assert v.ratedPowerFactor == 0.85
    assert v.p == pytest.approx(-600.0)
    assert v.q == pytest.approx(-150.0)
    assert v.maxQ == pytest.approx(360.0)
    assert v.minQ == pytest.approx(-300.0)
    assert v.controlEnabled is True
    assert v.type == "generator"
    assert v.operatingMode == "generator"
    assert v.referencePriority == 0


@pytest.mark.unit
def test_synchronous_machine_without_rdf_id():
    """Before the first CGMES export the element has no CIM RDF id, so the mRID is None."""
    assert view_of(cimRdfId=[]).mRID is None


@pytest.mark.unit
@pytest.mark.parametrize(
    "i_mot, pmin, off_at_zero, kind, mode, p, q",
    [
        (0, 10.0, 0, "generator", "generator", -600.0, -150.0),
        (0, 0.0, 0, "generatorOrCondenser", "generator", -600.0, -150.0),
        (0, 0.0, 1, "generator", "generator", -600.0, -150.0),  # switched off at zero power: no condenser
        (1, 10.0, 0, "motor", "motor", 600.0, 150.0),  # a motor's dispatch is the power it draws
        (2, 10.0, 0, "condenser", "condenser", 0.0, -150.0),
    ],
)
def test_machine_usage(i_mot, pmin, off_at_zero, kind, mode, p, q):
    """Kind, operating mode and the signs of p and q for generators, motors and condensers."""
    v = view_of(i_mot=i_mot, Pmin_uc=pmin, outServPzero=off_at_zero)
    assert (v.type, v.operatingMode, v.p, v.q) == (kind, mode, pytest.approx(p), pytest.approx(q))


@pytest.mark.unit
@pytest.mark.parametrize(
    "pmin, off_at_zero, mode",
    [(0.0, 0, "condenser"), (0.0, 1, "generator"), (10.0, 0, "generator")],
)
def test_idle_generator_operating_mode(pmin, off_at_zero, mode):
    """A generator at zero actual dispatch is in condenser mode if it can run as a condenser ("generatorOrCondenser"), as PowerFactory exports it."""
    assert view_of(pgini=100.0, pgini_a=0.0, Pmin_uc=pmin, outServPzero=off_at_zero).operatingMode == mode


@pytest.mark.unit
def test_synchronous_machine_setters_convert_back():
    """The setters convert from CIM (totals, load sign) back to PowerFactory's per-unit values and orientation."""
    obj = fake_elm_sym()
    v = SynchronousMachine(obj).cim
    v.p = -450.0
    assert obj.pgini == pytest.approx(150.0)
    v.q = 30.0  # absorbing
    assert obj.qgini == pytest.approx(-10.0)
    assert obj.mode_inp == "PQ"
    v.maxQ = 600.0
    v.minQ = -450.0
    assert (obj.cQ_min, obj.cQ_max) == pytest.approx((-150.0, 200.0))
    v.inService = False
    assert obj.outserv == 1
    v.operatingMode = "motor"
    assert obj.i_mot == 1
    v.p = 300.0  # motor draws 100 MW per unit
    assert obj.pgini == pytest.approx(100.0)
    v.referencePriority = 2
    assert obj.ip_ctrl == 1
    with pytest.raises(PFInterfaceError):
        v.operatingMode = "pump"


@pytest.mark.unit
def test_condenser_active_power_cannot_be_set():
    """A condenser's active power is 0 by definition; setting it raises."""
    with pytest.raises(PFInterfaceError):
        view_of(i_mot=2).p = -10.0


# ---- GeneratingUnit ------------------------------------------------------


@pytest.mark.unit
def test_generating_unit_limits_capped_by_rating():
    """The maximum operating power is the operational limit capped by the rating; the mRID is derived by PowerFactory."""
    unit = view_of().GeneratingUnit
    assert unit.maxOperatingP == pytest.approx(720.0)  # min(Pmax_uc 250, P_max 240) * 3
    assert unit.minOperatingP == pytest.approx(30.0)
    assert unit.mRID is None
    assert unit.name == "G 02"
    assert unit.cim_class == "NuclearGeneratingUnit"


@pytest.mark.unit
def test_generating_unit_of_motor_is_negated():
    """A motor's operating limits are negated and swapped (generator orientation)."""
    unit = view_of(i_mot=1).GeneratingUnit
    assert unit.maxOperatingP == pytest.approx(-30.0)
    assert unit.minOperatingP == pytest.approx(-720.0)


@pytest.mark.unit
@pytest.mark.parametrize(
    "category, cim_class",
    [("coal", "ThermalGeneratingUnit"), ("hydr", "HydroGeneratingUnit"), ("wgen", "WindGeneratingUnit"),
     ("sol", "SolarGeneratingUnit"), ("othg", "GeneratingUnit"), ("pv", "GeneratingUnit")],
)
def test_generating_unit_class_by_category(category, cim_class):
    """The CIM class of the generating unit follows the plant category."""
    assert view_of(aCategory=category).GeneratingUnit.cim_class == cim_class


@pytest.mark.unit
def test_generating_unit_setters():
    """The operating limit setters write per-unit limits and refuse a maximum above the rating."""
    obj = fake_elm_sym()
    unit = SynchronousMachine(obj).cim.GeneratingUnit
    unit.maxOperatingP = 600.0
    unit.minOperatingP = 60.0
    assert (obj.Pmin_uc, obj.Pmax_uc) == pytest.approx((20.0, 200.0))
    with pytest.raises(PFInterfaceError):
        unit.maxOperatingP = 900.0  # above the rating 3 * 240


@pytest.mark.unit
def test_derived_mrid_keeps_identified_object_name():
    """The overridden mRID of derived objects keeps the qualified name "IdentifiedObject.mRID"."""
    attribute = cim.GeneratingUnit.cim_attributes()["mRID"]
    assert attribute.qualified_name == "IdentifiedObject.mRID"


# ---- RegulatingControl ---------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    "av_mode, mode, target, multiplier",
    [
        ("constv", "voltage", 20.4, "k"),  # 1.02 * 20 kV
        ("constc", "powerFactor", 0.95, "none"),
        ("vdroop", "reactivePower", -150.0, "M"),  # 3 * 50 Mvar supplied: load sign
        ("qvchar", "reactivePower", -150.0, "M"),
    ],
)
def test_regulating_control(av_mode, mode, target, multiplier):
    """Mode, target value and unit multiplier of the regulating control for each kind of local controller."""
    v = view_of(av_mode=av_mode)
    control = v.RegulatingControl
    assert v.controlEnabled
    assert (control.mode, control.targetValue, control.targetValueUnitMultiplier) == (
        mode, pytest.approx(target), multiplier
    )
    assert control.enabled and not control.discrete


@pytest.mark.unit
def test_no_regulating_control_for_constant_q():
    """A machine with constant reactive power has no regulating control."""
    v = view_of(av_mode="constq")
    assert v.controlEnabled is False
    assert v.RegulatingControl is None


@pytest.mark.unit
def test_regulating_control_voltage_setter():
    """Setting the voltage target (kV) writes the per-unit setpoint on the terminal's nominal voltage."""
    obj = fake_elm_sym()
    SynchronousMachine(obj).cim.RegulatingControl.targetValue = 19.0
    assert obj.usetp == pytest.approx(0.95)


@pytest.mark.unit
def test_capacitive_power_factor_is_negative():
    """A capacitive power factor (`pf_recap` 1) is a negative target; setting a negative target makes the power factor capacitive."""
    obj = fake_elm_sym(av_mode="constc", pf_recap=1)
    control = SynchronousMachine(obj).cim.RegulatingControl
    assert control.targetValue == pytest.approx(-0.95)
    control.targetValue = 0.9
    assert (obj.cosgini, obj.pf_recap) == (0.9, 0)
    control.targetValue = -0.98
    assert (obj.cosgini, obj.pf_recap) == (0.98, 1)


@pytest.mark.unit
def test_actual_dispatch_is_preferred():
    """With a characteristic assigned, PowerFactory's actual dispatch (`pgini_a`, `qgini_a`, `cosgini_a`) differs from the input; the views read the actual values, as PowerFactory exports them."""
    v = view_of(pgini_a=100.0, qgini_a=10.0, cosgini_a=0.9)
    assert (v.p, v.q) == (pytest.approx(-300.0), pytest.approx(-30.0))
    assert view_of(av_mode="constc", cosgini_a=0.9).RegulatingControl.targetValue == pytest.approx(0.9)


@pytest.mark.unit
def test_zero_power_is_not_negative_zero():
    """A zero dispatch reads 0.0, not -0.0 (from the load sign factor -1), so printed values and tables show no "-0.0"; also a zero magnetising susceptance."""
    zeros = [
        view_of(pgini_a=0.0, qgini_a=0.0).p,
        view_of(pgini_a=0.0, qgini_a=0.0).q,
        view_of(av_mode="qvchar", qgini_a=0.0).RegulatingControl.targetValue,
        StaticGenerator(fake_elm_genstat(pgini=0.0, qgini=0.0)).cim.p,
        PVSystem(fake_elm_pvsys(pgini=0.0, qgini=0.0)).cim.q,
        UnsharedTransformer(fake_elm_tr2(typ={"curmg": 0.0, "pfe": 0.0})).cim.PowerTransformerEnd[0].b,
    ]
    assert [math.copysign(1.0, value) for value in zeros] == [1.0] * len(zeros)


# ---- dynamics ------------------------------------------------------------


@pytest.mark.unit
def test_dynamics_values():
    """The dynamic model: named after the composite model (or the machine), values from the type, qualified names of the declaring CIM classes."""
    dynamics = view_of().SynchronousMachineDynamics
    assert dynamics.name == "Power Plant 02"
    assert dynamics.inertia == 4.3
    assert (dynamics.xDirectSync, dynamics.xQuadTrans, dynamics.tpdo) == (2.0, 0.6, 6.0)
    assert dynamics.rotorType == "roundRotor"
    assert view_of(c_pmod=None).SynchronousMachineDynamics.name == "G 02"
    assert dynamics.cim_attributes()["xDirectSync"].qualified_name == "SynchronousMachineTimeConstantReactance.xDirectSync"
    assert dynamics.cim_attributes()["inertia"].qualified_name == "RotatingMachineDynamics.inertia"
    assert not dynamics.cim_attributes()["tpdo"].writable


@pytest.mark.unit
def test_profiles_of_synchronous_machine_attributes():
    """Qualified names and profiles of the machine's attributes."""
    attributes = cim.SynchronousMachine.cim_attributes()
    assert attributes["ratedS"].qualified_name == "RotatingMachine.ratedS"
    assert attributes["p"].qualified_name == "RotatingMachine.p"
    assert attributes["maxQ"].qualified_name == "SynchronousMachine.maxQ"
    assert attributes["mRID"].qualified_name == "IdentifiedObject.mRID"
    assert set(cim.SynchronousMachine.cim_attributes("SSH")) >= {"p", "q", "inService", "controlEnabled"}


# ---- PowerElectronicsConnection ------------------------------------------


def fake_elm_genstat(**overrides) -> FakePF:
    """A fake `ElmGenstat`: 2 parallel 100 MVA wind converters in voltage control (no type, no `i_mot`).

    Args:
        **overrides: Attributes that replace the defaults.

    Returns:
        FakePF: The fake element.
    """
    attributes = dict(
        class_name="ElmGenstat",
        loc_name="Wind 01",
        cimRdfId=["_0b6e0f0e-7a3d-4c55-8a37-55c1f29d7a10"],
        outserv=0,
        ngnum=2,
        sgn=100.0,
        pgini=60.0,
        qgini=-10.0,
        mode_inp="PQ",
        Pmin_uc=5.0,
        Pmax_uc=90.0,
        P_max=85.0,
        cQ_min=-50.0,
        cQ_max=70.0,
        pQlimType=None,
        av_mode="constv",
        usetp=1.05,
        cosgini=0.98,
        pf_recap=0,
        aCategory="wgen",
        bus1=SimpleNamespace(cterm=SimpleNamespace(uknom=20.0)),
    )
    attributes.update(overrides)
    return FakePF(**attributes)


def fake_elm_pvsys(**overrides) -> FakePF:
    """A fake `ElmPvsys`: 2 parallel 1000 kVA inverters (powers in kW/kvar/kVA), see `fake_elm_genstat` for the arguments."""
    attributes = dict(
        class_name="ElmPvsys", loc_name="PV 01", sgn=1000.0, pgini=600.0, qgini=-100.0,
        Pmin_uc=50.0, Pmax_uc=900.0, P_max=850.0, cQ_min=-500.0, cQ_max=700.0, aCategory="pv",
    )
    attributes.update(overrides)
    return fake_elm_genstat(**attributes)


@pytest.mark.unit
def test_wrappers_return_power_electronics_views():
    """The `cim` property of the static generator and PV system wrappers, and the unit behind the connection."""
    converter = StaticGenerator(fake_elm_genstat()).cim
    assert isinstance(converter, cim.PowerElectronicsConnection)
    assert isinstance(converter.PowerElectronicsUnit, cim.PowerElectronicsWindUnit)
    assert isinstance(converter.RegulatingControl, cim.RegulatingControl)
    assert isinstance(PVSystem(fake_elm_pvsys()).cim.PowerElectronicsUnit, cim.PhotoVoltaicUnit)


@pytest.mark.unit
@pytest.mark.parametrize("fake", [fake_elm_genstat, fake_elm_pvsys])
def test_power_electronics_connection_values(fake):
    """Values of a converter (MW/Mvar/MVA, also for `ElmPvsys`, whose powers are in kW): totals over the parallel units, load sign convention, rated voltage from the terminal."""
    obj = fake()
    v = StaticGenerator(obj).cim
    assert v.mRID == "0b6e0f0e-7a3d-4c55-8a37-55c1f29d7a10"
    scale = 1.0 if obj.class_name == "ElmGenstat" else 1e-3  # kW -> MW
    assert v.ratedS == pytest.approx(2 * obj.sgn * scale)
    assert v.ratedU == 20.0
    assert v.p == pytest.approx(-2 * obj.pgini * scale)
    assert v.q == pytest.approx(-2 * obj.qgini * scale)
    assert (v.minQ, v.maxQ) == (pytest.approx(2 * obj.cQ_min * scale), pytest.approx(2 * obj.cQ_max * scale))
    unit = v.PowerElectronicsUnit
    assert unit.maxP == pytest.approx(2 * obj.P_max * scale)  # operational limit capped by the rating
    assert unit.minP == pytest.approx(2 * obj.Pmin_uc * scale)
    assert unit.mRID is None
    assert unit.name == obj.loc_name
    assert v.RegulatingControl.targetValue == pytest.approx(21.0)


@pytest.mark.unit
@pytest.mark.parametrize(
    "category, cim_class",
    [("pv", "PhotoVoltaicUnit"), ("wgen", "PowerElectronicsWindUnit"), ("stor", "BatteryUnit"), ("othg", None), ("fc", None)],
)
def test_power_electronics_unit_class_by_category(category, cim_class):
    """The class of the unit follows the plant category; other categories have no unit (as in PowerFactory's export)."""
    unit = StaticGenerator(fake_elm_genstat(aCategory=category)).cim.PowerElectronicsUnit
    assert (unit.cim_class if unit is not None else None) == cim_class


@pytest.mark.unit
@pytest.mark.parametrize("pgini, p, state", [(60.0, -120.0, "discharging"), (-20.0, 40.0, "charging"), (0.0, 0.0, "empty")])
def test_battery_state(pgini, p, state):
    """A battery consuming power (negative dispatch) has a positive `p` and is charging; at zero power PowerFactory exports it as empty."""
    v = StaticGenerator(fake_elm_genstat(aCategory="stor", pgini=pgini)).cim
    assert v.p == pytest.approx(p)
    assert v.PowerElectronicsUnit.batteryState == state


@pytest.mark.unit
def test_pv_system_setters_convert_to_kw():
    """The setters of a PV system convert the CIM totals (MW, Mvar, MVA) back to the per-inverter kW/kvar/kVA of `ElmPvsys`."""
    obj = fake_elm_pvsys()
    v = PVSystem(obj).cim
    v.p = -1.5
    assert obj.pgini == pytest.approx(750.0)
    v.q = 0.2  # absorbing
    assert obj.qgini == pytest.approx(-100.0)
    v.maxQ = 1.6
    v.minQ = -1.2
    assert (obj.cQ_min, obj.cQ_max) == pytest.approx((-600.0, 800.0))
    v.ratedS = 3.0
    assert obj.sgn == pytest.approx(1500.0)
    v.PowerElectronicsUnit.maxP = 1.6
    v.PowerElectronicsUnit.minP = 0.2
    assert (obj.Pmin_uc, obj.Pmax_uc) == pytest.approx((100.0, 800.0))
    with pytest.raises(PFInterfaceError):
        v.PowerElectronicsUnit.maxP = 1.8  # above the rating 2 * 850 kW
    v.inService = False
    assert obj.outserv == 1


@pytest.mark.unit
def test_power_electronics_attribute_names():
    """Qualified names: the reactive power limits of a converter belong to `PowerElectronicsConnection`, the unit's limits to `PowerElectronicsUnit`."""
    attributes = cim.PowerElectronicsConnection.cim_attributes()
    assert attributes["maxQ"].qualified_name == "PowerElectronicsConnection.maxQ"
    assert attributes["p"].qualified_name == "PowerElectronicsConnection.p"
    assert attributes["controlEnabled"].qualified_name == "RegulatingCondEq.controlEnabled"
    assert cim.SynchronousMachine.cim_attributes()["maxQ"].qualified_name == "SynchronousMachine.maxQ"
    assert cim.BatteryUnit.cim_attributes()["maxP"].qualified_name == "PowerElectronicsUnit.maxP"
    assert cim.BatteryUnit.cim_attributes()["batteryState"].profile == "SSH"


# ---- ConnectivityNode (ElmTerm) ------------------------------------------


def fake_elm_term(**overrides) -> FakePF:
    """A fake 110 kV busbar `ElmTerm` with a high voltage limit of 1.1 p.u. and no low limit.

    Args:
        **overrides: Attributes that replace the defaults.

    Returns:
        FakePF: The fake terminal.
    """
    attributes = dict(
        class_name="ElmTerm", loc_name="Bus 1", cimRdfId=["_7d2f8c1e-3a4b-4c5d-8e9f-0a1b2c3d4e5f"],
        outserv=0, uknom=110.0, iUsage=0, vmax=1.1, vmin=0.0,
    )
    attributes.update(overrides)
    return FakePF(**attributes)


@pytest.mark.unit
def test_connectivity_node_values():
    """The terminal is the connectivity node (with its mRID); base voltage, busbar section and voltage limits are derived from it."""
    node = Terminal(fake_elm_term()).cim
    assert isinstance(node, cim.ConnectivityNode)
    assert (node.mRID, node.name) == ("7d2f8c1e-3a4b-4c5d-8e9f-0a1b2c3d4e5f", "Bus 1")
    assert (node.BaseVoltage.nominalVoltage, node.BaseVoltage.name, node.BaseVoltage.mRID) == (110.0, "110.00 kV", None)
    assert isinstance(node.Connector, cim.BusbarSection)
    assert node.Connector.inService is True
    (high,) = node.VoltageLimits
    assert (high.direction, high.name, high.normalValue, high.value) == ("high", "high limit for Bus 1", pytest.approx(121.0), pytest.approx(121.0))


@pytest.mark.unit
@pytest.mark.parametrize("usage, cim_class", [(0, "BusbarSection"), (1, "Junction"), (2, None)])
def test_connector_by_usage(usage, cim_class):
    """Busbars are busbar sections, junction nodes junctions; internal nodes have no connector."""
    connector = Terminal(fake_elm_term(iUsage=usage)).cim.Connector
    assert (connector.cim_class if connector is not None else None) == cim_class


@pytest.mark.unit
@pytest.mark.parametrize(
    "usage, vmax, vmin, directions",
    [(0, 1.1, 0.0, ["high"]), (0, 0.0, 0.0, ["high"]), (1, 1.1, 0.9, ["high", "low"]), (2, 1.1, 0.9, [])],
)
def test_voltage_limits_as_exported(usage, vmax, vmin, directions):
    """As PowerFactory exports them: the high limit always (even 0), the low limit if set, none for internal nodes."""
    limits = Terminal(fake_elm_term(iUsage=usage, vmax=vmax, vmin=vmin)).cim.VoltageLimits
    assert [limit.direction for limit in limits] == directions


@pytest.mark.unit
def test_connectivity_node_setters():
    """The base voltage and the voltage limits write the terminal's nominal voltage and per-unit limits."""
    obj = fake_elm_term(vmin=0.9)
    node = Terminal(obj).cim
    high, low = node.VoltageLimits
    assert low.normalValue == pytest.approx(99.0)
    high.value = 115.5
    assert obj.vmax == pytest.approx(1.05)
    node.BaseVoltage.nominalVoltage = 132.0
    assert obj.uknom == 132.0
    assert low.normalValue == pytest.approx(118.8)


# ---- PowerTransformer (ElmTr2) -------------------------------------------


class UnsharedTransformer(TransformerTwoWinding):
    """Transformer wrapper whose type counts as not shared (the shared-type check needs a project)."""

    __slots__ = ()

    def _writable_type(self, copy_shared_type: bool):
        """The type, without checking whether it is shared."""
        return self._obj.typ_id


def fake_elm_tr2(**overrides) -> FakePF:
    """A fake `ElmTr2`: 2 parallel 100 MVA 110/20 kV Dyn5 transformers with a tap changer on the HV side, automatic tap control of the LV voltage.

    Args:
        **overrides: Attributes that replace the defaults; `typ` a dict of type attributes.

    Returns:
        FakePF: The fake transformer.
    """
    typ = dict(
        loc_name="100 MVA 110/20 kV", strn=100.0, utrn_h=110.0, utrn_l=20.0, r1pu=0.004, x1pu=0.12, pfe=50.0, curmg=0.5, tr2cn_h="D", tr2cn_l="YN",
        itapch=1, tapchtype=0, tap_side=0, ntpmn=-8, ntpmx=8, nntap0=0, dutap=1.25,
    )
    typ.update(overrides.pop("typ", {}))
    attributes = dict(
        class_name="ElmTr2", loc_name="Trf 1", cimRdfId=["_1c2d3e4f-5a6b-4c7d-8e9f-a0b1c2d3e4f5"], outserv=0, ntnum=2,
        nntap=3, ntrcn=1, i_cont=0, t2ldc=1, usetp=1.02, usp_low=1.0, usp_up=1.04,
        bushv=SimpleNamespace(cterm=SimpleNamespace(uknom=110.0)), buslv=SimpleNamespace(cterm=SimpleNamespace(uknom=20.0)),
        typ_id=FakePF(**typ),
    )
    attributes.update(overrides)
    return FakePF(**attributes)


@pytest.mark.unit
def test_power_transformer_ends():
    """Ratings and winding connections per end; the impedance and admittance of all parallel transformers on end 1 in ohm and siemens."""
    transformer = TransformerTwoWinding(fake_elm_tr2()).cim
    assert isinstance(transformer, cim.PowerTransformer)
    assert transformer.aggregate is True
    hv, lv = transformer.PowerTransformerEnd
    assert (hv.endNumber, lv.endNumber) == (1, 2)
    assert (hv.ratedS, hv.ratedU, lv.ratedU) == (200.0, 110.0, 20.0)
    assert (hv.connectionKind, lv.connectionKind) == ("D", "Yn")
    z_base = 110.0**2 / 200.0
    assert (hv.r, hv.x) == (pytest.approx(0.004 * z_base), pytest.approx(0.12 * z_base))
    g = 50e-3 * 2 / 110.0**2
    assert hv.g == pytest.approx(g)
    assert hv.b == pytest.approx(-math.sqrt((0.005 / z_base) ** 2 - g**2))
    assert (lv.r, lv.x, lv.g, lv.b) == (0.0, 0.0, 0.0, 0.0)
    assert hv.mRID is None and hv.name == "Trf 1"
    assert hv.BaseVoltage.nominalVoltage == 110.0
    assert TransformerTwoWinding(fake_elm_tr2(ntnum=1)).cim.aggregate is False


@pytest.mark.unit
def test_ratio_tap_changer_and_control():
    """The tap changer is on the end of the tap side; its control targets the voltage of the controlled node."""
    hv, lv = TransformerTwoWinding(fake_elm_tr2()).cim.PowerTransformerEnd
    assert lv.RatioTapChanger is None
    changer = hv.RatioTapChanger
    assert isinstance(changer, cim.RatioTapChanger)
    assert (changer.highStep, changer.lowStep, changer.neutralStep, changer.normalStep, changer.step) == (8, -8, 0, 3, 3)
    assert (changer.neutralU, changer.stepVoltageIncrement, changer.ltcFlag, changer.controlEnabled) == (110.0, 1.25, True, True)
    assert changer.TransformerEnd.endNumber == 1
    control = changer.TapChangerControl
    assert (control.mode, control.discrete, control.enabled, control.targetValueUnitMultiplier) == ("voltage", True, True, "k")
    assert control.targetValue == pytest.approx(20.4)  # LV side controlled
    assert control.targetDeadband == pytest.approx(0.8)
    assert control.cim_attributes()["targetDeadband"].qualified_name == "RegulatingControl.targetDeadband"
    continuous = TransformerTwoWinding(fake_elm_tr2(i_cont=1)).cim.PowerTransformerEnd[0].RatioTapChanger.TapChangerControl
    assert (continuous.discrete, continuous.targetDeadband) == (False, None)


@pytest.mark.unit
@pytest.mark.parametrize(
    "typ, end",
    [({"tap_side": 1}, 2), ({"itapch": 0}, None), ({"tapchtype": 1}, None), ({"dutap": 0.0}, 1), ({"ntpmn": 0, "ntpmx": 0}, None)],
)
def test_tap_changer_presence(typ, end):
    """A tap changer on the LV side is on end 2; one without voltage step still counts; without a tap changer, with a phase shifter or with a single tap position there is no ratio tap changer."""
    ends = TransformerTwoWinding(fake_elm_tr2(typ=typ)).cim.PowerTransformerEnd
    assert [e.endNumber for e in ends if e.RatioTapChanger is not None] == ([end] if end else [])


@pytest.mark.unit
def test_no_tap_changer_control_without_automatic_tap_changing():
    """Without automatic tap changing (`ntrcn` 0) the tap changer has no control."""
    changer = TransformerTwoWinding(fake_elm_tr2(ntrcn=0)).cim.PowerTransformerEnd[0].RatioTapChanger
    assert changer.TapChangerControl is None
    assert not changer.ltcFlag


@pytest.mark.unit
def test_power_transformer_setters():
    """The setters write the per-unit impedance, the no-load data, the type's tap data and the controller."""
    obj = fake_elm_tr2()
    hv, lv = UnsharedTransformer(obj).cim.PowerTransformerEnd
    z_base = 110.0**2 / 200.0
    hv.x = 30.0
    hv.r = 1.0
    assert (obj.typ_id.x1pu, obj.typ_id.r1pu) == (pytest.approx(30.0 / z_base), pytest.approx(1.0 / z_base))
    b = hv.b
    hv.g = 2e-5
    assert (hv.g, hv.b) == (pytest.approx(2e-5), pytest.approx(b))
    hv.b = -1e-4
    assert (hv.g, hv.b) == (pytest.approx(2e-5), pytest.approx(-1e-4))
    with pytest.raises(PFInterfaceError):
        lv.x = 1.0  # the impedance is on end 1
    with pytest.raises(PFInterfaceError):
        hv.b = 1e-4  # capacitive
    lv.connectionKind = "Zn"
    assert obj.typ_id.tr2cn_l == "ZN"
    lv.ratedU = 21.0
    assert obj.typ_id.utrn_l == 21.0
    changer = hv.RatioTapChanger
    changer.step = -2.0
    changer.highStep = 10
    changer.stepVoltageIncrement = 1.5
    changer.controlEnabled = False
    assert (obj.nntap, obj.typ_id.ntpmx, obj.typ_id.dutap, obj.ntrcn) == (-2, 10, 1.5, 0)
    obj.ntrcn = 1
    control = changer.TapChangerControl
    control.targetValue = 20.0
    assert (obj.usetp, obj.usp_low, obj.usp_up) == (pytest.approx(1.0), pytest.approx(0.98), pytest.approx(1.02))
    control.targetDeadband = 1.0
    assert (obj.usp_low, obj.usp_up) == (pytest.approx(0.975), pytest.approx(1.025))


@pytest.mark.unit
def test_rejected_type_write_raises():
    """If PowerFactory does not keep a value written to the type, the setter raises instead of silently leaving another value."""

    class Stubborn(FakePF):
        """A type that ignores writes of `x1pu`."""

        def SetAttribute(self, name: str, value) -> None:
            """Ignore `x1pu`, set the rest."""
            if name != "x1pu":
                super().SetAttribute(name, value)

    obj = fake_elm_tr2()
    obj.typ_id = Stubborn(**vars(obj.typ_id))
    with pytest.raises(PFInterfaceError):
        UnsharedTransformer(obj).cim.PowerTransformerEnd[0].x = 30.0


# ---- EnergyConsumer (ElmLod) ---------------------------------------------


def fake_typ_lod(**overrides) -> FakePF:
    """A fake `TypLod` like PowerFactory's default "General Load Type": P constant current (bP 1, exponent 1), Q constant impedance (cQ 1, exponent 2).

    Args:
        **overrides: Attributes that replace the defaults.

    Returns:
        FakePF: The fake load type.
    """
    attributes = dict(
        class_name="TypLod", loc_name="General Load Type",
        aP=0.0, bP=1.0, kpu0=0.0, kpu1=1.0, kpu=2.0, aQ=0.0, bQ=0.0, kqu0=0.0, kqu1=1.0, kqu=2.0, kpf=0.0, kqf=0.0,
    )
    attributes.update(overrides)
    return FakePF(**attributes)


def fake_elm_lod(**overrides) -> FakePF:
    """A fake balanced `ElmLod` in input mode P, Q ("DEF") whose actual power differs from its input (as with a scaling factor, zone scaling or characteristic), with a fake `TypLod`.

    Args:
        **overrides: Attributes that replace the defaults.

    Returns:
        FakePF: The fake load.
    """
    attributes = dict(
        class_name="ElmLod", loc_name="Load 23", cimRdfId=["_125dc3cd-9a9e-4f70-b221-17a37059cb86"], outserv=0,
        plini=247.5, qlini=84.6, plini_a=193.96, qlini_a=66.3, coslini=0.946, mode_inp="DEF", i_sym=0, i_scale=1,
        typ_id=fake_typ_lod(),
    )
    attributes.update(overrides)
    return FakePF(**attributes)


@pytest.mark.unit
def test_energy_consumer_values():
    """A load is an energy consumer with its actual power (as exported), in the load sign convention of PowerFactory's loads."""
    load = Load(fake_elm_lod()).cim
    assert isinstance(load, cim.ConformLoad)
    assert (load.mRID, load.name, load.inService) == ("125dc3cd-9a9e-4f70-b221-17a37059cb86", "Load 23", True)
    assert (load.p, load.q) == (193.96, 66.3)
    assert load.to_dict(profile="SSH") == {"inService": True, "p": 193.96, "q": 66.3}
    assert math.copysign(1.0, Load(fake_elm_lod(plini_a=-0.0)).cim.p) == 1.0  # 0.0, not -0.0


@pytest.mark.unit
@pytest.mark.parametrize("i_scale, cim_class", [(1, "ConformLoad"), (0, "NonConformLoad")])
def test_load_class_by_load_scaling(i_scale, cim_class):
    """Loads adjusted by load scaling are conform loads, the others non-conform loads, as PowerFactory exports them."""
    assert Load(fake_elm_lod(i_scale=i_scale)).cim.cim_class == cim_class


@pytest.mark.unit
@pytest.mark.parametrize(
    "type_values, exponents, fractions",
    [
        # PowerFactory's default type: one term each -> exponent model
        ({}, (1.0, 2.0), None),
        # one term each with fractional exponents, also through the a and b terms
        (dict(aP=1.0, bP=0.0, kpu0=0.4, aQ=0.0, bQ=1.0, kqu1=1.3), (0.4, 1.3), None),
        # ZIP with exponents 0, 1, 2
        (dict(aP=0.2, bP=0.3, aQ=0.1, bQ=0.6), None, ((0.2, 0.3, 0.5), (0.1, 0.6, 0.3))),
        # exponent 1.6 counts as impedance, 0 as power
        (dict(aP=0.5, bP=0.0, kpu0=1.6, kpu=0.0), None, ((0.5, 0.0, 0.5), (0.0, 0.0, 1.0))),
        # any exponent other than 0 and 1 is impedance (0.4, 1.4)
        (dict(aP=0.5, bP=0.5, kpu0=0.4, kpu1=1.4), None, ((0.0, 0.0, 1.0), (0.0, 0.0, 1.0))),
        # terms of the same class add up
        (dict(aP=0.3, bP=0.3, kpu0=1.0, kpu1=1.0, kqu=0.0), None, ((0.0, 0.6, 0.4), (1.0, 0.0, 0.0))),
        # P with one term but Q with two: a ZIP model for both
        (dict(bP=0.0, kpu=1.6, aQ=0.5), None, ((0.0, 0.0, 1.0), (0.5, 0.0, 0.5))),
    ],
)
def test_load_response_as_exported(type_values, exponents, fractions):
    """The load type's voltage dependence as PowerFactory exports it (the cases were exported with PowerFactory 2026 SP3): an exponent model if P and Q each have one term, else ZIP fractions (power, current, impedance) by the terms' exponents."""
    response = Load(fake_elm_lod(typ_id=fake_typ_lod(**type_values))).cim.LoadResponse
    assert (response.name, response.mRID) == ("General Load Type", None)
    assert response.exponentModel is (exponents is not None)
    if exponents is not None:
        assert (response.pVoltageExponent, response.qVoltageExponent) == pytest.approx(exponents)
        assert response.pConstantPower is None and response.qConstantImpedance is None
    else:
        assert response.pVoltageExponent is None and response.qVoltageExponent is None
        p_fractions = (response.pConstantPower, response.pConstantCurrent, response.pConstantImpedance)
        q_fractions = (response.qConstantPower, response.qConstantCurrent, response.qConstantImpedance)
        assert (p_fractions, q_fractions) == (pytest.approx(fractions[0]), pytest.approx(fractions[1]))


@pytest.mark.unit
def test_load_without_type_is_constant_impedance():
    """A load without a load type gets PowerFactory's derived constant impedance characteristic."""
    response = Load(fake_elm_lod(typ_id=None)).cim.LoadResponse
    assert (response.name, response.exponentModel) == ("LRC_ConstantImpedance", False)
    assert (response.pConstantImpedance, response.pConstantPower, response.qConstantImpedance, response.qConstantCurrent) == (1.0, 0.0, 1.0, 0.0)


@pytest.mark.unit
def test_load_setters_write_the_inputs():
    """`p` and `q` write the inputs `plini`, `qlini`: `p` keeps the power factor in mode P, cos(phi), `q` switches to P, Q keeping P, and a mode without an active power input is switched to P, Q keeping Q."""
    obj = fake_elm_lod()
    load = Load(obj).cim
    load.p, load.q = 100.0, 20.0
    assert (obj.plini, obj.qlini, obj.mode_inp) == (100.0, 20.0, "DEF")

    obj = fake_elm_lod(mode_inp="PC")
    Load(obj).cim.p = 50.0
    assert (obj.plini, obj.mode_inp) == (50.0, "PC")
    Load(obj).cim.q = 10.0
    assert (obj.plini, obj.qlini, obj.mode_inp) == (50.0, 10.0, "DEF")

    obj = fake_elm_lod(mode_inp="SC")
    Load(obj).cim.p = 30.0
    assert (obj.plini, obj.qlini, obj.mode_inp) == (30.0, 84.6, "DEF")


@pytest.mark.unit
def test_unbalanced_load_setters_raise():
    """The power of an unbalanced load is given per phase, which the setters cannot distribute."""
    load = Load(fake_elm_lod(i_sym=1)).cim
    with pytest.raises(PFInterfaceError):
        load.p = 10.0
    with pytest.raises(PFInterfaceError):
        load.q = 1.0


# ---- Shared types ---------------------------------------------------------


class SharedMachine(SynchronousMachine):
    """Machine wrapper whose type is shared with two other machines (the shared-type check needs a project otherwise)."""

    __slots__ = ()

    def get_elements_sharing_type(self):
        """Two fake machines with the same type."""
        return [FakePF(loc_name="G 05"), FakePF(loc_name="G 03")]


class SharedTransformer(TransformerTwoWinding):
    """Transformer wrapper whose type is shared with another transformer."""

    __slots__ = ()

    def get_elements_sharing_type(self):
        """A fake transformer with the same type."""
        return [FakePF(loc_name="Trf 2")]


@pytest.mark.unit
@pytest.mark.parametrize(
    "view, attribute, type_attribute",
    [
        (lambda obj: SharedMachine(obj).cim, "ratedU", "ugn"),
        (lambda obj: SharedMachine(obj).cim, "ratedS", "sgn"),
        (lambda obj: SharedMachine(obj).cim.SynchronousMachineDynamics, "inertia", "h"),
        (lambda obj: SharedMachine(obj).cim.SynchronousMachineDynamics, "statorLeakageReactance", "xl"),
    ],
)
def test_shared_machine_type_error_names_both_ways(view, attribute, type_attribute):
    """A setter of a shared type raises `PFSharedTypeError` with a message in terms of the view: the attribute, the other machines, `make_type_private` to change only this machine, and the type attribute to change all of them (not the `copy_shared_type` argument of the wrapper, which the view does not have)."""
    obj = fake_elm_sym()
    with pytest.raises(PFSharedTypeError) as raised:
        setattr(view(obj), attribute, 1.0)
    message = str(raised.value)
    assert f"Setting `{attribute}`" in message
    assert f"'{obj.typ_id.loc_name}' of 'G 02'" in message
    assert "2 other element(s) use as well (G 03, G 05)" in message
    assert "make_type_private()" in message
    assert f"`typ_id.{type_attribute}` of the element" in message
    assert "copy_shared_type" not in message
    assert raised.value.element is obj and len(raised.value.others) == 2


@pytest.mark.unit
def test_shared_transformer_type_error_names_the_written_attribute():
    """For a transformer end, the message names the per-unit type attribute the setter writes."""
    obj = fake_elm_tr2()
    with pytest.raises(PFSharedTypeError, match=r"Setting `x` .*Trf 2.*`typ_id\.x1pu` of the element"):
        SharedTransformer(obj).cim.PowerTransformerEnd[0].x = 30.0


@pytest.mark.unit
def test_shared_type_error_of_the_wrapper_names_its_argument():
    """The wrapper's own setters keep pointing to their `copy_shared_type` argument."""
    with pytest.raises(PFSharedTypeError, match="copy_shared_type=True"):
        SharedMachine(fake_elm_sym()).set_rated_apparent_power(100.0)


# ---- Tables ---------------------------------------------------------------


@pytest.mark.unit
def test_table_of_views():
    """`cim.table` gives one row per view, indexed by name, with further columns from functions of the view; wrappers stand for their view, and views of different classes give the union of their attributes."""
    machine = SynchronousMachine(fake_elm_sym())
    pv = PVSystem(fake_elm_pvsys())
    frame = cim.table([machine.cim, pv], profile="EQ", columns={"class": lambda view: view.cim_class})
    assert list(frame.index) == ["G 02", "PV 01"]
    assert list(frame["class"]) == ["SynchronousMachine", "PowerElectronicsConnection"]
    assert frame.loc["G 02", "ratedS"] == machine.cim.ratedS
    assert frame.loc["G 02", "ratedPowerFactor"] == machine.cim.ratedPowerFactor
    assert frame.loc["PV 01", "ratedPowerFactor"] != frame.loc["PV 01", "ratedPowerFactor"]  # NaN: no such attribute

    qualified = cim.table([machine], profile="SSH", qualified=True)
    assert qualified.index.name == "IdentifiedObject.name"
    assert qualified.loc["G 02", "RotatingMachine.p"] == machine.cim.p
    assert cim.table([machine], index=None).index.tolist() == [0]
