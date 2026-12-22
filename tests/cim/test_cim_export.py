"""The CIM views against PowerFactory's own CGMES 3.0 export (needs PowerFactory).

The 39-bus project is exported (EQ, SSH, DY) and every attribute of every machine's views (machine, generating unit, regulating control, dynamics) is compared with the exported value of the same object. The machine is matched by mRID; the other objects, whose mRID PowerFactory derives during the export, through the machine's references. This checks units, signs, parallel machines, motors, condensers and controller modes against the authoritative mapping, and with a second export after setting values through the views, the setters.

The same is done for the static generators (`ElmGenstat`) and PV systems (`ElmPvsys`) of the 39-bus project with DER (connection, power electronics unit, regulating control); its elements have time characteristics on their dispatch, which checks that the views read the actual dispatch.

The loads of the 39-bus project with DER (conform and non-conform load, load response characteristic) are compared with the same project's export; most have a time characteristic on their power.

Finally the 39-bus terminals (connectivity node, base voltage, busbar section or junction, voltage limits) and two-winding transformers (power transformer, ends, ratio tap changer, tap changer control).
"""

import math

import pytest

from powfacpy.applications.model_exchange import CGMES
from powfacpy.cim import CimView
from powfacpy.pf_classes.elm.genstat import StaticGenerator
from powfacpy.pf_classes.elm.lod import Load
from powfacpy.pf_classes.elm.pvsys import PVSystem
from powfacpy.pf_classes.elm.sym import SynchronousMachine
from powfacpy.pf_classes.elm.term import Terminal
from powfacpy.pf_classes.elm.tr2 import TransformerTwoWinding
from powfacpy.pf_classes.protocols import PFApp

from powfacpy.cim.rdf import CgmesObject, read_cgmes_folder, referencing

PROFILES = "eq ssh dy"


def export(pf_app: PFApp, folder) -> dict[str, CgmesObject]:
    """Export the active grid (EQ, SSH, DY) as XML files to `folder` and read them.

    Args:
        pf_app: The PowerFactory application.

        folder: The output folder.

    Returns:
        dict[str, CgmesObject]: The exported objects by mRID.
    """
    CGMES(pf_app).cgmes_export(str(folder), selected_profiles=PROFILES, as_zip=False)
    return read_cgmes_folder(str(folder))


def matches(value, exported: str) -> bool:
    """Whether a view value equals an exported value (booleans as "true"/"false", numbers with a relative tolerance of 1e-5 for PowerFactory's single precision, strings exactly)."""
    if isinstance(value, bool):
        return exported == ("true" if value else "false")
    if isinstance(value, (int, float)):
        return math.isclose(value, float(exported), rel_tol=1e-5, abs_tol=1e-6)
    return str(value) == exported


def mismatches(view: CimView, obj: CgmesObject, prefix: str) -> dict[str, tuple]:
    """Attributes whose view value differs from the export: name -> (view value, exported value or None if not exported). Values the view cannot know (None, e.g. derived mRIDs) are skipped."""
    differences = {}
    for attribute, value in view.iter_values():
        if value is None:
            continue
        exported = obj.values.get(attribute.qualified_name)
        if exported is None and attribute.qualified_name == "Equipment.aggregate" and value is False:
            continue  # PowerFactory omits aggregate when it is false
        if exported is None or not matches(value, exported):
            differences[f"{prefix}{attribute.qualified_name}"] = (value, exported)
    if view.cim_class not in obj.classes:
        differences[f"{prefix}class"] = (view.cim_class, sorted(obj.classes))
    return differences


def compare_control(view, exported: CgmesObject, objects: dict[str, CgmesObject]) -> dict[str, tuple]:
    """Compare the regulating control of a view (`RegulatingCondEq`) with the exported one: both must exist or both be missing.

    Args:
        view: The view of the regulating equipment.

        exported: The exported regulating equipment.

        objects: The exported objects by mRID.

    Returns:
        dict[str, tuple]: The differences, see `mismatches`, prefixed with "RegulatingControl/".
    """
    control = objects.get(exported.values.get("RegulatingCondEq.RegulatingControl"))
    if view.RegulatingControl is None or control is None:
        if (view.RegulatingControl is None) != (control is None):
            return {"RegulatingControl": (view.RegulatingControl, control)}
        return {}
    return mismatches(view.RegulatingControl, control, "RegulatingControl/")


