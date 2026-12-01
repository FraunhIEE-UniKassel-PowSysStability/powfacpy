"""Tests for `Networks.get_template` and `Networks.insert_template`.

Needs PowerFactory 2026 or later (`IntTemplate.InsertTemplate`); uses the
component_tests project (SMIB test bench, ``Bus DUT`` at 20 kV).
"""

import sys

import pytest

sys.path.insert(0, r".\src")

from powfacpy.applications.networks import Networks
from powfacpy.exceptions import PFInterfaceError

_WIND_TURBINE = r"Templates\Wind Turbines\WECC WTG Type4B 2.0MVA 50Hz"
_POWER_PLANT = r"Templates\Steam/Gas/Diesel Power Plants\General Power Plant Unit"
_GRID_FORMING = (
    r"Templates\Grid-forming Converters\WECC REGFM_A1 Droop Inverter - Storage"
)
_PV_PLANT = r"Templates\Photovoltaic\WECC Large-scale PV Plant 110MVA 50Hz"
_BUS = r"Network Model\Network Data\Grid\Bus DUT"


@pytest.fixture
def networks(pf_app, activate_component_tests_test_project) -> Networks:
    networks = Networks(pf_app)
    if not hasattr(networks.get_template(_WIND_TURBINE), "InsertTemplate"):
        pytest.skip("IntTemplate.InsertTemplate needs PowerFactory 2026 or later")
    return networks


def _new_grid(networks: Networks, name: str):
    grid = networks.act_prj.create_in_folder(
        f"{name}.ElmNet", networks.act_prj.network_data_folder, overwrite=True
    )
    grid.Activate()
    return grid


def test_get_template_from_the_global_library(networks: Networks):
    assert networks.get_template(_POWER_PLANT).loc_name == "General Power Plant Unit"
    with pytest.raises(PFInterfaceError):
        networks.get_template(r"Templates\Wind Turbines\Does Not Exist")


@pytest.mark.parametrize(
    ("template", "unit_class"),
    [
        # open connection: the transformer's HV side (20 kV)
        (_WIND_TURBINE, "ElmGenstat"),
        # the transformer's HV side rated differently: adapted
        (_POWER_PLANT, "ElmSym"),
        # a unit at its own 230 kV terminal: coupler, adapted
        (_GRID_FORMING, "ElmGenstat"),
        # in a substation folder: InsertTemplate leaves the cubicle open,
        # the transformer's free HV side is wired to it
        (_PV_PLANT, "ElmPvsys"),
    ],
)
def test_insert_template_connects_and_adapts_the_voltage(
    networks: Networks, template, unit_class
):
    grid = _new_grid(networks, "inserted")
    bus = networks.act_prj.get_unique_obj(_BUS)
    cubicle = networks.insert_template(template, bus, grid)
    assert cubicle.cterm == bus and cubicle.obj_id is not None
    assert cubicle.obj_id.GetFullName().startswith(grid.GetFullName())
    for transformer in grid.GetContents("*.ElmTr2", 1):
        side = "utrn_h" if transformer.bushv.cterm == bus else "utrn_l"
        if bus in (transformer.bushv.cterm, transformer.buslv.cterm):
            assert transformer.typ_id.GetAttribute(side) == pytest.approx(bus.uknom)
    assert networks.app.GetFromStudyCase("ComLdf").Execute() == 0
    units = grid.GetContents(f"*.{unit_class}", 1)
    assert units and all(unit.IsEnergized() == 1 for unit in units)
    grid.Deactivate()
    grid.Delete()


def test_insert_template_leaves_a_transformer_without_type(networks: Networks):
    # DIgSILENT's BESS VSM FNN template leaves its park transformer's type to the user
    grid = _new_grid(networks, "inserted")
    bus = networks.act_prj.get_unique_obj(_BUS)
    cubicle = networks.insert_template(r"Templates\Storage Systems\DIgSILENT BESS VSM FNN", bus, grid)
    assert cubicle.cterm == bus and cubicle.obj_id is not None
    (park,) = grid.GetContents("Transformer BESS Park.ElmTr2", 1)
    assert park.typ_id is None
    grid.Deactivate()
    grid.Delete()


if __name__ == "__main__":
    pytest.main([__file__])
