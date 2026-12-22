"""A minimal reader of CGMES RDF/XML files, e.g. to compare the CIM views with PowerFactory's own CGMES export.

All profiles are merged by mRID: each object collects its classes and its property values from every file. Values are strings, as in the files. Identifiers (rdf:ID / rdf:about / references) are normalised without "#" and the leading "_", enumeration literals to their name ("...#SynchronousMachineKind.generator" -> "generator").
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field

RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"


@dataclass
class CgmesObject:
    """A CIM object of a CGMES export, merged over all profiles.

    Attributes:
        mrid: The object's mRID (normalised, see the module docstring).

        classes: The CIM classes the object appears as (e.g. {"SynchronousMachine"}).

        values: Property values by qualified name, e.g. "RotatingMachine.ratedS" -> "900"; references and enumeration literals normalised.
    """

    mrid: str
    classes: set[str] = field(default_factory=set)
    values: dict[str, str] = field(default_factory=dict)  # "RotatingMachine.ratedS" -> "900"


def _local(tag: str) -> str:
    """The local name of an XML tag, without its namespace ("{http://iec.ch/TC57/CIM100#}SynchronousMachine" -> "SynchronousMachine")."""
    return tag.rsplit("}", 1)[-1]


def _identifier(value: str) -> str:
    """An rdf:ID / rdf:about value without "#" and the leading "_"."""
    return value.rsplit("#", 1)[-1].lstrip("_")


def _resource(value: str) -> str:
    """A reference ("#_uuid") becomes the uuid, an enumeration literal ("http://...#Kind.literal") the literal."""
    if value.startswith("#"):
        return _identifier(value)
    name = value.rsplit("#", 1)[-1]
    return name.rsplit(".", 1)[-1]


def _roots(path: str) -> list[ET.Element]:
    """The XML roots of a file: one for an .xml file, one per .xml file in a .zip file."""
    if not path.lower().endswith(".zip"):
        return [ET.parse(path).getroot()]
    with zipfile.ZipFile(path) as archive:
        return [ET.fromstring(archive.read(name)) for name in sorted(archive.namelist()) if name.lower().endswith(".xml")]


def read_cgmes(paths: list[str]) -> dict[str, CgmesObject]:
    """Read CGMES files (one per profile) into objects by mRID.

    Example:

        objects = read_cgmes_folder("output/cgmes")
        objects[machine.mRID].values["RotatingMachine.ratedS"]  # e.g. "900"

    Args:
        paths: The files: .xml files, or .zip files whose .xml files are read.

    Returns:
        dict[str, CgmesObject]: The objects by mRID, merged over all files.
    """
    objects: dict[str, CgmesObject] = {}
    for root in (root for path in paths for root in _roots(str(path))):
        for element in root:
            identifier = element.get(f"{RDF}ID") or element.get(f"{RDF}about")
            if identifier is None or _local(element.tag) == "FullModel":
                continue
            obj = objects.setdefault(_identifier(identifier), CgmesObject(_identifier(identifier)))
            obj.classes.add(_local(element.tag))
            for prop in element:
                resource = prop.get(f"{RDF}resource")
                value = _resource(resource) if resource is not None else (prop.text or "").strip()
                obj.values[_local(prop.tag)] = value
    return objects


def read_cgmes_folder(folder: str) -> dict[str, CgmesObject]:
    """Read all .xml and .zip files of a folder (a CGMES export, unzipped or not), see `read_cgmes`.

    Args:
        folder: The folder.

    Returns:
        dict[str, CgmesObject]: The objects by mRID, merged over all files.
    """
    names = sorted(f for f in os.listdir(folder) if f.lower().endswith((".xml", ".zip")))
    return read_cgmes([os.path.join(folder, f) for f in names])


def referencing(objects: dict[str, CgmesObject], prop: str, mrid: str) -> list[CgmesObject]:
    """The objects that reference an object through a property.

    Args:
        objects: The objects by mRID.

        prop: The qualified name of the reference property, e.g. "SynchronousMachineDynamics.SynchronousMachine".

        mrid: The referenced object's mRID.

    Returns:
        list[CgmesObject]: The referencing objects.
    """
    return [o for o in objects.values() if o.values.get(prop) == mrid]