def compare(machine: SynchronousMachine, objects: dict[str, CgmesObject]) -> dict[str, tuple]:
    """Compare a machine's views (machine, generating unit, regulating control, dynamics) with the exported objects.

    Args:
        machine: The machine.

        objects: The exported objects by mRID.

    Returns:
        dict[str, tuple]: The differences, see `mismatches`; the attributes of the associated objects are prefixed with "GeneratingUnit/", "RegulatingControl/" and "Dynamics/".
    """
    view = machine.cim
    assert view.mRID in objects, f"{view.name}: mRID {view.mRID} not exported"
    exported = objects[view.mRID]
    differences = mismatches(view, exported, "")

    unit = objects.get(exported.values.get("RotatingMachine.GeneratingUnit"))
    assert unit is not None, f"{view.name}: no generating unit exported"
    differences.update(mismatches(view.GeneratingUnit, unit, "GeneratingUnit/"))

    differences.update(compare_control(view, exported, objects))

    (dynamics,) = referencing(objects, "SynchronousMachineDynamics.SynchronousMachine", view.mRID)
    differences.update(mismatches(view.SynchronousMachineDynamics, dynamics, "Dynamics/"))
    return differences


def compare_converter(converter: StaticGenerator | PVSystem, objects: dict[str, CgmesObject]) -> dict[str, tuple]:
    """Compare a converter's views (power electronics connection and unit, regulating control) with the exported objects.

    Args:
        converter: The static generator or PV system.

        objects: The exported objects by mRID.

    Returns:
        dict[str, tuple]: The differences, see `mismatches`; the attributes of the associated objects are prefixed with "Unit/" and "RegulatingControl/".
    """
    view = converter.cim
    assert view.mRID in objects, f"{view.name}: mRID {view.mRID} not exported"
    exported = objects[view.mRID]
    differences = mismatches(view, exported, "")
    unit = objects.get(exported.values.get("PowerElectronicsConnection.PowerElectronicsUnit"))
    if view.PowerElectronicsUnit is None or unit is None:
        if (view.PowerElectronicsUnit is None) != (unit is None):
            differences["Unit"] = (view.PowerElectronicsUnit, unit)
    else:
        differences.update(mismatches(view.PowerElectronicsUnit, unit, "Unit/"))
    differences.update(compare_control(view, exported, objects))
    return differences


def compare_all(elements: dict, objects: dict[str, CgmesObject], comparison=compare) -> dict:
    """The differences (see `compare`, or the given `comparison`) of all elements that have any, by element name."""
    differences = {name: comparison(element, objects) for name, element in elements.items()}
    return {name: d for name, d in differences.items() if d}


@pytest.fixture
def machines(activate_39_bus_new_england_test_project, pf_app: PFApp) -> dict[str, SynchronousMachine]:
    """The 39-bus machines, varied to cover the cases of the mapping."""
    syms = {s.loc_name: s for s in pf_app.GetCalcRelevantObjects("*.ElmSym")}
    g = syms
    g["G 02"].ngnum = 3                     # parallel machines
    g["G 02"].mode_inp = "PQ"
    g["G 02"].pgini = 100.0
    g["G 03"].Pmax_uc, g["G 03"].Pmin_uc = 700.0, 50.0  # operational max above the rating
    g["G 04"].av_mode = "constq"            # no regulating control
    g["G 04"].mode_inp = "PQ"
    g["G 04"].qgini = 50.0
    g["G 05"].Pmin_uc = 0.0                 # generatorOrCondenser
    t = SynchronousMachine(g["G 06"]).make_type_private()  # salient pole, distinct type values; rated voltage != terminal voltage
    t.iturbo, t.ugn, t.rstr, t.xl, t.h = 0, 17.0, 0.0023, 0.17, 3.3
    g["G 06"].aCategory = "wgen"
    g["G 07"].i_mot = 1                     # motor
    g["G 07"].mode_inp = "PQ"
    g["G 07"].qgini = 30.0
    g["G 08"].i_mot = 2                     # condenser
    g["G 08"].mode_inp = "PQ"
    g["G 08"].qgini = 20.0
    if g["G 08"].c_pmod:                    # the project copy is shared by the module's tests
        g["G 08"].c_pmod.Delete()           # dynamics without composite model
    g["G 09"].av_mode = "vdroop"            # reactive power control
    g["G 09"].mode_inp = "PQ"
    g["G 09"].qgini = 40.0
    g["G 09"].pmaxratf = 0.8                # rating factor
    g["G 09"].aCategory = "bgas"
    g["G 10"].av_mode = "constc"            # power factor control
    g["G 10"].mode_inp = "PC"
    g["G 10"].cosgini = 0.95
    g["G 10"].pf_recap = 1                  # capacitive: negative target
    g["G 10"].aCategory = "sol"
    return {name: SynchronousMachine(s) for name, s in syms.items()}


