import sys

import pytest

sys.path.insert(0, r".\src")
sys.path.insert(0, r".\tests")

from applications.test_topology import create_zone  # noqa: F401  (pytest fixture)
from powfacpy.pf_classes.elm.zone import Zone

from powfacpy.result_variables import ResVar

RMS_BAL = ResVar.RMS_Bal


def test_get_all_internal_elms(create_zone) -> None:
    zone, terminals = create_zone
    zone = Zone(zone)
    all_internal_elms = zone.get_all_internal_elms()
    assert set(terminals).issubset(all_internal_elms)



def test_neighbors_exclude_the_zone_itself(act_prj, create_zone) -> None:
    """`get_neighbors` returns the adjacent zones but not the zone itself, and `is_neighbor` with the zone itself raises ValueError (handles of the same object compare by full name, as `==` is unreliable)."""
    from powfacpy.applications.topology import Topology

    zone_obj, _ = create_zone
    Topology().create_zone("North", act_prj.get_calc_relevant_obj("Bus 21.ElmTerm, Bus 24.ElmTerm"))
    act_prj.execute_load_flow()
    zone = Zone(zone_obj)
    names = [grouping.loc_name for grouping in zone.get_neighbors()]
    assert "North" in names and zone_obj.loc_name not in names
    with pytest.raises(ValueError):
        zone.is_neighbor(act_prj.get_calc_relevant_obj(f"{zone_obj.loc_name}.ElmZone")[0])


def test_an_empty_zone_is_no_neighbor(act_prj, create_zone) -> None:
    """A zone without elements is no neighbor (PowerFactory reports an error for it, as for missing load flow results), so `get_neighbors` skips it."""
    zone_obj, _ = create_zone
    empty = zone_obj.GetParent().CreateObject("ElmZone", "Empty")
    try:
        act_prj.execute_load_flow()
        zone = Zone(zone_obj)
        assert zone.is_neighbor(empty) is False
        assert "Empty" not in [grouping.loc_name for grouping in zone.get_neighbors()]
    finally:
        empty.Delete()


if __name__ == "__main__":
    pytest.main([r"tests\pf_classes\elm\test_zone.py"])
