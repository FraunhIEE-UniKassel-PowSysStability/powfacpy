"""Path resolution of `DigsilentLibrary` on a fake library (no PowerFactory needed).

Names in the global library may contain ``"/"`` (the folder ``Steam/Gas/Diesel
Power Plants``, templates like ``WECC SVSMO1 100/-100/20/-140Mvar 50Hz``), so
``"/"`` cannot simply be split on.
"""

import sys

import pytest

sys.path.insert(0, r".\src")

from powfacpy.applications.digsilent_library import DigsilentLibrary
from powfacpy.exceptions import PFInterfaceError

pytestmark = pytest.mark.unit


class _Obj:
    def __init__(self, loc_name, cls, parent=None):
        self.loc_name, self._cls, self._parent, self._children = (
            loc_name,
            cls,
            parent,
            [],
        )
        if parent is not None:
            parent._children.append(self)

    def GetContents(self, *args):
        return list(self._children)

    def GetClassName(self):
        return self._cls

    def GetFullName(self):
        own = f"{self.loc_name}.{self._cls}"
        return own if self._parent is None else f"{self._parent.GetFullName()}\\{own}"


class _Library(DigsilentLibrary):
    """`DigsilentLibrary` on a fake root, without a PowerFactory application."""

    def __init__(self, root, translations):
        self._root = root
        self.__dict__["folder_name_translations"] = translations

    @property
    def root(self):
        return self._root


@pytest.fixture
def library():
    root = _Obj("Lib", "IntLibrary")
    templates = _Obj("Templ", "IntFolder", root)
    plants = _Obj("TemplPp", "IntFolder", templates)
    _Obj("General Power Plant Unit", "IntTemplate", plants)
    facts = _Obj("TemplFacts", "IntFolder", templates)
    _Obj("WECC SVSMO1 100/-100/20/-140Mvar 50Hz", "IntTemplate", facts)
    gfc = _Obj("TemplGfc", "IntFolder", templates)
    _Obj("WECC REGFM_A1 Droop Inverter - Storage", "IntTemplate", gfc)
    # a name that is also the start of a longer one
    _Obj("Steam", "IntFolder", templates)
    return _Library(
        root,
        {
            "Templ": "Templates",
            "TemplPp": "Steam/Gas/Diesel Power Plants",
            "TemplFacts": "FACTS",
            "TemplGfc": "Grid-forming Converters",
        },
    )


def test_folder_name_with_slashes(library):
    template = library.get_template(
        r"Templates\Steam/Gas/Diesel Power Plants\General Power Plant Unit"
    )
    assert template.loc_name == "General Power Plant Unit"
    assert (
        library.gui_path(template)
        == r"Templates\Steam/Gas/Diesel Power Plants\General Power Plant Unit"
    )


def test_template_name_with_slashes(library):
    path = r"Templates\FACTS\WECC SVSMO1 100/-100/20/-140Mvar 50Hz"
    assert (
        library.get_template(path).loc_name == "WECC SVSMO1 100/-100/20/-140Mvar 50Hz"
    )


def test_slash_still_separates(library):
    assert (
        library.get_folder("Templates/Grid-forming Converters").loc_name == "TemplGfc"
    )
    assert (
        library.get_template(
            "Templates/Grid-forming Converters/WECC REGFM_A1 Droop Inverter - Storage"
        ).loc_name
        == "WECC REGFM_A1 Droop Inverter - Storage"
    )
    # mixed, and the slashed folder name followed by "/"
    assert (
        library.get_template(
            "Templates/Steam/Gas/Diesel Power Plants/General Power Plant Unit"
        ).loc_name
        == "General Power Plant Unit"
    )
    assert library.get_object("/Templates//FACTS/") == library.get_folder(
        r"Templates\FACTS"
    )


def test_missing_names(library):
    assert (
        library.get_object(
            r"Templates\Steam/Gas\General Power Plant Unit", error_if_non_existent=False
        )
        is None
    )
    with pytest.raises(PFInterfaceError, match="'Gas' not found"):
        library.get_object(r"Templates\Steam/Gas")