def test_views_match_export(machines, pf_app: PFApp, tmp_path):
    """Every attribute of every machine's views equals PowerFactory's exported value."""
    objects = export(pf_app, tmp_path)
    assert compare_all(machines, objects) == {}


def test_setters_match_export(machines, pf_app: PFApp, tmp_path):
    """Values set through the views are exported as set, and all views still match the export afterwards."""
    machine = machines["G 02"]
    machine.make_type_private()
    view = machine.cim
    view.ratedS = 1200.0
    view.ratedU = 20.0
    view.p = -600.0
    view.q = 90.0
    view.maxQ = 500.0
    view.minQ = -200.0
    view.GeneratingUnit.maxOperatingP = 900.0  # below the rating, 3 * 400 MVA * 0.85
    view.GeneratingUnit.minOperatingP = 100.0
    view.RegulatingControl.targetValue = 16.0
    view.SynchronousMachineDynamics.inertia = 5.5
    view.SynchronousMachineDynamics.xDirectSync = 1.8
    machines["G 07"].cim.p = 400.0          # motor
    objects = export(pf_app, tmp_path)
    exported = objects[view.mRID].values
    assert float(exported["RotatingMachine.ratedS"]) == pytest.approx(1200.0, rel=1e-5)
    assert float(exported["RotatingMachine.ratedU"]) == pytest.approx(20.0, rel=1e-5)
    assert float(exported["RotatingMachine.p"]) == pytest.approx(-600.0, rel=1e-5)
    assert float(exported["RotatingMachine.q"]) == pytest.approx(90.0, rel=1e-5)
    assert float(exported["SynchronousMachine.maxQ"]) == pytest.approx(500.0, rel=1e-5)
    assert float(exported["SynchronousMachine.minQ"]) == pytest.approx(-200.0, rel=1e-5)
    unit = objects[exported["RotatingMachine.GeneratingUnit"]].values
    assert float(unit["GeneratingUnit.maxOperatingP"]) == pytest.approx(900.0, rel=1e-5)
    assert float(unit["GeneratingUnit.minOperatingP"]) == pytest.approx(100.0, rel=1e-5)
    control = objects[exported["RegulatingCondEq.RegulatingControl"]].values
    assert float(control["RegulatingControl.targetValue"]) == pytest.approx(16.0, rel=1e-5)
    (dynamics,) = referencing(objects, "SynchronousMachineDynamics.SynchronousMachine", view.mRID)
    assert float(dynamics.values["RotatingMachineDynamics.inertia"]) == pytest.approx(5.5, rel=1e-5)
    assert float(dynamics.values["SynchronousMachineTimeConstantReactance.xDirectSync"]) == pytest.approx(1.8, rel=1e-5)
    assert float(objects[machines["G 07"].cim.mRID].values["RotatingMachine.p"]) == pytest.approx(400.0, rel=1e-5)
    assert compare_all(machines, objects) == {}


def drop_characteristics(element) -> None:
    """Delete the characteristic references (e.g. a time characteristic of `pgini`) stored inside an element."""
    for child in element.GetContents():
        if child.GetClassName().startswith("Cha"):
            child.Delete()


