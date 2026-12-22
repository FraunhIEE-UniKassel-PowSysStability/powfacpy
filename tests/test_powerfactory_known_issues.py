"""Pin the PowerFactory behaviour documented in docs/docs/powerfactory_known_issues.qmd.

Each test asserts that a documented issue still exists. When one fails after a PowerFactory update, the behaviour has changed: update the page and check whether powfacpy's workaround is still needed.
"""

import pytest

from powfacpy.pf_classes.protocols import PFApp

TRANSFORMER = "Trf 06 - 31"
TYPE_IMPEDANCE = ("uktr", "pcutr", "r1pu", "x1pu")


@pytest.fixture
def private_transformer_type(pf_app: PFApp, activate_39_bus_new_england_test_project):
    """A private copy of the type of a 39-bus transformer, assigned to it (deleted afterwards, the original type restored)."""
    transformer = next(t for t in pf_app.GetCalcRelevantObjects("*.ElmTr2") if t.loc_name == TRANSFORMER)
    original = transformer.typ_id
    copy = original.GetParent().AddCopy(original, "known issues probe")
    transformer.typ_id = copy
    yield copy
    transformer.typ_id = original
    copy.Delete()


@pytest.fixture
def machine(pf_app: PFApp, activate_39_bus_new_england_test_project):
    """A synchronous machine of the 39-bus project with its local controller and category restored afterwards."""
    sym = next(s for s in pf_app.GetCalcRelevantObjects("*.ElmSym") if s.loc_name == "G 10")
    av_mode, category = sym.av_mode, sym.aCategory
    yield sym
    sym.av_mode, sym.aCategory = av_mode, category


def test_typtr2_short_circuit_voltage_write_is_ignored(private_transformer_type):
    """Writing the short-circuit voltage `uktr` of a `TypTr2` changes nothing: PowerFactory derives it from `x1pu` / `r1pu`."""
    before = {name: private_transformer_type.GetAttribute(name) for name in TYPE_IMPEDANCE}
    private_transformer_type.uktr = before["uktr"] + 3.0
    assert {name: private_transformer_type.GetAttribute(name) for name in TYPE_IMPEDANCE} == before


def test_typtr2_copper_loss_write_corrupts_the_impedance(private_transformer_type):
    """Writing the copper losses `pcutr` of a `TypTr2`, even its current value, wipes the stored impedance (`x1pu` becomes 0)."""
    assert private_transformer_type.x1pu > 0
    private_transformer_type.pcutr = private_transformer_type.pcutr
    assert private_transformer_type.x1pu == 0 and private_transformer_type.uktr == 0


def test_typtr2_vector_group_is_read_only(private_transformer_type):
    """The vector group `vecgrp` of a `TypTr2` cannot be written (set `tr2cn_h`, `tr2cn_l` and `nt2ag` instead)."""
    with pytest.raises(AttributeError):
        private_transformer_type.vecgrp = "YNd5"


def test_invalid_local_controller_is_ignored(machine):
    """An unknown local controller string (`av_mode`) is ignored without an error; the old value stays."""
    before = machine.av_mode
    machine.av_mode = "Q(V)"
    assert machine.av_mode == before


def test_any_plant_category_is_accepted(machine):
    """The plant category `aCategory` accepts any string, also one that is no category."""
    machine.aCategory = "no such category"
    assert machine.aCategory == "no such category"


def test_composite_model_of_machine_is_read_only(machine):
    """`ElmSym.c_pmod` (the composite model the machine belongs to) cannot be written; assign the machine to a slot of the composite model instead."""
    with pytest.raises(AttributeError):
        machine.c_pmod = None


@pytest.fixture
def dsl_array(pf_app: PFApp, copy_control_block_testing_test_project):
    """The internal lookup array (`matrix`) of a DSL model in the control_block_testing project, its rows restored afterwards."""
    copy_control_block_testing_test_project.Activate()
    dsl = pf_app.GetCalcRelevantObjects("LinearInterpolation.ElmDsl")[0]
    rows = [list(dsl.GetAttribute(f"matrix:{row}")) for row in range(dsl.GetAttributeShape("matrix")[0])]
    yield dsl
    dsl.SetAttribute("matrix:0", rows[0])
    for row, values in enumerate(rows[1:], start=1):
        dsl.SetAttribute(f"matrix:{row}", values)


def test_dsl_array_grows_only_through_its_size_row(dsl_array):
    """Writing a row beyond the end of a DSL model's internal array raises; writing a larger size into the first row resizes the array."""
    stored_rows = dsl_array.GetAttributeShape("matrix")[0]
    with pytest.raises(AttributeError):
        dsl_array.SetAttribute(f"matrix:{stored_rows}", list(dsl_array.GetAttribute("matrix:1")))
    sizes = list(dsl_array.GetAttribute("matrix:0"))
    dsl_array.SetAttribute("matrix:0", [size + 2 for size in sizes])
    assert dsl_array.GetAttributeShape("matrix")[0] == stored_rows + 2
