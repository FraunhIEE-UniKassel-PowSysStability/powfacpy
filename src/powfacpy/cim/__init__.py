"""CIM / CGMES 3.0 views on powfacpy wrappers.

A view presents a PowerFactory element as an object of an IEC CIM class, with CIM attribute names, CGMES units and CGMES semantics (e.g. the load sign convention for `p` and `q`). Get one from a wrapper's `cim` property:

    from powfacpy.pf_classes.elm.sym import SynchronousMachine

    machine = SynchronousMachine(elm_sym).cim
    machine.ratedS                      # MVA, all parallel machines
    machine.p                           # MW, negative when generating
    machine.GeneratingUnit.maxOperatingP
    machine.RegulatingControl.targetValue
    machine.SynchronousMachineDynamics.inertia
    machine.to_dict(profile="SSH")

    converter = StaticGenerator(elm_genstat).cim   # also PVSystem(elm_pvsys).cim
    converter.p                         # MW (ElmPvsys: converted from kW)
    converter.PowerElectronicsUnit.maxP # PhotoVoltaicUnit, PowerElectronicsWindUnit or BatteryUnit

    node = Terminal(elm_term).cim       # ConnectivityNode
    node.BaseVoltage.nominalVoltage     # kV
    hv, lv = TransformerTwoWinding(elm_tr2).cim.PowerTransformerEnd
    hv.x                                # ohm, whole transformer on end 1
    lv.RatioTapChanger.step

    load = Load(elm_lod).cim            # ConformLoad or NonConformLoad (by i_scale)
    load.p                              # MW, the actual value (scaling, zone, characteristics applied)
    load.LoadResponse.exponentModel     # voltage dependence from the load type

    cim.table(views, profile="EQ")      # several views as a pandas DataFrame

    exported = read_cgmes_folder(folder)  # a CGMES export, by mRID
    exported[machine.mRID].values["RotatingMachine.ratedS"]

The view classes mirror the CIM class hierarchy (one module per CIM package) and carry the CIM class names, so `cim.SynchronousMachine` (the view) is distinct from `powfacpy.pf_classes.elm.sym.SynchronousMachine` (the wrapper). Their mapping follows PowerFactory's own CGMES 3.0 export.
"""

from powfacpy.cim.base import CimAttribute, CimView, Profile, cim_attribute, table
from powfacpy.cim.core import (
    BaseVoltage,
    ConductingEquipment,
    ConnectivityNode,
    Connector,
    DerivedIdentity,
    Equipment,
    IdentifiedObject,
    PowerSystemResource,
)
from powfacpy.cim.dynamics import (
    DynamicsFunctionBlock,
    RotatingMachineDynamics,
    RotorKind,
    SynchronousMachineDetailed,
    SynchronousMachineDynamics,
    SynchronousMachineTimeConstantReactance,
)
from powfacpy.cim.production import (
    GENERATING_UNIT_CLASSES,
    POWER_ELECTRONICS_UNIT_CLASSES,
    BatteryStateKind,
    BatteryUnit,
    GeneratingUnit,
    PhotoVoltaicUnit,
    PowerElectronicsUnit,
    PowerElectronicsWindUnit,
)
from powfacpy.cim.load_model import (
    CONSTANT_IMPEDANCE_NAME,
    ConformLoad,
    LoadResponseCharacteristic,
    NonConformLoad,
    energy_consumer_class,
)
from powfacpy.cim.rdf import CgmesObject, read_cgmes, read_cgmes_folder, referencing
from powfacpy.cim.operational_limits import LimitDirection, OperationalLimit, VoltageLimit
from powfacpy.cim.wires import (
    CONNECTOR_CLASSES,
    BusbarSection,
    Junction,
    PowerTransformer,
    PowerTransformerEnd,
    RatioTapChanger,
    TapChanger,
    TapChangerControl,
    TransformerEnd,
    WindingConnection,
    PowerElectronicsConnection,
    EnergyConsumer,
    RegulatingCondEq,
    RegulatingControl,
    RegulatingControlModeKind,
    RotatingMachine,
    SynchronousMachine,
    SynchronousMachineKind,
    SynchronousMachineOperatingMode,
)

__all__ = [
    "CgmesObject",
    "read_cgmes",
    "read_cgmes_folder",
    "referencing",
    "CimAttribute",
    "CimView",
    "Profile",
    "cim_attribute",
    "table",
    "IdentifiedObject",
    "DerivedIdentity",
    "PowerSystemResource",
    "Equipment",
    "ConductingEquipment",
    "Connector",
    "ConnectivityNode",
    "BaseVoltage",
    "OperationalLimit",
    "VoltageLimit",
    "LimitDirection",
    "BusbarSection",
    "Junction",
    "CONNECTOR_CLASSES",
    "PowerTransformer",
    "TransformerEnd",
    "PowerTransformerEnd",
    "WindingConnection",
    "TapChanger",
    "RatioTapChanger",
    "TapChangerControl",
    "RegulatingCondEq",
    "RegulatingControl",
    "RegulatingControlModeKind",
    "RotatingMachine",
    "SynchronousMachine",
    "SynchronousMachineKind",
    "SynchronousMachineOperatingMode",
    "PowerElectronicsConnection",
    "EnergyConsumer",
    "ConformLoad",
    "NonConformLoad",
    "energy_consumer_class",
    "LoadResponseCharacteristic",
    "CONSTANT_IMPEDANCE_NAME",
    "GeneratingUnit",
    "GENERATING_UNIT_CLASSES",
    "PowerElectronicsUnit",
    "PhotoVoltaicUnit",
    "PowerElectronicsWindUnit",
    "BatteryUnit",
    "BatteryStateKind",
    "POWER_ELECTRONICS_UNIT_CLASSES",
    "DynamicsFunctionBlock",
    "RotatingMachineDynamics",
    "SynchronousMachineDynamics",
    "SynchronousMachineDetailed",
    "SynchronousMachineTimeConstantReactance",
    "RotorKind",
]