@pytest.fixture
def converters(activate_39_bus_with_der_test_project, pf_app: PFApp) -> dict:
    """The static generators and PV systems of the 39-bus project with DER, varied to cover the cases of the mapping. All have a time characteristic on `pgini`; it is kept on the elements whose dispatch is not set (their actual dispatch `pgini_a` differs from `pgini`)."""
    g = {e.loc_name: e for e in pf_app.GetCalcRelevantObjects("*.ElmGenstat")}
    pv = {e.loc_name: e for e in pf_app.GetCalcRelevantObjects("*.ElmPvsys")}
    for name in ("Gen Wind 07_stat", "Wind_01_stat", "Wind_03_stat", "PV_01", "PV_03", "PV_05"):
        drop_characteristics({**g, **pv}[name])
    g["Gen Wind 06_stat"].ngnum = 3                             # parallel units, characteristic kept
    g["Gen Wind 06_stat"].mode_inp = "PQ"
    g["Gen Wind 06_stat"].qgini = 42.0
    g["Gen Wind 07_stat"].aCategory, g["Gen Wind 07_stat"].aSubCategory = "stor", "battery"
    g["Gen Wind 07_stat"].pgini = -20.0                         # charging battery
    g["Gen Wind 08_stat"].aCategory = "pv"
    g["Gen Wind 08_stat"].av_mode = "constq"                    # no regulating control
    g["Gen Wind 09_stat"].aCategory = "othg"                    # no unit
    g["Gen Wind 09_stat"].av_mode = "constc"
    g["Gen Wind 09_stat"].mode_inp = "PC"
    g["Gen Wind 09_stat"].cosgini, g["Gen Wind 09_stat"].pf_recap = 0.95, 1
    g["Gen Wind 10_stat"].av_mode = "qvchar"                    # reactive power control
    g["Gen Wind 10_stat"].mode_inp = "PQ"
    g["Gen Wind 10_stat"].qgini = 30.0
    g["Wind_01_stat"].Pmin_uc, g["Wind_01_stat"].Pmax_uc = 20.0, 100.0
    g["Wind_01_stat"].pgini = 60.0
    g["Wind_02_stat"].outserv = 1
    g["Wind_03_stat"].aCategory, g["Wind_03_stat"].aSubCategory = "stor", ""  # battery at zero power
    g["Wind_03_stat"].pgini = 0.0
    g["Wind_04_stat"].Pmax_uc = 250.0                           # operational max above the rating
    g["Wind_05_stat"].av_mode = "vdroop"
    g["Wind_05_stat"].mode_inp = "PQ"
    g["Wind_05_stat"].qgini = 25.0
    pv["PV_01"].ngnum = 2                                       # kW, parallel inverters
    pv["PV_01"].mode_inp = "PQ"
    pv["PV_01"].qgini = 10000.0
    pv["PV_02"].av_mode = "qvchar"
    pv["PV_02"].mode_inp = "PQ"
    pv["PV_02"].qgini = 5000.0
    pv["PV_03"].pgini = 30000.0
    pv["PV_04"].av_mode = "constc"
    pv["PV_04"].mode_inp = "PC"
    pv["PV_04"].cosgini, pv["PV_04"].pf_recap = 0.9, 1
    pv["PV_05"].Pmin_uc, pv["PV_05"].Pmax_uc = 1000.0, 100000.0
    pv["PV_05"].pgini = 50000.0
    return {**{n: StaticGenerator(e) for n, e in g.items()}, **{n: PVSystem(e) for n, e in pv.items()}}


def test_converter_views_match_export(converters, pf_app: PFApp, tmp_path):
    """Every attribute of every static generator's and PV system's views equals PowerFactory's exported value; so do the machine attributes of the project's synchronous machines, whose dispatch has a time characteristic."""
    assert any(c.pgini_a != c.pgini for c in converters.values())  # the characteristics are effective
    objects = export(pf_app, tmp_path)
    assert compare_all(converters, objects, compare_converter) == {}
    # The project's disconnected wind machines (replaced by the static generators) are not exported.
    machines = [SynchronousMachine(s).cim for s in pf_app.GetCalcRelevantObjects("*.ElmSym") if s.bus1 is not None]
    assert any(m._obj.pgini_a != m._obj.pgini for m in machines)
    differences = {m.name: mismatches(m, objects[m.mRID], "") for m in machines}
    assert {name: d for name, d in differences.items() if d} == {}


