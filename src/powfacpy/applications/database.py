"""
The database interface is helpful to interact with larger numbers
of PF objects in the database (getting, setting, storing or comparing
attributes).
One use case is for example to define a set of standard parameters for a
larger model. Using the interface, one can easily get, store (e.g. in a json file) and later reset a set of parameters.

ToDo: Add tutorial for this interface (when there is more functionality).
"""

from __future__ import annotations

from fnmatch import fnmatchcase
from typing import Iterable, Any
import importlib
import inspect

import pandas as pd

from powfacpy.pf_classes.elm.comp import CompositeModel
from powfacpy.result_variables import ResVar
from powfacpy.applications.application_base import ApplicationBase
from powfacpy.base import string_manipulation as strman
from powfacpy.pf_classes.protocols import (
    PFGeneral,
    PFApp,
)
from powfacpy.pf_classes.elm.dsl import DSLModel


class Database(ApplicationBase):

    def __init__(
        self, pf_app: PFApp | None | bool = False, cached: bool = False
    ) -> None:
        super().__init__(pf_app, cached)

    def get_object_attributes(
        self,
        objs: Iterable[PFGeneral],
        class_attributes: dict = None,
        keys_are_pf_obj: bool = True,
        truncated_path: str = "",
        values_are_pf_obj: bool = True,
    ) -> dict[str, dict[str, str]]:
        """
        Get dictionary with attributes of objects.
        The keys of the dictionary are PF objects or their path.
        The values are dictionaries with keys (attribute names) and values (attribute values).

        Args:
            objs(Iterable[PFGeneral]): Iterable with PF objects.

            class_attributes(dict, optional): dictionary with keys (class names) and values (iterable with attribute names) to control which attributes are relevant for a class. The class names can contain wildcards ("*"). The attributes can contain '.' to reference objects (e.g. to a referenced type object: 'typ_id.Tan'). Defaults to None.

            Example:
            ```python
            {
                "ElmTr2": ["typ_id"],
                "*": ["loc_name", ],
                "ElmVac": ["bus1", "outserv"],
            }
            ```
            -> "loc_name" is relevant for every class

            keys_are_pf_obj (str, optional): If True, keys are PF objects, otherwise their paths are used as keys. Defaults to False.

            truncated_path(str, optional): If specified, this path is truncated from the keys (object paths). Defaults to "".
            Example:
            ```
            truncated_path = "Network Model\\Network Data"
            # then 'Network Model.IntPrjfolder\\Network Data.IntPrjfolder\\test_database_interface\\Grid.ElmNet\\AC Voltage Source.ElmVac'
            # becomes (first part truncated):
            'test_database_interface\\Grid.ElmNet\\AC Voltage Source.ElmVac"
            ```

            values_are_pf_obj (bool, optional): If True and if the value of an attribute is a PF object, it will be used as a value in the returned dictionary. Otherwise its path is returned. Defaults to True.

        Returns:
            dict[str, dict[str, str]]: PF objects' data
            Example:
            ```
            {
                "Network Model.IntPrjfolder\\Network Data.IntPrjfolder\\test_database_interface\\Grid.ElmNet\\AC Voltage Source.ElmVac": {
                        "loc_name": "AC Voltage Source",
                        "bus1": "Network Model.IntPrjfolder\\Network Data.IntPrjfolder\\test_database_interface\\Grid.ElmNet\\Terminal HV 1.ElmTerm\\Cub_1.StaCubic",
                        "outserv": 0
                },
                "Network Model.IntPrjfolder\\Network Data.IntPrjfolder\\test_database_interface\\Grid.ElmNet\\Terminal HV 1.ElmTerm\\Cub_1.StaCubic": {
                        "loc_name": "Cub_1"
                },
            }
            ```
        """
        if class_attributes is None:
            class_attributes = {
                "*": []
            }  # no relevant attributes -> get only keys (object paths)
        if truncated_path:  # include class names in truncated_path
            truncated_path = self.act_prj.get_path_of_obj_with_class_names(
                truncated_path
            )

        obj_attr_dict = {}
        for obj in objs:
            if not keys_are_pf_obj:
                key = self.act_prj.get_path_of_obj_with_class_names(obj)
                if truncated_path:
                    key = strman.truncate_until(
                        key, truncated_path + "\\"
                    )
            else:
                key = obj
            obj_attr_dict[key] = {}
            for class_name in class_attributes.keys():
                if fnmatchcase(
                    obj.GetClassName(), class_name
                ):  # fnmatch allows to use wildcards ("*")
                    for attr in class_attributes[class_name]:
                        val = self._handle_attribute_type_for_reading(
                            obj, attr, not values_are_pf_obj
                        )
                        if val is not False:
                            obj_attr_dict[key][attr] = val
        return obj_attr_dict

    def set_pf_obj_attribute_values(
        self, obj_attr_dict: dict, added_path: None | str = None
    ) -> None:
        """
        Writes the data of a dict to the PF database
        (the dict can be created e.g. with 'get_object_attributes').
        There are two options for the format of the dict (corresponding to the output of 'get_object_attributes' or 'get_obj_attribute_strings'):
        - keys: PF object or path, values: dict[attr, value]
        - keys: tuple(PF object or path, attr ), values: value

        Arguments:
          obj_attr_dict (dict): data
          added_path (str): Assumes that the objects' path is relative to a parent folder inside the project. Adds 'added_path' in order to be relative to the project root.
        """
        if not isinstance(list(obj_attr_dict)[0], tuple):
            for obj, attr_key_val in obj_attr_dict.items():
                obj = self._handle_obj_type(obj, added_path=added_path)
                for attr, value in attr_key_val.items():
                    obj, attr = self._handle_attribute_type_for_writing(obj, attr)
                    value = self._handle_value_type(obj, attr, value)
                    self.act_prj.set_attr(obj, {attr: value})
        else:
            for (obj, attr), value in obj_attr_dict.items():
                obj = self._handle_obj_type(obj, added_path=added_path)
                obj, attr = self._handle_attribute_type_for_writing(obj, attr)
                value = self._handle_value_type(obj, attr, value)
                self.act_prj.set_attr(obj, {attr: value})

    def _handle_obj_type(
        self, obj: PFGeneral | str, added_path: None | str = None
    ) -> PFGeneral:
        """Converts obj specified by their path to the actual PF object.

        Args:
            obj (PFGeneral | str): _description_
            added_path (None | str, optional): Added path prefix. Defaults to None.

        Returns:
            PFGeneral: object
        """ """"""
        if isinstance(obj, str):
            if added_path is not None:
                obj = added_path + "\\" + obj
            obj = self.act_prj.get_unique_obj(obj, include_subfolders=False)
        return obj

    def _handle_value_type(self, obj: PFGeneral, attr: str, value: Any):
        """Converts path strings in attribute values to PF objects.

        Args:
            obj (PFGeneral): PF object
            attr (str): attribute
            value (Any): value of attribute

        Returns:
            PF object | str:
        """
        if (
            isinstance(value, str)
            and getattr(obj.GetAttributeType(attr), "name", None) == "OBJECT"
        ):  # The attribute holds a PF object -> the string is the path of that object
            return self.act_prj.get_unique_obj(value)
        else:
            return value

    def _handle_attribute_type_for_reading(
        self,
        obj: PFGeneral,
        attr: str,
        paths_are_used_for_obj: bool = False,
        truncated_path: str = "",
    ) -> PFGeneral | str:
        """
        Various ways to handle attributes which are PF objects (i.e. a PF object holds another PF object as an attribute, e.g. a 'type') when
        reading from the PF database.

        PF objects can be read as
          - a PF object (pf_obj_handling="original_pf_obj")
          - the path of the object (pf_obj_handling="path", default)

        Arguments:
            obj (PFGeneral): PF object
            attr (str): Attribute of the object
            paths_are_used_for_obj (bool, optional): If True, the path of the object is returned instead of the object itself. Defaults to False.
            truncated_path: If 'paths_are_used_for_obj' is True, then 'truncated_path' is truncated from the beginning of the object's path. Defaults to "".

        Returns:
            PFGeneral | str: PF object or its path
        """
        attr = attr.split(".")
        attr_value = obj
        for a in attr:
            if attr_value is None:
                return False
            attr_value = self.act_prj.get_attr(attr_value, a)
        if isinstance(attr_value, (str, int, float)) or not attr_value:
            return attr_value
        else:  # Then it must be a PF object
            if not paths_are_used_for_obj:
                return attr_value
            else:
                if truncated_path:
                    return self.act_prj.get_path_of_obj_with_class_names(truncated_path)
                else:
                    return self.act_prj.get_path_of_obj_with_class_names(attr_value)

    def _handle_attribute_type_for_writing(
        self, obj: PFGeneral, attr: str
    ) -> tuple[PFGeneral, str]:
        """If the attr contains '.' (reference to another obj), return the referenced object and its attribute name. Otherwise just return the input arguments

        Args:
            obj (PFGeneral): PF object
            attr (str): attribute

        Returns:
            tuple[PFGeneral, str]: _description_
        """
        if "." in attr:
            attr = attr.split(".")
            for a in attr[0:-1]:
                obj = self.act_prj.get_attr(obj, a)
            attr = attr[-1]
        return obj, attr

    def make_loc_name_unique(
        self,
        pf_classes: list = ["Elm*"],
        objs: Iterable[PFGeneral] | None = None,
        suffix_separator: str = "_",
    ) -> dict[str, int]:
        """Change duplicate loc_name of calculation relevant objects of the same class to ensure that they are unique. Number the loc_name with a suffix '_n' where n is the count. Useful for example when loc_name are used as keys in a dict or labels in DataFrames (e.g. when exporting to pandapower format).

        Args:
            pf_classes (Iterable[str] | str, optional): Classes to be considered. Defaults to ["Elm*"].
            objs (Iterable[PFGeneral] | None): Selection ob objects to be considered. Defaults to None (all calculation relevant).
            suffix_separator (str): Suffix used to change duplicate names. Defaults to "_".

        Returns:
            dict[str, int]:
                keys: loc_names of objects;
                values: number of occurrences of loc_name in the original dataset.
        """

        def count_and_rename_objs() -> None:
            for obj in objs:
                name_with_class = obj.loc_name + "." + obj.GetClassName()
                if name_with_class not in obj_count.keys():
                    obj_count[name_with_class] = 1
                else:
                    obj_count[name_with_class] += 1
                    obj.loc_name = (
                        obj.loc_name + f"{suffix_separator}{obj_count[name_with_class]}"
                    )

        obj_count = {}
        if objs is not None:
            count_and_rename_objs()
        else:
            all_pf_classes = []
            for pf_class in pf_classes:
                all_pf_classes += self.get_class_names(pf_class)
            objs = []
            for class_name in all_pf_classes:
                objs += self.act_prj.app.GetCalcRelevantObjects(f"*.{class_name}")
            count_and_rename_objs()
        return obj_count

    def get_class_names(self, name: str = "*") -> list[str]:
        """Get match cases of 'name' with all PF classes from powfacpy.pf_classes.protocols."""
        class_names = []
        for cls_name, _cls in inspect.getmembers(
            importlib.import_module("powfacpy.pf_classes.protocols"), inspect.isclass
        ):
            if fnmatchcase(cls_name, name):
                class_names.append(cls_name)
        return class_names

    def get_result_variables(
        self,
        class_name: str,
        vars: list | str,
        simulation_type: str = "RMS_Bal",
        objs: list | None = None,
        index_format: str = "name",
    ) -> pd.DataFrame:
        """Get result variables for a specified class and simulation type.

        Args:
            class_name (str): Name of the class (e.g. "ElmSym", "ElmTr2", "ElmGenstat", ...)
            vars (list | str): list of variable names or a string pattern (e.g. "e_*") to filter the variable names of the specified class.
            simulation_type (str, optional): "Basic", "LF_Bal", "LF_Unbal", "RMS_Bal", "RMS_Unbal", "EMT", "Sensitivities_Bal". Defaults to "RMS_Bal".
            objs (list | None, optional): List of objects (class according to 'class_name) to get result variables for. If None, all calculation relevant objects of the specified class are used. Defaults to None.
            index_format (str, optional): Format of the index of the returned DataFrame. Options: "name" (loc_name, default), "path", "obj". Defaults to "name".

        Returns:
            pd.DataFrame: result variables of the specified class and simulation type. The index is the loc_name of the objects, the columns are a MultiIndex with the variable name and its description.
        """
        enum_class = getattr(getattr(ResVar, simulation_type), class_name)
        if isinstance(vars, str):
            vars = vars.replace(":", "_")
            # case-sensitive on every platform (fnmatch.filter is not on Windows): "m_u*" must not match "m_U"
            vars = [name for name in enum_class.__members__ if fnmatchcase(name, vars)]
        if objs is None:
            objs = self.act_prj.get_calc_relevant_obj("*." + class_name)
        var_values = {var: [None]*len(objs) for var in vars}
        for var in vars:
            for m, obj in enumerate(objs):
                attr = enum_class[var].value
                if obj.HasAttribute(attr):
                    val = obj.GetAttribute(attr)
                    # empty strings/lists/objects -> None, but keep numeric zeros (0, 0.0, False)
                    if not val and not isinstance(val, (int, float)):
                        val = None
                else:
                    val = None
                var_values[var][m] = val
        df = pd.DataFrame(var_values)
        if index_format == "path":
            df.index = [self.act_prj.get_path_of_object_in_active_project(o) for o in objs]
        elif index_format == "obj":
            df.index = objs
        else:
            df.index = [o.loc_name for o in objs]
        df.columns = pd.MultiIndex.from_tuples(
            [(enum_class[var].value, enum_class[var].__doc__)
                for var in vars]
        )
        return df

    def get_composite_model_parameters(self, composite_models: list | None = None, include_out_of_service: bool = False, obj_format: str = "name") -> dict:
        """_summary_

        Args:
            composite_models (list | None, optional): Composite models for which to get parameters. Defaults to None (all calculation relevant composite models).
            include_out_of_service (bool, optional): Whether to include out-of-service objects. Defaults to False.
            obj_format (str, optional): Format of the object keys in the returned dictionary ("name", "path", or "obj"). Defaults to "name".

        Returns:
            dict: A dictionary containing the parameters for each composite model.
        """
        if composite_models is None:
            composite_models = self.act_prj.get_calc_relevant_obj("*.ElmComp")
        model_parameters = {}
        for comp_model in composite_models:
            if obj_format == "path":
                comp_model_key = self.act_prj.get_path_of_object_in_active_project(comp_model)
            elif obj_format == "obj":
                comp_model_key = comp_model
            else:
                comp_model_key = comp_model.loc_name

            model_parameters[comp_model_key] = {}
            comp_model = CompositeModel(comp_model)
            for net_elm in comp_model.get_network_elms():
                if not net_elm:
                    continue
                if net_elm.GetClassName() == "ElmComp": # Subframe (composite model) inside the composite model
                    if net_elm.outserv and not include_out_of_service:
                        continue
                    net_elm = CompositeModel(net_elm)
                    model_parameters[comp_model_key] = model_parameters[comp_model_key] | self.get_composite_model_parameters([net_elm._obj], include_out_of_service=include_out_of_service, obj_format=obj_format)
                elif net_elm.GetClassName() == "ElmDsl":
                    if net_elm.outserv and not include_out_of_service:
                        continue
                    if obj_format == "path":
                        dsl_key = self.act_prj.get_path_of_object_in_active_project(net_elm)
                    elif obj_format == "obj":
                        dsl_key = net_elm
                    else:
                        dsl_key = net_elm.loc_name
                    net_elm = DSLModel(net_elm)
                    model_parameters[comp_model_key][dsl_key] = net_elm.get_parameters()
        return model_parameters

    def set_composite_model_parameters(self, model_parameters: dict) -> None:
        """Set parameters of composite models.

        Args:
            model_parameters (dict): dict
                keys: composite model (PF object, name or path),
                values: dict
                    keys: dsl model (PF object, name or path) or edge case:    subframe (composite model) inside the composite model,
                    values: dict
                        keys: parameter names
                        values: parameter values

        Example:
            ```python
            model_parameters = {
            "Network Model\\Network Data\\Grid\\Power Plant 02": {
                "Network Model\\Network Data\\Grid\\Power Plant 02\\AVR 02": {
                    "Ka": 10.0,
                    "Ta": 0.1
                },
                "Network Model\\Network Data\\Grid\\Power Plant 02\\Gov 02": {
                    "Kf": 0.5,
                    "Tf": 0.2
                }
            }
            pfdb.set_composite_model_parameters(model_parameters)

            ```
        """
        for comp_model_key, net_elms in model_parameters.items():
            if isinstance(comp_model_key, str):
                comp_model = self.act_prj.get_unique_obj(comp_model_key)
            else:
                comp_model = comp_model_key
            comp_model = CompositeModel(comp_model)
            for net_elm, parameters in net_elms.items():
                if isinstance(net_elm, str):
                    net_elm = self.act_prj.get_unique_obj(net_elm)
                if net_elm.GetClassName() == "ElmComp":
                    self.set_composite_model_parameters({net_elm: parameters})
                else:
                    net_elm = DSLModel(net_elm)
                    net_elm.set_parameter_values(parameters)


