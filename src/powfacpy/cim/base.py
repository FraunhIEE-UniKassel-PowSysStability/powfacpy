"""Machinery of the CIM views: the `CimAttribute` descriptor and the `CimView` base class.

A CIM view presents a powfacpy wrapper (e.g. `SynchronousMachine`) as an object of an IEC CIM / CGMES 3.0 class. Its attributes have CIM names, CGMES units (kV, MW, Mvar, MVA, ohm, s) and CGMES semantics, including the load sign convention for power flows. They are computed from (and written to) the PowerFactory object the wrapper holds, so a view stores no data of its own.

The view classes mirror the CIM class hierarchy and each attribute is declared on the class that declares it in CIM, so its qualified name (`CimAttribute.qualified_name`, e.g. "RotatingMachine.ratedS") is the one used in CGMES files.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Callable, Iterable, Iterator, Literal

from powfacpy.exceptions import PFSharedTypeError

if TYPE_CHECKING:
    import pandas as pd

#: CGMES 3.0 profiles that carry attribute values of the views.
Profile = Literal["EQ", "SSH", "SV", "TP", "DY", "SC"]


class CimAttribute(property):
    """A CIM attribute of a CIM view: a property with CIM metadata.

    Use the `cim_attribute` decorator to define one. Like a property, it can get a setter (`@ratedS.setter`); without one the attribute is read-only.

    Attributes:
        profile: The CGMES profile the attribute is exchanged in ("EQ", "SSH", "DY", ...).

        unit: The CGMES unit of the value ("MW", "kV", ...); None for unitless values (enumerations, flags, ratios, identifiers).

        source: The PowerFactory attributes the value is computed from, e.g. "-pgini * ngnum", for documentation.

        name: The CIM attribute name (set when the owning class is created).

        cim_class: The CIM class that declares the attribute (set when the owning class is created).

        declared_by: The declaring CIM class, if not the view class the attribute is defined in nor one it inherits the attribute from: for an attribute of a general CIM class that only some views provide (e.g. `Equipment.aggregate`, given only for transformers).
    """

    def __init__(
        self,
        fget: Callable | None = None,
        fset: Callable | None = None,
        fdel: Callable | None = None,
        doc: str | None = None,
        *,
        profile: Profile,
        unit: str | None = None,
        source: str | None = None,
        declared_by: str | None = None,
    ) -> None:
        """Create the attribute; `fget`, `fset`, `fdel` and `doc` as for `property`, the keyword arguments as described in the class docstring."""
        super().__init__(fget, fset, fdel, doc)
        # Python < 3.12 gives a property subclass with a class docstring that class docstring instead of the getter's
        self.__doc__ = doc if doc is not None else getattr(fget, "__doc__", None)
        self.profile = profile
        self.unit = unit
        self.source = source
        self.declared_by = declared_by
        self.name: str | None = None
        self.cim_class: str | None = None

    def __set_name__(self, owner: type, name: str) -> None:
        """Record the attribute name and the CIM class that declares it when the owning view class is created.

        An attribute redefined in a subclass (e.g. computed differently for a PowerFactory object) is still declared by the CIM class that declares it first, so it keeps that class. `declared_by` takes precedence over both.

        Args:
            owner: The view class the attribute is defined in.

            name: The attribute name in that class.
        """
        self.name = name
        if self.declared_by is not None:
            self.cim_class = self.declared_by
            return
        for base in owner.__mro__[1:]:
            inherited = vars(base).get(name)
            if isinstance(inherited, CimAttribute):
                self.cim_class = inherited.cim_class
                return
        self.cim_class = owner.__name__

    def _copy(self, fget: Callable | None, fset: Callable | None, fdel: Callable | None) -> CimAttribute:
        """A copy with other accessor functions and the same metadata (used by `getter`, `setter`, `deleter`)."""
        new = type(self)(
            fget,
            fset,
            fdel,
            self.__doc__,
            profile=self.profile,
            unit=self.unit,
            source=self.source,
            declared_by=self.declared_by,
        )
        new.name, new.cim_class = self.name, self.cim_class
        return new

    def getter(self, fget: Callable) -> CimAttribute:
        """Decorator: the attribute with another getter, keeping the metadata."""
        return self._copy(fget, self.fset, self.fdel)

    def setter(self, fset: Callable) -> CimAttribute:
        """Decorator: the attribute with a setter (making it writable), keeping the metadata."""
        return self._copy(self.fget, fset, self.fdel)

    def deleter(self, fdel: Callable) -> CimAttribute:
        """Decorator: the attribute with a deleter, keeping the metadata."""
        return self._copy(self.fget, self.fset, fdel)

    def __set__(self, instance: Any, value: Any) -> None:
        """Set the value; an error for a shared type is raised again with a message in terms of this attribute (see `_shared_type_error`)."""
        try:
            super().__set__(instance, value)
        except PFSharedTypeError as error:
            if getattr(error, "from_view", False):
                raise
            raise self._shared_type_error(error) from None

    def _shared_type_error(self, error: PFSharedTypeError) -> PFSharedTypeError:
        """The error `error` of the wrapper, with a message that names this attribute and the two ways to set it: for this element only (after `make_type_private`), or for all elements of the type (through the type attribute in `source`)."""
        element, element_type = error.element, error.element_type
        type_attribute = re.search(r"typ_id\.(\w+)", self.source or "")
        if type_attribute:
            change_all = f"set the type attribute directly: `typ_id.{type_attribute.group(1)}` of the element (`{self.name}` = {self.source})"
        else:
            change_all = "set the attribute of the type (`typ_id`) directly"
        message = (
            f"Setting `{self.name}` would change the type '{element_type.loc_name}' of '{element.loc_name}', which {len(error.others)} other element(s) use as well ({error.other_names}). "
            f"To change only '{element.loc_name}', first give it its own copy of the type with `make_type_private()` of its wrapper. "
            f"To change all of them, {change_all}."
        )
        view_error = PFSharedTypeError(element, element_type, error.others, message)
        view_error.from_view = True
        return view_error

    @property
    def qualified_name(self) -> str:
        """The name used in CGMES files: "<declaring CIM class>.<attribute>", e.g. "RotatingMachine.ratedS"."""
        return f"{self.cim_class}.{self.name}"

    @property
    def writable(self) -> bool:
        """Whether the attribute has a setter."""
        return self.fset is not None

    def __repr__(self) -> str:
        """E.g. "<CimAttribute RotatingMachine.ratedS [MVA] (EQ)>"."""
        unit = f" [{self.unit}]" if self.unit else ""
        return f"<CimAttribute {self.qualified_name}{unit} ({self.profile})>"


def cim_attribute(
    profile: Profile, unit: str | None = None, *, source: str | None = None, declared_by: str | None = None
) -> Callable[[Callable], CimAttribute]:
    """Decorator that turns a getter into a `CimAttribute` (like `property`, with CIM metadata).

    Example:

        @cim_attribute("EQ", "MVA", source="typ_id.sgn * ngnum")
        def ratedS(self) -> float:
            "Rated apparent power."
            return ...

    Args:
        profile: The CGMES profile of the attribute.

        unit: The CGMES unit of the value; None for unitless values.

        source: The PowerFactory attributes the value is computed from, for documentation.

        declared_by: The declaring CIM class, if it is neither the view class nor one the attribute is inherited from (see `CimAttribute`).

    Returns:
        Callable[[Callable], CimAttribute]: The decorator.
    """

    def decorate(fget: Callable) -> CimAttribute:
        """Wrap the getter `fget` in a `CimAttribute` with the given metadata."""
        return CimAttribute(fget, profile=profile, unit=unit, source=source, declared_by=declared_by)

    return decorate


class CimView:
    """Base class of the CIM views.

    A view holds a powfacpy wrapper (`_wrapper`) and reads and writes the PowerFactory object behind it (`_obj`). Get one from a wrapper's `cim` property, e.g. `SynchronousMachine(elm_sym).cim`.
    """

    __slots__ = ("_wrapper",)

    def __init__(self, wrapper: Any) -> None:
        """Create the view of a powfacpy wrapper (e.g. `powfacpy.pf_classes.elm.sym.SynchronousMachine`)."""
        self._wrapper = wrapper

    @property
    def _obj(self) -> Any:
        """The wrapped PowerFactory object."""
        return self._wrapper._obj

    @property
    def cim_class(self) -> str:
        """The CIM class the object is exported as. The view's class name by default; views whose CIM class depends on the object's data (e.g. the kind of generating unit) override it."""
        return type(self).__name__

    @classmethod
    def cim_attributes(cls, profile: Profile | None = None) -> dict[str, CimAttribute]:
        """The CIM attributes of the view class.

        Args:
            profile: Only the attributes of this CGMES profile. Defaults to all.

        Returns:
            dict[str, CimAttribute]: The attributes by name, inherited ones first (in CIM class order).
        """
        attributes: dict[str, CimAttribute] = {}
        for klass in reversed(cls.__mro__):
            for name, value in vars(klass).items():
                if isinstance(value, CimAttribute):
                    attributes[name] = value
        if profile is not None:
            attributes = {n: a for n, a in attributes.items() if a.profile == profile}
        return attributes

    def iter_values(self, profile: Profile | None = None) -> Iterator[tuple[CimAttribute, Any]]:
        """Iterate over the view's CIM attributes with their values.

        Args:
            profile: Only the attributes of this CGMES profile. Defaults to all.

        Yields:
            tuple[CimAttribute, Any]: An attribute and its value.
        """
        for attribute in self.cim_attributes(profile).values():
            yield attribute, attribute.__get__(self, type(self))

    def to_dict(self, profile: Profile | None = None, *, qualified: bool = False) -> dict[str, Any]:
        """The values of the view's CIM attributes.

        Args:
            profile: Only the attributes of this CGMES profile ("EQ", "SSH", "DY", ...). Defaults to all.

            qualified: Key by the qualified name used in CGMES files ("RotatingMachine.ratedS") instead of the attribute name ("ratedS").

        Returns:
            dict[str, Any]: The values by attribute name.
        """
        return {
            (attribute.qualified_name if qualified else attribute.name): value
            for attribute, value in self.iter_values(profile)
        }

    def __repr__(self) -> str:
        """E.g. "<cim.SynchronousMachine of 'G 01'>"."""
        try:
            name = self._obj.loc_name
        except AttributeError:
            name = "?"
        return f"<cim.{self.cim_class} of '{name}'>"


def table(
    views: Iterable[Any],
    profile: Profile | None = None,
    *,
    qualified: bool = False,
    columns: dict[str, Callable[[Any], Any]] | None = None,
    index: str | None = "name",
) -> "pd.DataFrame":
    """The values of several views as a table: one row per view, one column per CIM attribute (`to_dict`).

    Example:

        machines = act_prj.get_calc_relevant_obj("*.ElmSym", as_dict=True)
        cim.table(
            (SynchronousMachine(m).cim for m in machines.values()),
            profile="EQ",
            columns={"unit class": lambda view: view.GeneratingUnit.cim_class},
        )

    Args:
        views: The CIM views; a powfacpy wrapper (with a `cim` property) stands for its view. Views of different classes give the union of their attributes as columns, with missing values where a view has no such attribute.

        profile: Only the attributes of this CGMES profile ("EQ", "SSH", "DY", ...). Defaults to all.

        qualified: Name the columns by the qualified names used in CGMES files ("RotatingMachine.ratedS").

        columns: Further columns, by name: functions of the view, e.g. of its further views (`GeneratingUnit`, `RegulatingControl`, ...).

        index: The CIM attribute to use as the index (the `name` by default, or e.g. "mRID"), also if it is not in `profile`; None for a range index. Names need not be unique.

    Returns:
        pd.DataFrame: The table.
    """
    import pandas as pd

    rows, labels, index_name = [], [], index
    for view in views:
        if not isinstance(view, CimView):
            view = view.cim
        row = view.to_dict(profile, qualified=qualified)
        for name, value in (columns or {}).items():
            row[name] = value(view)
        rows.append(row)
        if index is not None:
            attribute = type(view).cim_attributes()[index]
            labels.append(attribute.__get__(view, type(view)))
            index_name = attribute.qualified_name if qualified else index
    frame = pd.DataFrame(rows)
    if index is None:
        return frame
    return frame.drop(columns=index_name, errors="ignore").set_axis(pd.Index(labels, name=index_name))