def test_converter_setters_match_export(converters, pf_app: PFApp, tmp_path):
    """Values set through the views of a PV system (kW) and a static generator are exported as set, and all views still match the export afterwards."""
    pv = converters["PV_01"].cim
    pv.ratedS = 400.0
    pv.p = -100.0
    pv.q = 20.0
    pv.maxQ = 150.0
    pv.minQ = -120.0
    pv.PowerElectronicsUnit.maxP = 300.0                        # below the rating, 400 MVA * 0.85
    pv.PowerElectronicsUnit.minP = 10.0
    pv.RegulatingControl.targetValue = 17.0
    battery = converters["Gen Wind 07_stat"].cim
    battery.p = 30.0                                            # charging
    converters["Gen Wind 09_stat"].cim.RegulatingControl.targetValue = -0.97
    objects = export(pf_app, tmp_path)
    exported = objects[pv.mRID].values
    for attribute, value in (("ratedS", 400.0), ("p", -100.0), ("q", 20.0), ("maxQ", 150.0), ("minQ", -120.0)):
        assert float(exported[f"PowerElectronicsConnection.{attribute}"]) == pytest.approx(value, rel=1e-5), attribute
    unit = objects[exported["PowerElectronicsConnection.PowerElectronicsUnit"]].values
    assert float(unit["PowerElectronicsUnit.maxP"]) == pytest.approx(300.0, rel=1e-5)
    assert float(unit["PowerElectronicsUnit.minP"]) == pytest.approx(10.0, rel=1e-5)
    control = objects[exported["RegulatingCondEq.RegulatingControl"]].values
    assert float(control["RegulatingControl.targetValue"]) == pytest.approx(17.0, rel=1e-5)
    assert float(objects[battery.mRID].values["PowerElectronicsConnection.p"]) == pytest.approx(30.0, rel=1e-5)
    pf_control = objects[objects[converters["Gen Wind 09_stat"].cim.mRID].values["RegulatingCondEq.RegulatingControl"]].values
    assert float(pf_control["RegulatingControl.targetValue"]) == pytest.approx(-0.97, rel=1e-5)
    assert compare_all(converters, objects, compare_converter) == {}


# ---- loads ---------------------------------------------------------------


def compare_load(load: Load, objects: dict[str, CgmesObject]) -> dict[str, tuple]:
    """Compare a load's views (conform or non-conform load, load response characteristic) with the exported objects.

    Args:
        load: The load.

        objects: The exported objects by mRID.

    Returns:
        dict[str, tuple]: The differences, see `mismatches`; the attributes of the load response characteristic are prefixed with "LoadResponse/".
    """
    view = load.cim
    assert view.mRID in objects, f"{view.name}: mRID {view.mRID} not exported"
    exported = objects[view.mRID]
    differences = mismatches(view, exported, "")
    response = objects.get(exported.values.get("EnergyConsumer.LoadResponse"))
    assert response is not None, f"{view.name}: no load response characteristic exported"
    differences.update(mismatches(view.LoadResponse, response, "LoadResponse/"))
    return differences


def load_type(template, name: str, **values):
    """The load type `name` next to `template` (created as a copy of it at the first call), with the given values.

    Args:
        template: A load type (`TypLod`) of the project.

        name: The name of the type.

        **values: Attributes of the type to set.

    Returns:
        The load type.
    """
    folder = template.GetParent()
    (typ,) = folder.GetContents(f"{name}.TypLod") or [folder.AddCopy(template, name)]
    for attribute, value in values.items():
        typ.SetAttribute(attribute, value)
    return typ


@pytest.fixture
def loads(activate_39_bus_with_der_test_project, pf_app: PFApp) -> dict[str, Load]:
    """The loads of the 39-bus project with DER, varied to cover the cases of the mapping. Most have a time characteristic on `plini` (their actual power `plini_a` differs from `plini`); the scaling factor and a zone's scaling come on top of it."""
    lod = {e.loc_name: e for e in pf_app.GetCalcRelevantObjects("*.ElmLod")}
    general = lod["Load_03"].typ_id
    lod["Load_03"].typ_id = load_type(general, "ZIP type", aP=0.2, bP=0.3, kpu0=0.0, kpu1=1.0, kpu=2.0, aQ=0.1, bQ=0.6, kqu0=0.0, kqu1=1.0, kqu=2.0)
    lod["Load_04"].typ_id = load_type(general, "Exponent type", aP=1.0, bP=0.0, kpu0=0.4, aQ=0.0, bQ=1.0, kqu1=1.3)
    lod["Load_07"].typ_id = load_type(general, "Mixed type", aP=0.5, bP=0.0, kpu0=1.6, kpu=0.0, aQ=0.0, bQ=0.0, kqu=2.0, kpf=1.5, kqf=-0.7)
    lod["Load_08"].typ_id = None                                # constant impedance
    lod["Load_12"].scale0 = 0.5
    lod["Load_15"].outserv = 1
    lod["Load_16"].mode_inp = "PC"
    lod["Load_16"].coslini, lod["Load_16"].pf_recap = 0.9, 1    # capacitive
    lod["Load_18"].i_scale = 0                                  # non-conform load
    lod["Load_20"].plini, lod["Load_20"].qlini = -50.0, -10.0
    lod["Load_21"].i_sym = 1                                    # unbalanced: the sum of the phases
    lod["Load_21"].plinir, lod["Load_21"].plinis, lod["Load_21"].plinit = 10.0, 20.0, 30.0
    lod["Load_21"].qlinir, lod["Load_21"].qlinis, lod["Load_21"].qlinit = 1.0, 2.0, 3.0
    grid = lod["Load_23"].GetParent()
    zone = grid.GetContents("Load test zone.ElmZone") or [grid.CreateObject("ElmZone", "Load test zone")]
    zone[0].curscale = 0.8
    for name in ("Load_23", "Load_24"):
        lod[name].bus1.cterm.cpZone = zone[0]
    lod["Load_24"].scale0 = 0.5
    return {name: Load(element) for name, element in lod.items()}


