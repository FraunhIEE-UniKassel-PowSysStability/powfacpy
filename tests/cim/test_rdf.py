"""Unit tests of the CGMES file reader `powfacpy.cim.rdf` (no PowerFactory): merging profiles by mRID, normalising identifiers, references and enumeration literals, and reading zipped exports."""

import zipfile

import pytest

from powfacpy.cim import read_cgmes, read_cgmes_folder, referencing

HEADER = '<?xml version="1.0" encoding="utf-8"?>\n<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:cim="http://iec.ch/TC57/CIM100#" xmlns:md="http://iec.ch/TC57/61970-552/ModelDescription/1#">'

EQ = HEADER + """
  <md:FullModel rdf:about="urn:uuid:model-eq"><md:Model.description>EQ</md:Model.description></md:FullModel>
  <cim:SynchronousMachine rdf:ID="_machine-1">
    <cim:IdentifiedObject.name>G 01</cim:IdentifiedObject.name>
    <cim:RotatingMachine.ratedS> 900 </cim:RotatingMachine.ratedS>
    <cim:SynchronousMachine.type rdf:resource="http://iec.ch/TC57/CIM100#SynchronousMachineKind.generator"/>
  </cim:SynchronousMachine>
  <cim:SynchronousMachineTimeConstantReactance rdf:ID="_dynamics-1">
    <cim:SynchronousMachineDynamics.SynchronousMachine rdf:resource="#_machine-1"/>
  </cim:SynchronousMachineTimeConstantReactance>
</rdf:RDF>
"""

SSH = HEADER + """
  <md:FullModel rdf:about="urn:uuid:model-ssh"/>
  <cim:SynchronousMachine rdf:about="#_machine-1">
    <cim:RotatingMachine.p>-500</cim:RotatingMachine.p>
  </cim:SynchronousMachine>
</rdf:RDF>
"""


@pytest.fixture
def export_folder(tmp_path):
    """A folder with an EQ and an SSH file."""
    (tmp_path / "grid_EQ.xml").write_text(EQ, encoding="utf-8")
    (tmp_path / "grid_SSH.xml").write_text(SSH, encoding="utf-8")
    return tmp_path


@pytest.mark.unit
def test_profiles_are_merged_by_mrid(export_folder):
    """The machine collects its values from both profiles; identifiers lose "#" and "_", references give the mRID, enumerations the literal, text is stripped; the file headers are skipped."""
    objects = read_cgmes_folder(str(export_folder))
    assert set(objects) == {"machine-1", "dynamics-1"}
    machine = objects["machine-1"]
    assert machine.classes == {"SynchronousMachine"}
    assert machine.values == {
        "IdentifiedObject.name": "G 01",
        "RotatingMachine.ratedS": "900",
        "SynchronousMachine.type": "generator",
        "RotatingMachine.p": "-500",
    }
    (dynamics,) = referencing(objects, "SynchronousMachineDynamics.SynchronousMachine", "machine-1")
    assert dynamics.mrid == "dynamics-1"


@pytest.mark.unit
def test_zipped_export_reads_like_the_files(export_folder, tmp_path_factory):
    """A .zip file of the profiles (as `CGMES.cgmes_export` writes by default) gives the same objects as the .xml files."""
    zip_folder = tmp_path_factory.mktemp("zipped")
    with zipfile.ZipFile(zip_folder / "grid.zip", "w") as archive:
        archive.writestr("grid_EQ.xml", EQ)
        archive.writestr("grid_SSH.xml", SSH)
    assert read_cgmes_folder(str(zip_folder)) == read_cgmes_folder(str(export_folder))
    assert read_cgmes([zip_folder / "grid.zip"])["machine-1"].values["RotatingMachine.p"] == "-500"