class DatabaseDict(dict, ApplicationBase):
    """Dictionary with
        - keys: PF objects or their path
        - values: dictionaries with object attribute names (keys) and attribute values (values)

    With convenience methods to set the values in PF (and store original values), etc.
    """

    def __init__(
        self,
        database_dict: dict,
        pf_app: PFApp | None | bool = False,
        cached: bool = False,
    ) -> None:
        ApplicationBase.__init__(self, pf_app, cached)
        dict.__init__(self, database_dict)

    def reset(self, new_dict: dict) -> None:
        """Reset dict.

        Args:
            new_dict (dict): replacement dict
        """
        self.clear()
        self.update(new_dict)

    def obj_to_str(
        self, truncate: None | str = None, inplace: bool = False
    ) -> DatabaseDict:
        """Transform PF objects in keys to path strings (PF objects in values of attributes are not affected).

        Args:
            truncate (None | str, optional): Truncate prefix from resulting path. Defaults to None.
            inplace (bool, optional): If True, this dict is modified. Defaults to False (return modified dict).

        Returns:
            DatabaseDict: modified dict
        """
        d_new = {}
        for obj, val in self.items():
            if not isinstance(obj, str):
                obj = self.act_prj.get_path_of_object_in_active_project(obj)
            if truncate is not None:
                obj = obj.removeprefix(truncate)
            d_new[obj] = val
        if inplace:
            self.reset(d_new)
        return DatabaseDict(d_new)

    def keys_to_obj_attr_str(
        self, truncate: None | str = None, inplace: bool = False
    ) -> DatabaseDict:
        """Transform PF objects in keys to strings containing object paths and attributes.

        Args:
            truncate (None | str, optional): Truncate prefix from resulting path. Defaults to None.
            inplace (bool, optional): If True, this dict is modified. Defaults to False (return modified dict).

        Returns:
            DatabaseDict: modified dict
        """
        d_strings = self.obj_to_str(truncate=truncate)
        d_new = {}
        for obj, dict_attr_val in d_strings.items():
            for attr, val in dict_attr_val.items():
                d_new[obj + "\\" + attr] = val
        if inplace:
            self.reset(d_new)
        return DatabaseDict(d_new)

    def get_obj_attribute_strings(self, truncate: None | str = None) -> list[str]:
        """Get list of object attribute strings.

        Args:
            truncate (None | str, optional): Truncate prefix from resulting path. Defaults to None.

        Returns:
            list[str]: object attribute strings
        """
        dbd = self.keys_to_obj_attr_str(truncate=truncate)
        return list(dbd.keys())

    def set_pf_obj_values(self, values: Iterable) -> None:
        """Set attribute values of PF objects in PF database using 'values'.

        Args:
            values (Iterable): Values (order must be aligned with the order of the keys in the dict)
        """
        for n, (obj, attr) in enumerate(self.keys()):
            obj.SetAttribute(attr, values[n])

    def set_values_of_dict(self, values: Iterable) -> None:
        """Set attribute values of PF objects in dict using 'values'.

        Args:
            values (Iterable): Values (order must be aligned with the order of the keys in the dict)
        """
        n = 0
        for obj, dict_attr_val in self.items():
            for attr in dict_attr_val.keys():
                self[obj][attr] = values[n]
                n += 1

    def set_values_of_dict_in_pf(self) -> None:
        """Set values of DatabaseDict in PF objects."""
        for obj, dict_attr_val in self.items():
            for attr, val in dict_attr_val.items():
                obj.SetAttribute(attr, val)

    def set_values_of_dict_in_pf_and_store_original(self) -> None:
        """Set values of DatabaseDict in PF objects and store the original values in this dict."""
        for obj, dict_attr_val in self.items():
            for attr, val in dict_attr_val.items():
                old_value = obj.GetAttribute(attr)
                obj.SetAttribute(attr, val)
                dict_attr_val[attr] = old_value