def test_load_views_match_export(loads, pf_app: PFApp, tmp_path):
    """Every attribute of every load's views equals PowerFactory's exported value: the actual power (characteristics, scaling factor, zone scaling, unbalanced phases), the load class and the load response characteristic of each load type."""
    assert any(load.plini_a != load.plini for load in loads.values())  # the characteristics are effective
    assert {load.cim.cim_class for load in loads.values()} == {"ConformLoad", "NonConformLoad"}
    assert {load.cim.LoadResponse.exponentModel for load in loads.values()} == {True, False}
    objects = export(pf_app, tmp_path)
    assert compare_all(loads, objects, compare_load) == {}


def test_load_setters_match_export(loads, pf_app: PFApp, tmp_path):
    """Powers set through the views are exported as set (for loads without characteristics and scaling), also when the setter changes the input mode; all views still match the export afterwards."""
    for name in ("Load_25", "Load_26"):
        drop_characteristics(loads[name]._obj)
    pq = loads["Load_25"].cim
    pq.p, pq.q = 123.0, 45.0
    loads["Load_26"].mode_inp = "SC"                            # S, cos(phi): P is no input
    reactive_power = loads["Load_26"].qlini
    s_cos = loads["Load_26"].cim
    s_cos.p = 77.0
    assert loads["Load_26"].mode_inp == "DEF"
    objects = export(pf_app, tmp_path)
    assert float(objects[pq.mRID].values["EnergyConsumer.p"]) == pytest.approx(123.0, rel=1e-5)
    assert float(objects[pq.mRID].values["EnergyConsumer.q"]) == pytest.approx(45.0, rel=1e-5)
    assert float(objects[s_cos.mRID].values["EnergyConsumer.p"]) == pytest.approx(77.0, rel=1e-5)
    assert float(objects[s_cos.mRID].values["EnergyConsumer.q"]) == pytest.approx(reactive_power, rel=1e-5)
    assert compare_all(loads, objects, compare_load) == {}


# ---- terminals and transformers ----------------------------------------


