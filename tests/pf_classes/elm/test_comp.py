"""Tests for `CompositeModel.get_free_slots_accepting` and `fill_free_slot`
with a stand-in composite model (no PowerFactory needed)."""

import sys

import pytest

sys.path.insert(0, r".\src")

from powfacpy.exceptions import PFInterfaceError
from powfacpy.pf_classes.elm.comp import CompositeModel

pytestmark = pytest.mark.unit


class _Element:
    """A network element with a name and a class."""

    def __init__(self, name, cls):
        """An element ``name`` of class ``cls``."""
        self.loc_name, self.cls = name, cls


class _Frame:
    """Stands in for an ``ElmComp``: each slot accepts elements of one class,
    and `SlotUpdate` empties the slots whose element it does not accept, as
    PowerFactory does."""

    loc_name = "frame"

    def __init__(self, classes, pelm):
        """Slots accepting ``classes``, filled with ``pelm``."""
        self.classes, self.pelm, self.updates = classes, list(pelm), 0

    def SlotUpdate(self):
        """Empty the slots whose filter rejects their element."""
        self.updates += 1
        self.pelm = [e if e is None or e.cls == c else None for e, c in zip(self.pelm, self.classes)]


CONTROLLER = _Element("Plant Controller", "ElmComp")
GENERATOR = _Element("Generator", "ElmGenstat")


def test_the_one_accepting_slot_is_filled():
    frame = _Frame(["ElmGenstat", "ElmDsl", "ElmComp"], [GENERATOR, None, None])
    assert CompositeModel(frame).get_free_slots_accepting(CONTROLLER) == [2]
    assert frame.pelm == [GENERATOR, None, None]  # trying leaves the slots as they were
    assert CompositeModel(frame).fill_free_slot(CONTROLLER)
    assert frame.pelm == [GENERATOR, None, CONTROLLER]


def test_occupied_slots_are_not_tried():
    frame = _Frame(["ElmComp", "ElmComp"], [_Element("other", "ElmComp"), None])
    assert CompositeModel(frame).get_free_slots_accepting(CONTROLLER) == [1]


def test_no_accepting_slot_leaves_the_slots_unchanged():
    frame = _Frame(["ElmGenstat", "ElmDsl"], [GENERATOR, None])
    assert not CompositeModel(frame).fill_free_slot(CONTROLLER)
    assert frame.pelm == [GENERATOR, None]


def test_two_accepting_slots_are_ambiguous():
    frame = _Frame(["ElmComp", "ElmDsl", "ElmComp"], [None, None, None])
    with pytest.raises(PFInterfaceError, match=r"2 free slots"):
        CompositeModel(frame).fill_free_slot(CONTROLLER)
    assert frame.pelm == [None, None, None]


if __name__ == "__main__":
    pytest.main([__file__])
