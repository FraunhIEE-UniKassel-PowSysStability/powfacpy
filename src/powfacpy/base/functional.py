"""Functional interface.

powfacpy is mainly object oriented and builds upon base classes like 'Folder' or 'ActiveProject'.
This is a collection of helper functions (utils) to be used as an alternative and that can be more performant (for example, only PF objects are accepted and not their path string). 
"""

from __future__ import annotations

from typing import Callable, Iterable, Literal

from powfacpy.exceptions import PFDuplicateNameError

ObjectKey = Literal["loc_name", "full_name"]


def set_attr_of_obj(obj, attributes: dict[str, object]) -> None:
    """Set attributes of object.

    The difference to set_attr of 'PFFolder' class is that
    this method only accepts PF objects (and not path strings)
    and is slightly more performant.
    """
    for attr, value in attributes.items():
        obj.SetAttribute(attr, value)


def set_attr_of_objects(objects: Iterable, attributes: dict[str, object]) -> None:
    """Set attributes of multiple objects."""
    for obj in objects:
        set_attr_of_obj(obj, attributes)


def set_attr_of_child(parent, child: str, attributes: dict[str, object]):
    """Set attributes of a child object in parent.
    Just syntactic sugar.
    """
    child = parent.GetContents(child)[0]
    for attr, value in attributes.items():
        child.SetAttribute(attr, value)


def objects_by_name(objects: Iterable, key: ObjectKey | Callable[[object], str] = "loc_name") -> dict:
    """The objects in a dict, by name.

    Used by the `as_dict` argument of `get_obj` and `get_calc_relevant_obj`, and works with any iterable of PowerFactory objects (e.g. the result of `GetContents` or `GetCalcRelevantObjects`).

    Example:

        machines = objects_by_name(app.GetCalcRelevantObjects("*.ElmSym"))
        machines["G 01"].pgini

    Args:
        objects: The PowerFactory objects.

        key: What to use as the key: "loc_name" (the name), "full_name" (the full path with the class, `GetFullName()`, unique within the database), or a function of the object. Defaults to "loc_name".

    Raises:
        PFDuplicateNameError: If two objects have the same key. Names are only unique among the objects of one folder and class, so e.g. two grids may each have a "Load 1"; a silently dropped object would go unnoticed.

    Returns:
        dict: The objects by key, in the order of `objects`.
    """
    if key == "loc_name":
        get_key, key_description = (lambda obj: obj.loc_name), "name"
    elif key == "full_name":
        get_key, key_description = (lambda obj: obj.GetFullName()), "full name"
    elif callable(key):
        get_key, key_description = key, "key"
    else:
        raise ValueError(f'key must be "loc_name", "full_name" or a function, not {key!r}.')
    by_key: dict = {}
    duplicates: dict[str, list] = {}
    for obj in objects:
        name = get_key(obj)
        if name in by_key:
            duplicates.setdefault(name, [by_key[name]]).append(obj)
        else:
            by_key[name] = obj
    if duplicates:
        raise PFDuplicateNameError(duplicates, key_description)
    return by_key