def compare_terminal(terminal: Terminal, objects: dict[str, CgmesObject]) -> dict[str, tuple]:
    """Compare a terminal's views (connectivity node, base voltage, connector, voltage limits) with the exported objects.

    The base voltage is found through the node's voltage level, the connector (busbar section or junction) through the CGMES terminal at the node, the voltage limits through the operational limit sets of the CGMES terminals at the node and their limit types.

    Args:
        terminal: The terminal.

        objects: The exported objects by mRID.

    Returns:
        dict[str, tuple]: The differences, see `mismatches`, prefixed with "BaseVoltage/", "Connector/" and "<direction>VoltageLimit/".
    """
    view = terminal.cim
    assert view.mRID in objects, f"{view.name}: mRID {view.mRID} not exported"
    node = objects[view.mRID]
    differences = mismatches(view, node, "")
    level = objects[node.values["ConnectivityNode.ConnectivityNodeContainer"]]
    differences.update(mismatches(view.BaseVoltage, objects[level.values["VoltageLevel.BaseVoltage"]], "BaseVoltage/"))
    cgmes_terminals = referencing(objects, "Terminal.ConnectivityNode", view.mRID)
    connectors = [
        objects[t.values["Terminal.ConductingEquipment"]] for t in cgmes_terminals
        if {"BusbarSection", "Junction"} & objects[t.values["Terminal.ConductingEquipment"]].classes
    ]
    if view.Connector is None or not connectors:
        if (view.Connector is None) != (not connectors):
            differences["Connector"] = (view.Connector, connectors)
    else:
        (connector,) = connectors
        differences.update(mismatches(view.Connector, connector, "Connector/"))
    exported_limits = {}
    for t in cgmes_terminals:
        for limit_set in referencing(objects, "OperationalLimitSet.Terminal", t.mrid):
            for limit in referencing(objects, "OperationalLimit.OperationalLimitSet", limit_set.mrid):
                if "VoltageLimit" in limit.classes:
                    kind = objects[limit.values["OperationalLimit.OperationalLimitType"]].values["OperationalLimitType.direction"]
                    exported_limits[kind] = limit
    view_limits = {limit.direction: limit for limit in view.VoltageLimits}
    if set(view_limits) != set(exported_limits):
        differences["VoltageLimits"] = (sorted(view_limits), sorted(exported_limits))
    for direction in set(view_limits) & set(exported_limits):
        differences.update(mismatches(view_limits[direction], exported_limits[direction], f"{direction}VoltageLimit/"))
    return differences


def compare_transformer(transformer: TransformerTwoWinding, objects: dict[str, CgmesObject]) -> dict[str, tuple]:
    """Compare a transformer's views (power transformer, ends, ratio tap changer, tap changer control) with the exported objects; the ends are matched by end number.

    Args:
        transformer: The transformer.

        objects: The exported objects by mRID.

    Returns:
        dict[str, tuple]: The differences, see `mismatches`, prefixed with "End<n>/", "End<n>/TapChanger/" and "End<n>/TapChangerControl/".
    """
    view = transformer.cim
    assert view.mRID in objects, f"{view.name}: mRID {view.mRID} not exported"
    differences = mismatches(view, objects[view.mRID], "")
    exported_ends = {int(e.values["TransformerEnd.endNumber"]): e for e in referencing(objects, "PowerTransformerEnd.PowerTransformer", view.mRID)}
    for end in view.PowerTransformerEnd:
        prefix = f"End{end.endNumber}/"
        exported = exported_ends[end.endNumber]
        differences.update(mismatches(end, exported, prefix))
        changers = referencing(objects, "RatioTapChanger.TransformerEnd", exported.mrid)
        if end.RatioTapChanger is None or not changers:
            if (end.RatioTapChanger is None) != (not changers):
                differences[f"{prefix}TapChanger"] = (end.RatioTapChanger, changers)
            continue
        (changer,) = changers
        differences.update(mismatches(end.RatioTapChanger, changer, f"{prefix}TapChanger/"))
        control = objects.get(changer.values.get("TapChanger.TapChangerControl"))
        view_control = end.RatioTapChanger.TapChangerControl
        if view_control is None or control is None:
            if (view_control is None) != (control is None):
                differences[f"{prefix}TapChangerControl"] = (view_control, control)
        else:
            differences.update(mismatches(view_control, control, f"{prefix}TapChangerControl/"))
    return differences


