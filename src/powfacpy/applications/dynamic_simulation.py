"""Module with interface for dynamic simulations (RMS/EMT)"""

from __future__ import annotations

from typing import TYPE_CHECKING
from warnings import warn
from os import getcwd, remove

import pandas as pd

from powfacpy.applications.application_base import ApplicationBase
from powfacpy.pf_classes.protocols import (
    ElmComp,
    PFGeneral,
    ComMod,
    ElmRes,
    ComRes,
    PFApp,
    ComInc,
    ComSim,
    IntEvt,
)
from powfacpy.exceptions import (
    PFInconsistentParamValueOfDSLModelInCompositeModel,
    PFInterfaceError,
    PFObjectAttributeTypeError,
)

if TYPE_CHECKING:
    from powfacpy.pf_classes.evt.shc import FaultKind, PhaseCode, ShortCircuitEvent


class DynamicSimulation(ApplicationBase):
    """Dynamic simulation interface"""

    def __init__(
        self, pf_app: PFApp | None | bool = False, cached: bool = False
    ) -> None:
        super().__init__(pf_app, cached)

    @property
    def initialization_obj(self) -> ComInc:
        return self.act_prj.get_from_study_case("ComInc")

    @property
    def simulation_obj(self) -> ComSim:
        return self.act_prj.get_from_study_case("ComSim")

    def initialize_sim(self, param=None):
        """
        Initialize time domain simulation.
        Parameters for 'ComInc' command object can be specified in 'param' dictionary.
        """
        cominc = self.act_prj.app.GetFromStudyCase("ComInc")
        if param is not None:
            self.act_prj.set_attr(cominc, param)
        return cominc.Execute()

    def run_sim(self, param=None):
        """
        Perform dynamic simulation.
        Parameters for 'ComSim' command object can be specified in 'param' dictionary.
        """
        comsim = self.act_prj.app.GetFromStudyCase("ComSim")
        if param is not None:
            self.act_prj.set_attr(comsim, param)
        return comsim.Execute()

    def initialize_and_run_sim(
        self,
        param_initialization: dict | None = None,
        param_simulation: dict | None = None,
    ):
        """Initialize and perform time domain simulation."""
        self.initialize_sim(param_initialization)
        self.run_sim(param_simulation)

    def get_eigenvalues_of_current_state(
        self, commod_parameters: dict[str, object] = {}
    ) -> pd.DataFrame:
        """Get the eigenvalues of the current state of the system.

        Uses the modal analysis command (ComMod) to calculate the eigenvalues (Eigenvectors and participation factors are omitted). The operating point of the current simulation time is used.
        Then uses result export (ComRes) to export the eigenvalues to csv, which is then read to a pandas DataFrame.

        Args:
            commod_parameters (dict[str, str], optional): Additional parameter settings of modal analysis command (ComMod). Defaults to {}.

        Returns:
            pd.DataFrame: pandas DataFrame with columns "real in 1/s", "imag in rad/s"
        """
        commod: ComMod = self.act_prj.get_from_study_case("ComMod")
        commod.iLeft = False
        commod.iRight = False
        commod.iPart = False
        commod.initMode = 0
        if commod_parameters:
            self.act_prj.set_attr(commod, commod_parameters)
        commod.Execute()

        elmres: ElmRes = commod.ResultFile
        comres: ComRes = self.act_prj.app.GetFromStudyCase("ComRes")
        comres.pResult = elmres
        comres.iopt_csel = 0  # export all variables
        comres.f_name = getcwd() + "\\temp.csv"
        comres.iopt_exp = 6  # export to csv format
        try:
            comres.Execute()
            df = pd.read_csv(
                comres.f_name, encoding="ISO-8859-1", header=[0, 1], index_col=0
            )
        finally:
            remove(comres.f_name)
        df.columns = ["real in 1/s", "imag in rad/s"]
        return df

    def create_dyn_sim_event(
        self,
        name_incl_class: str,
        params: dict[str, object] = {},
        parent_folder: PFGeneral | str = None,
        overwrite: bool = True,
    ):
        """Creates an event for dynamic simulations (RMS/EMT) and sets the parameters in 'params'.

        Args:
            name_incl_class (str): Event name including the class.

            params (dict, optional): Paramter-values dictionary for created event object. Defaults to {}.

            parent_folder (PFGeneral | str, optional): Folder where event is created. If None, the events folder from the initial conditions calculation (ComInc) is used. Defaults to None.

            overwrite (bool, optional): Overwrite existing event with same name. Defaults to True.
        """
        if not parent_folder:
            parent_folder = (
                self.act_prj.get_events_folder_from_initial_conditions_calc()
            )
        event_obj = self.act_prj.create_in_folder(
            name_incl_class, parent_folder, overwrite=overwrite
        )
        self.act_prj.set_attr(event_obj, params)
        return event_obj

    def create_short_circuit_event(
        self,
        name: str,
        target: PFGeneral | str,
        time: float,
        kind: FaultKind = "lineToLine",
        phases: PhaseCode | str = "ABC",
        *,
        clear_time: float | None = None,
        r_ground: float = 0.0,
        x_ground: float = 0.0,
        r_line_to_line: float = 0.0,
        x_line_to_line: float = 0.0,
        parent_folder: PFGeneral | str = None,
        overwrite: bool = True,
    ) -> list[ShortCircuitEvent]:
        """Create a short-circuit event (`EvtShc`) for a fault given with the CIM fault vocabulary, and optionally the event that clears it.

        See `powfacpy.pf_classes.evt.shc.fault_attributes` for `kind`, `phases`, the impedance and what PowerFactory supports.

        Args:
            name: Name of the fault event (without class); the clearing event is named "<name> clear".

            target: The faulted object (a terminal or a line), or its path.

            time: When the fault occurs, s.

            kind: The kind of fault (CIM `PhaseConnectedFaultKind`). Defaults to "lineToLine", which with the default phases is a three-phase fault.

            phases: The faulted phases (CIM `PhaseCode`). Defaults to "ABC".

            clear_time: When the fault is cleared, s; None for no clearing event.

            r_ground: Resistance between each faulted phase and ground, ohm.

            x_ground: Reactance between each faulted phase and ground, ohm.

            r_line_to_line: Resistance between the faulted phases, ohm.

            x_line_to_line: Reactance between the faulted phases, ohm.

            parent_folder: Folder of the events. If None, the events folder of the initial conditions calculation (ComInc).

            overwrite: Overwrite existing events with the same names.

        Returns:
            list[ShortCircuitEvent]: The fault event, followed by the clearing event if `clear_time` is given.

        Raises:
            PFInterfaceError: If PowerFactory has no fault type for `kind` on `phases`, the impedance cannot be mapped (see `fault_attributes`), or `clear_time` is not after `time`.
        """
        from powfacpy.pf_classes.evt.shc import ShortCircuitEvent, clear_attributes, fault_attributes

        attributes = fault_attributes(
            kind, phases, r_ground=r_ground, x_ground=x_ground, r_line_to_line=r_line_to_line, x_line_to_line=x_line_to_line
        )
        if clear_time is not None and clear_time <= time:
            raise PFInterfaceError(f"The fault must be cleared after it occurs (clear_time {clear_time} <= time {time}).")
        target = self.act_prj._handle_single_pf_object_or_path_input(target)
        events = [(f"{name}.EvtShc", time, attributes)]
        if clear_time is not None:
            events.append((f"{name} clear.EvtShc", clear_time, clear_attributes()))
        return [
            ShortCircuitEvent(
                self.create_dyn_sim_event(
                    event_name, {"p_target": target, "time": event_time, **event_attributes}, parent_folder, overwrite
                )
            )
            for event_name, event_time, event_attributes in events
        ]

    def clear_all_dyn_sim_events(self) -> None:
        """Clear all dynamic simulation events (the contents of the events folder of the initial conditions calculation, see `ActiveProject.get_events_folder_from_initial_conditions_calc`)."""
        event_folder: IntEvt = (
            self.act_prj.get_events_folder_from_initial_conditions_calc()
        )
        if event_folder is None or event_folder.GetClassName() != "IntEvt":
            # never clear anything else (clear_folder(None) clears the project folder)
            raise RuntimeError(f"not an events folder: {event_folder}")
        self.act_prj.clear_folder(event_folder)

    def create_event(
        self, name_incl_class, params={}, parent_folder=None, overwrite=True
    ):
        """Creates an event and sets the parameters in 'params'.

        Arguments:
          name_incl_class: Event name including the class.
          params: Parameter-values dictionary.
          parent_folder: If None, the events folder from the initial conditions calculation (ComInc) is used.
          overwrite: Oerwrite existing event with same name.
        """
        warn(
            f"{self.create_event.__name__} will be deprecated. Please use the method create_dyn_sim_event instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.create_dyn_sim_event(
            name_incl_class, params, parent_folder, overwrite
        )

    def get_dsl_model_parameter_names(self, dsl_model):
        """
        Get the parameter names of the block definition (BlkDef)
        of a dsl model.
        """
        dsl_model = self.act_prj._handle_single_pf_object_or_path_input(dsl_model)
        try:
            parameter_names = dsl_model.typ_id.sParams
            if parameter_names:
                return parameter_names[0].split(",")
        except AttributeError:
            msg = "Attribute 'typ_id' is of type 'None'"
            raise PFObjectAttributeTypeError(dsl_model, msg, self.act_prj)

    def get_dsl_models_inside_composite_model(self, composite_model):
        return self.act_prj.get_obj(
            "*.ElmDsl", parent_folder=composite_model, include_subfolders=True
        )

    def get_parameters_of_dsl_models_in_composite_model(
        self,
        composite_model: ElmComp,
        single_dict_for_all_dsl_models: bool = False,
    ):
        """
        Returns a dictionary with the parameter names (of the block definition)
        and values of all dsl models inside a composite model.

        dsl lookup variables (e.g. 'array_*', 'omatrix_*',.. ) are ignored.

        TODO: this method should be in the CompositeModel class

        Arguments:
          composite_model: ElmComp or its path

          single_dict_for_all_dsl_models:
            - If true, a single dictionary with the parameters of all dsl models is returned (no distinction is made between the dsl models).
            This assumes that a parameter that occurs in several dsl
            models has the same value.
            Example: {"a": 1, "b":0, "c":2}
            - If false, the returned dictionary contains dictionaries for each dsl model.
            Example:
              {
                "controller_a": {"a": 1, "b":0}
                "controller_b": {"a": 5, "c":2}
              }
        """
        composite_model = self.act_prj._handle_single_pf_object_or_path_input(
            composite_model
        )
        composite_model.SlotUpdate()
        dsl_models = self.get_dsl_models_inside_composite_model(composite_model)
        all_models_params_dict = {}
        for dsl_model in dsl_models:
            parameter_names_incl_dsl_lookup = self.get_dsl_model_parameter_names(
                dsl_model
            )
            # Ignore dsl lookup arrays/matrices
            parameter_names = []
            if parameter_names_incl_dsl_lookup:
                for parameter_name in parameter_names_incl_dsl_lookup:
                    if not self.is_dsl_lookup_arrays_and_matrices_name(parameter_name):
                        parameter_names.append(parameter_name)

            if parameter_names:
                parameter_names_and_values = self.act_prj.get_attr(
                    dsl_model, parameter_names
                )
                if single_dict_for_all_dsl_models:
                    for param_name in parameter_names:
                        if param_name in all_models_params_dict:
                            if (
                                all_models_params_dict[param_name]
                                != parameter_names_and_values[param_name]
                            ):
                                raise PFInconsistentParamValueOfDSLModelInCompositeModel(
                                    param_name, composite_model
                                )
                    all_models_params_dict = {
                        **all_models_params_dict,
                        **parameter_names_and_values,
                    }
                else:
                    all_models_params_dict[dsl_model.loc_name] = (
                        parameter_names_and_values
                    )
            elif not single_dict_for_all_dsl_models:
                all_models_params_dict[dsl_model.loc_name] = {}
        return all_models_params_dict

    def set_parameters_of_dsl_models_in_composite_model(
        self,
        composite_model,
        models_params_dict,
        single_dict_for_all_dsl_models=False,
    ) -> None:
        """
        Set the parameters of the dsl models (i.e. of its block definition) in
        a composite model.

        Args:
          composite_model: ElmComp or its path
          models_params_dict: dictionary with model parameters and values
          single_dict_for_all_dsl_models:
            - If true, models_params_dict is a single dictionary that is used to set the parameters of all dsl models.
            Example: {"a": 1, "b":0, "c":2} -> if a dsl model has an attribute ("a","b",
            "c"), the value is set, otherwise it is ignored.
            - If false, models_params_dict contains dictionaries for each dsl model.
            Example:
              {
              "controller_a": {"a": 1, "b":0}
              "controller_b": {"a": 5, "c":2}
              }
        """
        composite_model = self.act_prj._handle_single_pf_object_or_path_input(
            composite_model
        )
        if not single_dict_for_all_dsl_models:
            for dsl_model, parameter_value_dict in models_params_dict.items():
                dsl_model = self.act_prj.get_unique_obj(
                    dsl_model + ".ElmDsl",
                    parent_folder=composite_model,
                    include_subfolders=True,
                )
                self.act_prj.set_attr(dsl_model, parameter_value_dict)
        else:
            dsl_models = self.get_dsl_models_inside_composite_model(composite_model)
            for dsl_model in dsl_models:
                for param_name, value in models_params_dict.items():
                    if dsl_model.HasAttribute(param_name):
                        dsl_model.SetAttribute(param_name, value)

    @staticmethod
    def is_dsl_lookup_arrays_and_matrices_name(string: str):
        """
        dsl has a special variable type for lookup tables. Such variables
        are defined using certain variable names starting with e.g. 'array_'.
        """
        is_dsl_lookup = False
        for (
            dsl_lookup_name
        ) in DynamicSimulation.get_dsl_lookup_arrays_and_matrices_names():
            if dsl_lookup_name in string:
                is_dsl_lookup = True
        return is_dsl_lookup

    @staticmethod
    def get_dsl_lookup_arrays_and_matrices_names():
        return ["oarray_", "array_", "matrix", "omatrix"]

    @staticmethod
    def set_dsl_obj_array(
        dsl_obj, rows: list, array_num: int | None = None, size_included_in_array=True
    ) -> None:
        """Set the array of a DSL object ('Advanced 1' tab).
        The array_num specifies which array is set (if None,
        all arrays/colums are set).
        If size_included_in_array=True, the first row (where the size
        of the array is specified) is included.
        """
        if not size_included_in_array:
            if array_num is None:
                dsl_obj.SetAttribute("matrix:0", [len(rows)] * len(rows[0]))
            else:
                complete_row = dsl_obj.GetAttribute("matrix:0")
                complete_row[(array_num - 1) * 2] = len(rows)
                dsl_obj.SetAttribute("matrix:0", complete_row)
        for row_num, row in enumerate(rows):
            if not size_included_in_array:
                attrib = "matrix:" + str(row_num + 1)
            else:
                attrib = "matrix:" + str(row_num)
            if array_num is None:
                dsl_obj.SetAttribute(attrib, row)
            else:
                complete_row = dsl_obj.GetAttribute(attrib)
                complete_row[(array_num - 1) * 2] = row[0]
                complete_row[(array_num - 1) * 2 + 1] = row[1]
                dsl_obj.SetAttribute(attrib, list(complete_row))

    @staticmethod
    def set_dsl_obj_array_from_pandas_series(
        dsl_obj, series: pd.Series, array_num: int | None = None
    ) -> None:
        rows = [
            [float(time), float(value)]
            for time, value in zip(series.index.values, series.values)
        ]
        DynamicSimulation.set_dsl_obj_array(
            dsl_obj, rows, array_num=array_num, size_included_in_array=False
        )

    @staticmethod
    def get_dsl_obj_array(dsl_obj, array_num=None, size_included_in_array=True):
        """Get the array of DSL object ('Advanced 1' tab).
        The array_num specifies which array is returend (if None,
        all arays/colmns are returned).
        If size_included_in_array=True, the first row (where the size
        of the array is spedified) is included.
        """
        if not array_num:
            number_of_rows = int(max(dsl_obj.GetAttribute("matrix:0"))) + 1
        else:
            number_of_rows = (
                int(dsl_obj.GetAttribute("matrix:0")[(array_num - 1) * 2]) + 1
            )
        array = []
        for row_num in range(number_of_rows):
            if row_num == 0 and not size_included_in_array:
                continue
            attrib = "matrix:" + str(row_num)
            row = dsl_obj.GetAttribute(attrib)
            if array_num:
                row = [row[(array_num - 1) * 2], row[(array_num - 1) * 2 + 1]]
            array.append(row)
        return array
