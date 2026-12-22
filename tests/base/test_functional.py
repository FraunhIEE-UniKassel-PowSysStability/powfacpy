"""Tests for powfacpy.base.functional.

Uses a minimal fake PF object (only 'SetAttribute' / 'GetContents' are needed) so
no PowerFactory connection is required.
"""

import sys

import pytest

sys.path.insert(0, r".\src")

pytestmark = pytest.mark.unit  # pure Python - runs without PowerFactory

from powfacpy.exceptions import PFDuplicateNameError
from powfacpy.base.functional import (
    objects_by_name,
    set_attr_of_obj,
    set_attr_of_objects,
    set_attr_of_child,
)


class _FakePFObject:
    def __init__(self, loc_name="fake", children=None):
        self.loc_name = loc_name
        self._children = children or {}

    def SetAttribute(self, attr, value):
        setattr(self, attr, value)

    def GetContents(self, name):
        return [self._children[name]]


def test_set_attr_of_obj():
    obj = _FakePFObject()
    set_attr_of_obj(obj, {"outserv": 1, "pgini": 42.0})
    assert obj.outserv == 1
    assert obj.pgini == 42.0


def test_set_attr_of_objects():
    obj1, obj2 = _FakePFObject("a"), _FakePFObject("b")
    set_attr_of_objects([obj1, obj2], {"outserv": 1})
    assert obj1.outserv == 1
    assert obj2.outserv == 1


def test_set_attr_of_child():
    child = _FakePFObject("child")
    parent = _FakePFObject("parent", children={"child": child})
    set_attr_of_child(parent, "child", {"pgini": 7.5})
    assert child.pgini == 7.5


if __name__ == "__main__":
    pytest.main([__file__])


class _NamedObject:
    """A fake PF object with a name and a full name."""

    def __init__(self, loc_name, folder="Grid"):
        self.loc_name = loc_name
        self._folder = folder

    def GetFullName(self):
        return f"{self._folder}\\{self.loc_name}.ElmLod"


def test_objects_by_name_keeps_the_order():
    objects = [_NamedObject("Load 2"), _NamedObject("Load 1")]
    by_name = objects_by_name(objects)
    assert list(by_name) == ["Load 2", "Load 1"]
    assert by_name["Load 1"] is objects[1]
    assert objects_by_name([]) == {}
    assert objects_by_name(iter(objects)) == by_name


def test_objects_by_name_raises_for_a_duplicate_name():
    """Two grids with a "Load 1": the dict would silently keep only one, so it raises and names both objects; full names or another key tell them apart."""
    objects = [_NamedObject("Load 1", "Grid A"), _NamedObject("Load 1", "Grid B"), _NamedObject("Load 2")]
    with pytest.raises(PFDuplicateNameError, match=r"'Load 1': Grid A\\Load 1\.ElmLod, Grid B\\Load 1\.ElmLod") as raised:
        objects_by_name(objects)
    assert raised.value.duplicates == {"Load 1": objects[:2]}
    assert isinstance(raised.value, ValueError)
    assert list(objects_by_name(objects, key="full_name")) == ["Grid A\\Load 1.ElmLod", "Grid B\\Load 1.ElmLod", "Grid\\Load 2.ElmLod"]
    assert objects_by_name(objects, key=lambda obj: (obj._folder, obj.loc_name))[("Grid B", "Load 1")] is objects[1]


def test_objects_by_name_rejects_an_unknown_key():
    with pytest.raises(ValueError, match="key must be"):
        objects_by_name([_NamedObject("Load 1")], key="name")