@pytest.fixture
def network(activate_39_bus_new_england_test_project, pf_app: PFApp) -> tuple[dict, dict]:
    """The 39-bus terminals and transformers, varied to cover the cases of the mapping. Types that are changed are made private first.

    Returns:
        tuple[dict, dict]: The terminals and the transformers (wrappers by name).
    """
    tr = {t.loc_name: TransformerTwoWinding(t) for t in pf_app.GetCalcRelevantObjects("*.ElmTr2")}
    t = tr["Trf 02 - 30"].make_type_private()                   # parallel transformers with magnetising data
    tr["Trf 02 - 30"].ntnum = 2
    t.pfe, t.curmg = 120.0, 0.4
    t = tr["Trf 06 - 31"].make_type_private()                   # wide tap range, impedance with resistance
    t.ntpmn, t.ntpmx, t.nntap0, t.dutap = -8, 8, 0, 1.25
    t.r1pu, t.x1pu = 0.003, 0.15
    tr["Trf 06 - 31"].nntap = 2
    t = tr["Trf 10 - 32"].make_type_private()                   # Dyn5, tap changer on the LV side
    t.tr2cn_h, t.tr2cn_l, t.nt2ag, t.tap_side = "D", "YN", 5, 1
    tr["Trf 10 - 32"].nntap = -1
    tr["Trf 11 - 12"].ntrcn = 1                                 # automatic tap control of the HV voltage
    tr["Trf 11 - 12"].t2ldc = 0
    tr["Trf 11 - 12"].usetp, tr["Trf 11 - 12"].usp_low, tr["Trf 11 - 12"].usp_up = 1.02, 1.0, 1.04
    tr["Trf 13 - 12"].outserv = 1
    tr["Trf 19 - 20"].ntrcn = 1                                 # continuous control of the LV voltage
    tr["Trf 19 - 20"].t2ldc = 1
    tr["Trf 19 - 20"].i_cont = 1
    tr["Trf 22 - 35"].make_type_private().itapch = 0            # no tap changer
    tr["Trf 25 - 37"].make_type_private().dutap = 0.0           # tap positions without voltage step: still a tap changer
    t = tr["Trf 29 - 38"].make_type_private()                   # voltage step without tap positions
    t.ntpmn = t.ntpmx = t.nntap0 = 0
    tr["Trf 29 - 38"].nntap = 0
    terms = {t.loc_name: Terminal(t) for t in pf_app.GetCalcRelevantObjects("*.ElmTerm")}
    terms["Bus 01"].iUsage = 1                                  # junction
    terms["Bus 02"].iUsage = 2                                  # internal node
    terms["Bus 03"].vmin = 0.95                                 # low voltage limit
    terms["Bus 04"].vmax = 0.0                                  # no high voltage limit
    return terms, tr


def test_terminal_and_transformer_views_match_export(network, pf_app: PFApp, tmp_path):
    """Every attribute of every terminal's and transformer's views equals PowerFactory's exported value."""
    terms, transformers = network
    objects = export(pf_app, tmp_path)
    assert compare_all(terms, objects, compare_terminal) == {}
    assert compare_all(transformers, objects, compare_transformer) == {}


def test_terminal_and_transformer_setters_match_export(network, pf_app: PFApp, tmp_path):
    """Values set through the terminal and transformer views are exported as set, and all views still match the export afterwards."""
    terms, transformers = network
    hv, lv = transformers["Trf 06 - 31"].cim.PowerTransformerEnd
    hv.ratedS = 900.0
    lv.ratedU = 17.0
    hv.r = 2.0
    hv.x = 40.0
    hv.g = 1e-6
    hv.b = -3e-5
    changer = hv.RatioTapChanger
    changer.step = 3
    changer.highStep = 10
    changer.stepVoltageIncrement = 1.5
    control = transformers["Trf 11 - 12"].cim.PowerTransformerEnd[1].RatioTapChanger.TapChangerControl
    control.targetValue = 350.0
    control.targetDeadband = 7.0
    node = terms["Bus 03"].cim
    high, low = node.VoltageLimits
    high.value = 360.0
    low.normalValue = 330.0
    objects = export(pf_app, tmp_path)
    ends = {int(e.values["TransformerEnd.endNumber"]): e.values for e in referencing(objects, "PowerTransformerEnd.PowerTransformer", hv._obj.cimRdfId[0].lstrip("_"))}
    for attribute, value in (("ratedS", 900.0), ("r", 2.0), ("x", 40.0), ("g", 1e-6), ("b", -3e-5)):
        assert float(ends[1][f"PowerTransformerEnd.{attribute}"]) == pytest.approx(value, rel=1e-5), attribute
    assert float(ends[2]["PowerTransformerEnd.ratedU"]) == pytest.approx(17.0, rel=1e-5)
    assert compare_all(terms, objects, compare_terminal) == {}
    assert compare_all(transformers, objects, compare_transformer) == {}
    assert (changer.step, changer.highStep, changer.stepVoltageIncrement) == (3, 10, pytest.approx(1.5, rel=1e-5))
    assert (control.targetValue, control.targetDeadband) == (pytest.approx(350.0, rel=1e-5), pytest.approx(7.0, rel=1e-5))
    assert (high.value, low.value) == (pytest.approx(360.0, rel=1e-5), pytest.approx(330.0, rel=1e-5))


if __name__ == "__main__":
    pytest.main([__file__])
