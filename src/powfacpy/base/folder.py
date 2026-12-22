"""Classes for interaction with the PF database. Based on folders from where downstream objects can accessed (see class Folder). The class PFActiveProject inherits from Folder and adds some functionality for the active project.

The acronym 'PF' is used for 'PowerFactory'.
"""

from __future__ import annotations
from collections.abc import Iterable
from typing import Union, Callable, Generator, TYPE_CHECKING
from functools import partial, cached_property
from warnings import warn

from powfacpy.base.base import BaseObjectStatic
from powfacpy.base import string_manipulation as strman
from powfacpy.base.functional import objects_by_name
from powfacpy.pf_classes.protocols import (
    PFApp,
    PFGeneral,
    IntFolder,
    IntPrj,
    SetPrj,
    SetFilt,
)
from powfacpy.exceptions import (
    PFNonExistingObjectError,
    PFNonUniqueObjectError,
    PFNotActiveError,
    PFAttributeError,
    PFInvalidCondition,
    PFPathError,
    PFPathInputError,
)

#: Longest object name PowerFactory stores; it cuts longer names without an error.
MAX_NAME_LENGTH = 40

if TYPE_CHECKING:
    from powfacpy.base.attributes import Attributes
    from powfacpy.base.object_operations import ObjectOperations
    from powfacpy.base.paths import Paths


class Folder(BaseObjectStatic):
    """Class for interacting with folders in the PowerFactory database (any folder in the hierarchy).

    The class is very large and has methods to (you can search for sections):
        - Get objects (search for '# Get')
        - Create objects (search for '# Create')
        - Copy objects (search for '# Copy')
        - Delete objects (search for '# Delete')
        - Get/set attributes (search for '# Attributes')
        - Utils to handle user input etc. (search for '# Handle')
        - Utils to handle path strings (search for '# Path')
        - Other functionality (search for '# Other')

    The class is large to have a convenient interface with a lot of functionality to interact with the PF database (at the cost of the clarity of the code unfortunately).

    Note that 'app' is a class attribute, i.e. it is shared by all instances. This is convenient because there is only one 'app' object provided by 'powerfactory.GetApplication()'
    """

    app: PFApp

    def __init__(
        self, folder: Union[PFGeneral, str], pf_app: PFApp | None | bool = False
    ):
        """
        Args:
            folder (Union[PFGeneral, str]): folder object or path in active project (or in active user if no project is active)
            pf_app (PFApp | None | bool, optional): Powerfactory app (returned by GetApplication). Defaults to False (does not default to None because None is returned by GetApplication if something goes wrong; Therefore, None should raise an exception).

        Raises:
            TypeError: When pf_app is None. See explanation of argument 'pf_app'.
        """
        if pf_app:
            self.__class__.app = pf_app
        elif pf_app is None:
            raise TypeError(
                "The input app is of type 'NoneType'. Maybe the PowerFactory app was not loaded correctly."
            )
        if not isinstance(folder, str):
            self._obj = folder
        else:
            super().__init__(self.__class__.app.GetActiveProject())
            if not self._obj:  # Fallback if no project is active
                self._obj = self.__class__.app.GetCurrentUser()
            self._obj: PFGeneral = self._handle_single_pf_object_or_path_input(folder)

    @property
    def folder_obj(self):
        return self._obj

    @property
    def obj(self) -> PFGeneral:
        return self._obj

    def __getitem__(self, obj: str) -> PFGeneral:
        """Allows to call 'get_obj' (without optional arguments, i.e. subfolders are included) using brackets.

        Example: terminals = folder_instance['*.ElmTerm']
            where folder_instance is an instance of this class.

        Args:
            obj (str): Object(s) to search for

        Returns:
            PFGeneral: Pointers to object(s) from the PF database
        """
        return self.get_obj(obj, include_subfolders=True)

    def __iter__(self) -> Generator:
        for obj in self.get_obj(
            "*", include_subfolders=False, error_if_non_existent=False
        ):
            yield obj

    def __str__(self) -> str:
        return str(self._obj)

    def __len__(self) -> int:
        return len(self._obj.GetContents("*"))

    def __getattr__(self, name: str):
        """Forward unknown attributes/methods to the wrapped PF object.

        Only invoked when normal lookup fails, so the class's own attributes and
        methods always win. This makes a `Folder` / `ActiveProject` transparently expose everything of the object it wraps (`GetContents`, `GetParent`, `loc_name`, `CreateObject`, `pPrjSettings`, ...) - the same proxying `BaseChildStatic` does for the `Elm*` wrappers.

        Names starting with `_` are not forwarded: they are powfacpy-internal by
        convention, and this also prevents recursion before `_obj` is set.
        """
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._obj, name)

    ##################
    # Get
    ##################
    def get_obj(
        self,
        path: str,
        condition: Callable | None = None,
        parent_folder: Union[PFGeneral, Folder, str] | None = None,
        error_if_non_existent: bool = True,
        include_subfolders: bool = False,
        as_dict: bool = False,
    ) -> list[PFGeneral] | dict[str, PFGeneral]:
        """Get the PowerFactory object(s) under 'path'. By default, 'path' is relative to 'self._obj' (or the active project folder for instances of PFActiveProject).

        See also 'get_unique_obj'.

        Args:
            path (str): path to object(s), can contain wildcards ("*") after the last "\"

            condition (Callable, optional): filter for attributes etc.; example: "condition = lambda x : getattr(x,"uknom")==110; defaults to None

            parent_folder (Union[PFGeneral, Folder, str], optional): specify a parent folder/container (or its path) from where the search is started ('path' is then relative to 'parent_folder'); defaults to _folder/the active project folder for instances of PFActiveProject

            error_if_non_existent (bool, optional): raise exception if no objects are found; defaults to True

            include_subfolders (bool, optional): include subfolders in the search; defaults to False

            as_dict (bool, optional): return the objects in a dict by name (see `powfacpy.base.functional.objects_by_name`); defaults to False

        Raises:
            TypeError: If 'path' is not a string

            PFDuplicateNameError: If `as_dict` is True and two objects have the same name

        Returns:
            list[PFGeneral] | dict[str, PFGeneral]: List with PF objects, or a dict of them by name if `as_dict` is True

        Examples:
          pfbi.get_obj("Network Model\\Network Data\\Grid\\Terminal 1")

        The path can also start with "\\" and contain wildcards after last "\\":
          get_obj("\\Network Model\\Network Data\\Grid\\*.ElmTerm")

        With condition:
          pfbi.get_obj("Network Model\\Network Data\\Grid\\*.ElmTerm"",
            condition = lambda x : getattr(x,"uknom")==110)

        By name:
          pfbi.get_obj("*.ElmTerm", include_subfolders=True, as_dict=True)["Terminal 1"]

        Note that you can also use "r" at the beginning of the string
        argument to use single "\".
        """
        if as_dict:
            return objects_by_name(self.get_obj(path, condition, parent_folder, error_if_non_existent, include_subfolders))
        parent_folder = (
            self._obj
            if not parent_folder
            else self._handle_single_pf_object_or_path_input(
                parent_folder, include_subfolders=False
            )
        )

        if not include_subfolders:
            try:
                obj = parent_folder.GetContents(path)
            except RuntimeError:
                raise TypeError("Path must be of type string.")
        else:
            obj = self._handle_inclusion_of_subfolders(
                path, parent_folder, error_if_non_existent
            )
        if not obj:
            return self._handle_non_existing_obj(
                path, parent_folder, error_if_non_existent
            )
        if condition:
            obj_with_condition = self.get_by_condition(obj, condition)
            if obj_with_condition:
                return obj_with_condition
            else:
                return self._handle_condition_of_obj_not_met(
                    path, parent_folder, error_if_non_existent
                )
        else:
            return obj

    def get_obj_including_subfolders(
        self,
        path: str,
        condition: Callable | None = None,
        parent_folder: Union[PFGeneral, Folder, str] | None = None,
        error_if_non_existent: bool = True,
    ) -> list[PFGeneral]:
        """Call 'get_obj' including subfolders."""
        return self.get_obj(
            path,
            condition=condition,
            parent_folder=parent_folder,
            error_if_non_existent=error_if_non_existent,
            include_subfolders=True,
        )

    def get_obj_partial(self, *args, **kwargs) -> Callable:
        """Partial evaluation of 'get_obj'.

        Returns a callable to get_obj.

        Example: a = get_obj_lazy("path\\to\\obj", error_if_non_existent=False)
                 a() # This calls 'get_obj' with given arguments

        For further information arguments etc. see 'get_obj'.
        """
        return partial(self.get_obj, *args, **kwargs)

    def get_unique_obj(
        self,
        path: str,
        condition: Callable | None = None,
        parent_folder: Union[PFGeneral, Folder, str] = None,
        error_if_non_existent: bool = True,
        include_subfolders: bool = False,
    ) -> PFGeneral | None:
        """Get unique PowerFactory object under 'path'.

        Use this method if you want to access one single unique object.
        This method is an alternative to 'get_obj' and returns the unique object instead of a list (that needs to be accessed with '[0]'). It also checks whether the found object is unique (only one object is found).

        Args:
            path (str): path to object;
            can contain wildcards ("*") after the last "\"

            condition (Callable, optional):
            filter for attributes etc.; example: "condition = lambda x : getattr(x,"uknom")==110;
            defaults to None

            parent_folder (Union[PFGeneral, Folder, str], optional):
            specify a parent folder/container (or its path) from where the search is started ('path' is then relative to 'parent_folder');
            defaults to _folder/the active project folder for instances of PFActiveProject

            error_if_non_existent (bool, optional):
            raise exception if no objects are found;
            defaults to True

            include_subfolders (bool, optional):
            include subfolders in the search;
            defaults to False

        Raises:
            TypeError:
            If 'path' is not a string.
            PFNonUniqueObjectError (a TypeError subclass):
            If several objects were found.

        Returns:
            PFGeneral: PF object
        """
        obj = self.get_obj(
            path,
            condition=condition,
            parent_folder=parent_folder,
            error_if_non_existent=error_if_non_existent,
            include_subfolders=include_subfolders,
        )
        if obj:
            if len(obj) < 2:
                return obj[0]
            else:
                if parent_folder:
                    parent_folder_str = (
                        f" in '{self.get_path_of_object(parent_folder)}'"
                    )
                else:
                    parent_folder_str = ""
                raise PFNonUniqueObjectError(path, parent_folder_str)
        else:
            return None

    def get_single_obj(
        self,
        path: str,
        parent_folder: Union[PFGeneral, Folder, str] = None,
        error_if_non_existent: bool = True,
        include_subfolders: bool = False,
    ) -> PFGeneral | None:
        """DEPRECATED: Use 'get_unique_obj' instead.

        Get unique PowerFactory object under 'path'.

        .. deprecated::
            Use :meth:`get_unique_obj` instead. This method now forwards to it.

        Use this method if you want to access one single unique object.
        This method is an alternative to 'get_obj' and returns the unique object instead of a list (that needs to be accessed with '[0]'). It also checks whether the found object is unique (only one object is found).

        Args:
            path (str): path to object(s);
            can contain wildcards ("*") after the last "\"

            condition (Callable, optional):
            filter for attributes etc.; example: "condition = lambda x : getattr(x,"uknom")==110;
            defaults to None

            parent_folder (Union[PFGeneral, Folder, str], optional):
            specify a parent folder/container (or its path) from where the search is started ('path' is then relativ to 'parent_folder');
            defaults to _folder/the active project folder for instances of PFActiveProject

            error_if_non_existent (bool, optional):
            raise exception if no objects are found;
            defaults to True

            include_subfolders (bool, optional):
            include subfolders in the search;
            defaults to False

        Raises:
            TypeError:
            If 'path' is not a string.
            If several objects were found.

        Returns:
            PFGeneral: PF object
        """
        warn(
            "'get_single_obj' is deprecated, use 'get_unique_obj' instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_unique_obj(
            path,
            parent_folder=parent_folder,
            error_if_non_existent=error_if_non_existent,
            include_subfolders=include_subfolders,
        )

    def get_multiple_obj_from_similar_sub_directories(
        self, parent_folders: Union[list[PFGeneral], str], sub_path: str
    ) -> list[PFGeneral]:
        """Get multiple objects that are in a similar subdirectory relativ to
        their parent folders

        Args:
            parent_folders (Union[list[PFGeneral], str]): parent folders

            sub_path (str):
                path within the parent folders (string). Must be  unique (don't use placeholders '*')

        Returns:
            list[PFGeneral]: list of PF objects

        Example:
          If you want to get the "All calculation" objects of all the study cases in the study case folder, use
            'self.get_multiple_obj_from_similar_sub_directories(
              'Study Cases\\','All calculations')'
        """
        if isinstance(parent_folders, str):
            parent_folders = self.get_obj(parent_folders)
        objs = []
        for parent in parent_folders:
            parent = self._handle_single_pf_object_or_path_input(parent)
            objs.append(self.get_unique_obj(sub_path, parent_folder=parent))
        return objs

    def get_upstream_obj(
        self,
        start_obj_or_path: Union[PFGeneral, str],
        condition: Callable,
        error_if_non_existent: bool = True,
    ) -> PFGeneral:
        """Get upstream object that meets the condition.

        Searches upstream in the PF database hierarchy.

        Args:
            start_obj_or_path (Union[PFGeneral, str], optional): Object/folder (or its path) to start from

            condition (Callable): Condition for the searched object

            error_if_non_existent (bool, optional): If True, an exception is raised if no upstream object is found. Defaults to True.

        Returns:
            PFGeneral: The PF object found
        """
        start_obj_or_path = (
            self._obj
            if not start_obj_or_path
            else self._handle_single_pf_object_or_path_input(start_obj_or_path)
        )
        obj_or_path = start_obj_or_path.GetParent()
        if obj_or_path:
            if condition(obj_or_path):
                return obj_or_path
            else:
                return self.get_upstream_obj(
                    obj_or_path, condition, error_if_non_existent=error_if_non_existent
                )
        else:
            if error_if_non_existent:
                raise PFInvalidCondition(
                    "No upstream object fulfills the condition."
                )
            else:
                return None

    def get_by_condition(
        self, objects: list[PFGeneral], condition: Callable
    ) -> list[PFGeneral]:
        """Get objects (from a list of objects) which satisfy 'condition'.

        Args:
            objects (list[PFGeneral]): list of objects
            condition (Callable): e.g. lambda function

        Raises:
            PFAttributeError: If 'condition' queries attributes which an item in 'objects' does not have.
            TypeError: ToDo

        Returns:
            list[PFGeneral]: PF objects

        Example:
          pfbi.get_by_condition(list_of_objects, lambda x : getattr(x,"uknom")==110)
        """
        objects_that_meet_condition = []
        for obj in objects:
            try:
                if condition(obj):
                    objects_that_meet_condition.append(obj)
            except AttributeError as e:
                raise PFAttributeError(obj, e, self)
            except TypeError as e:
                object_str = self.get_path_of_object(obj)
                raise TypeError(
                    f"{e}. Maybe an unexpected type is used "
                    f"for an attribute of object '{object_str}'."
                )
        return objects_that_meet_condition

    def get_project_settings(self) -> SetPrj:
        """Get project settings object."""
        # project_settings_folder = self.get_unique_obj("*.SetFold")
        # return self.get_unique_obj("*.SetPrj", parent_folder=project_settings_folder)
        return self.app.GetActiveProject().pPrjSettings

    def get_external_data_directory(self) -> str:
        dir: str = self.get_project_settings().extDataDir
        return self._replace_special_PF_characters_in_path_string(dir)

    def get_workspace_directory(self) -> str:
        return self.app.GetWorkspaceDirectory()[0:-1]

    def get_installation_directory(self) -> str:
        return self.app.GetInstallationDirectory()[0:-1]

    ##################
    # Create
    ##################
    def create_by_path(
        self, path: str, overwrite: bool = True, use_existing: bool = False
    ) -> PFGeneral:
        """Create an object by specifying its path (including the class at the end) and return the object.

        Args:
            path (str): path including class name at the end.
            overwrite (bool, optional): Overwrite existing object. Defaults to True.

        Raises:
            TypeError: If 'path' is not a string

        Returns:
            PFGeneral: The created object

        Example:
          pfbi.create_by_path('Library\\Dynamic Models\\dummy.BlkDef')
        """
        try:
            folder_path, obj_name_incl_class = path.rsplit("\\", 1)
        except AttributeError:
            raise TypeError("The argument 'path' must be of type string.")
        folder = self.get_unique_obj(folder_path)
        return self.create_in_folder(
            obj_name_incl_class, folder, overwrite=overwrite, use_existing=use_existing
        )

    def create_in_folder(
        self,
        obj: str,
        folder: PFGeneral | Folder | str = None,
        overwrite: bool = True,
        use_existing: bool = False,
    ) -> PFGeneral:
        """Create an object inside a folder and return the object.

        Args:
            obj (str): obj including class, e.g. 'model.BlkDef'

            folder (Union[PFGeneral, Folder, str], optional): Target folder. Defaults to None (i.e. 'self._obj')

            overwrite (bool, optional): objects with the same name will be overwritten. Defaults to True.

            use_existing (bool, optional):
                If an object with the same name exists, a new object with "(1)"/"(2)".. in its loc_name is created.
                If use_existing is True and an object with the same name exists, the method just returns the existing object.
                Defaults to False.

        Raises:
            TypeError: If 'obj' is not a string

        Returns:
            PFGeneral: The created object

        Example:
          folder.create_in_folder("dummy2.BlkDef", "Library\\Dynamic Models",)
        """
        folder = (
            self._obj
            if not folder
            else self._handle_single_pf_object_or_path_input(folder)
        )
        try:
            obj_name, _, class_name = obj.rpartition(".")
        except AttributeError:
            raise TypeError("The argument 'obj' must be of type string.")
        if use_existing:
            existing_obj = self.get_unique_obj(
                obj, parent_folder=folder, error_if_non_existent=False
            )
            if existing_obj:
                return existing_obj
        elif overwrite:
            self._delete_existing_in_target(obj, folder)
        return folder.CreateObject(class_name, obj_name)

    def create_directory(
        self, directory: str, parent_folder: Union[PFGeneral, Folder, str] = None
    ) -> IntFolder:
        """Create a directory of folders ('IntFolder') if the directory does not exist yet.

        Similar to 'mkdir' command in Windows.

        Args:
            directory (str): path with folders
                Example: 'folder1\\folder2\\folder3'

            parent_folder (Union[PFGeneral, Folder, str], optional): Folder to start from. Defaults to None.

        Returns:
            IntFolder: the folder in the lowest subdirectory.
        """
        if not self.path_exists(directory, parent=parent_folder):
            folder = self._obj if not parent_folder else parent_folder
            folder_names = directory.split("\\")
            for folder_name in folder_names:
                if not self.path_exists(folder_name, parent=folder):
                    folder = self.create_in_folder(folder_name + ".IntFolder", folder)
                else:
                    folder = self.get_unique_obj(
                        folder_name, parent_folder=folder, include_subfolders=False
                    )
            return folder
        else:
            return self.get_unique_obj(
                directory, parent_folder=parent_folder, include_subfolders=False
            )

    def create_filter_obj(
        self,
        name: str,
        folder: str | PFGeneral,
        object_filter: str,
        look_in: PFGeneral | str,
        expression: str,
        include_subfolders: bool = True,
        only_calc_relevant_obj: bool = False,
        overwrite=True,
        use_existing=False,
    ) -> SetFilt:
        """Create filter object (SetFilt)

        Args:
            name (str): Name of filter object.

            folder (PFGeneral | Folder | str): target folder where filer is created.

            object_filter (str): Object/class filter (parameter 'objset'). Class names sparated by commas, e.g. '*.ElmTerm, *.ElmLne'.

            look_in (PFGeneral | str): Folder from which search is started (parameter 'pstart').

            expression (str): filter expression (parameter 'expr'), e.g. 'uknom>100.and.uknom<380.and.iUsage=0'

            include_subfolders (bool, optional): Include subfolders in search. Defaults to True.

            only_calc_relevant_obj (bool, optional): Search only for calc. relevant objects. Defaults to True.

            overwrite (bool, optional): Overwrite possible existing filter object. Defaults to True.

            use_existing (bool, optional): See description of 'create_in_folder' in 'Folder' class of powfacpy. Defaults to False.

        Returns:
            SetFilt: Filter object
        """

        filter_obj: SetFilt = self.create_in_folder(
            name + ".SetFilt",
            folder=folder,
            overwrite=overwrite,
            use_existing=use_existing,
        )
        look_in = self._handle_single_pf_object_or_path_input(look_in)
        filter_obj.objset = [object_filter]
        filter_obj.expr = [expression]  # 'expr' is a list-typed PF attribute
        filter_obj.pstart = look_in
        filter_obj.isubfold = include_subfolders
        filter_obj.icalcrel = only_calc_relevant_obj
        return filter_obj

    ##################
    # Copy
    ##################
    def copy_obj(
        self,
        obj_or_path: Union[PFGeneral, str, list[PFGeneral]],
        target_folder: Union[PFGeneral, Folder],
        overwrite: bool = True,
        condition: Callable = None,
        parent_folder: Union[PFGeneral, Folder, str] = None,
        error_if_non_existent: bool = True,
        include_subfolders: bool = False,
    ) -> list[PFGeneral]:
        """Copy object(s) to 'target_folder'. See `self.objects.copy` for the arguments."""
        return self.objects.copy(
            obj_or_path=obj_or_path,
            target_folder=target_folder,
            overwrite=overwrite,
            condition=condition,
            parent_folder=parent_folder,
            error_if_non_existent=error_if_non_existent,
            include_subfolders=include_subfolders,
        )

    def copy_single_obj(
        self,
        obj_or_path: Union[PFGeneral, str],
        target_folder: Union[PFGeneral, Folder, str],
        overwrite: bool = True,
        use_existing: bool = False,
        new_name: str = None,
        parent_folder: Union[PFGeneral, Folder, str] = None,
        error_if_non_existent: bool = True,
    ) -> PFGeneral:
        """Copy a single PF object to 'target_folder' See `self.objects.copy_single` for the arguments."""
        return self.objects.copy_single(
            obj_or_path=obj_or_path,
            target_folder=target_folder,
            overwrite=overwrite,
            use_existing=use_existing,
            new_name=new_name,
            parent_folder=parent_folder,
            error_if_non_existent=error_if_non_existent,
        )

    def copy_project(
        self,
        project_or_path_in_current_user: PFGeneral | str | None = None,
        target_folder_or_path_in_current_user: PFGeneral | str | None = None,
        overwrite: bool = True,
        use_existing: bool = False,
        new_name: str = None,
        error_if_non_existent: bool = True,
    ) -> IntPrj:
        """Copy a project of the current user into a folder of the current user.

        The source project is deactivated first, and so is the active project if it is the one the copy overwrites (PowerFactory cannot delete an active project), e.g. the copy of a previous run that is still active. A typical use is a fresh working copy of an example project: `act_prj.copy_project(r"powfacpy\\39_bus_new_england", "powfacpy", new_name="my_copy").Activate()`.

        Args:
            project_or_path_in_current_user: The project, or its path in the current user. Defaults to the active project.

            target_folder_or_path_in_current_user: The target folder, or its path in the current user. Defaults to the current user.

            overwrite: Overwrite an existing project of the same name in the target folder.

            use_existing: Return an existing project of the same name instead of copying.

            new_name: Name of the copy. Defaults to the name of the source project.

            error_if_non_existent: Raise if the source project does not exist.

        Returns:
            IntPrj: The copy (not activated).
        """
        user = self.app.GetCurrentUser()
        if project_or_path_in_current_user is None:
            project_or_path_in_current_user: IntPrj = self.app.GetActiveProject()
        elif isinstance(project_or_path_in_current_user, str):
            project_or_path_in_current_user: IntPrj = self.get_unique_obj(
                project_or_path_in_current_user, parent_folder=user
            )
        copy_name = new_name or project_or_path_in_current_user.loc_name
        if len(copy_name) > MAX_NAME_LENGTH:
            # PowerFactory would cut the name silently; a later copy with the same name would then not overwrite it but become "...(1)"
            raise ValueError(f"The project name {copy_name!r} is longer than PowerFactory's {MAX_NAME_LENGTH} characters.")
        project_or_path_in_current_user.Deactivate()
        if target_folder_or_path_in_current_user is None:
            target_folder_or_path_in_current_user = user
        elif isinstance(target_folder_or_path_in_current_user, str):
            target_folder_or_path_in_current_user = self.get_unique_obj(
                target_folder_or_path_in_current_user, parent_folder=user
            )
        active = self.app.GetActiveProject()
        if (
            overwrite
            and active is not None
            and active.loc_name == copy_name
            and active.GetParent().GetFullName() == target_folder_or_path_in_current_user.GetFullName()
        ):
            active.Deactivate()
        return self.copy_single_obj(
            project_or_path_in_current_user,
            target_folder=target_folder_or_path_in_current_user,
            overwrite=overwrite,
            use_existing=use_existing,
            new_name=new_name,
            error_if_non_existent=error_if_non_existent,
        )

    ##################
    # Move
    ##################

    def move_obj(
        self,
        obj_or_path: Union[PFGeneral, str, list[PFGeneral]],
        target_folder: Union[PFGeneral, Folder, str],
        overwrite: bool = True,
        condition: Callable = None,
        parent_folder: Union[PFGeneral, Folder, str] = None,
        error_if_non_existent: bool = True,
        include_subfolders: bool = False,
    ) -> int:
        """Move object(s) to 'target_folder'. See `self.objects.move` for the arguments."""
        return self.objects.move(
            obj_or_path=obj_or_path,
            target_folder=target_folder,
            overwrite=overwrite,
            condition=condition,
            parent_folder=parent_folder,
            error_if_non_existent=error_if_non_existent,
            include_subfolders=include_subfolders,
        )

    def move_single_obj(
        self,
        obj_or_path: Union[PFGeneral, str],
        target_folder: Union[PFGeneral, Folder, str],
        overwrite: bool = True,
        parent_folder: Union[PFGeneral, Folder, str] = None,
        error_if_non_existent: bool = True,
        include_subfolders: bool = False,
    ) -> int:
        """Move single PF object to 'target_folder'. See `self.objects.move_single` for the arguments."""
        return self.objects.move_single(
            obj_or_path=obj_or_path,
            target_folder=target_folder,
            overwrite=overwrite,
            parent_folder=parent_folder,
            error_if_non_existent=error_if_non_existent,
            include_subfolders=include_subfolders,
        )

    ##################
    # Delete
    ##################
    def delete_obj(
        self,
        obj_or_path: Union[PFGeneral, str],
        condition: Callable = None,
        parent_folder: Union[PFGeneral, str] = None,
        error_if_non_existent: bool = True,
        include_subfolders: bool = False,
    ):
        """Delete PF object(s). See `self.objects.delete` for the arguments."""
        return self.objects.delete(
            obj_or_path=obj_or_path,
            condition=condition,
            parent_folder=parent_folder,
            error_if_non_existent=error_if_non_existent,
            include_subfolders=include_subfolders,
        )

    def _delete_existing_in_target(
        self,
        obj_or_name: PFGeneral | str,
        target_folder: PFGeneral | Folder,
        new_name: str | None = None,
    ) -> None:
        """Delete an object of the same name and class already present in `target_folder`. See `self.objects._delete_existing_in_target` for the arguments."""
        return self.objects._delete_existing_in_target(
            obj_or_name=obj_or_name,
            target_folder=target_folder,
            new_name=new_name,
        )

    def clear_folder(self, folder: Union[PFGeneral, Folder, str] = None):
        """Clear all objects inside folder (including hidden objects). See `self.objects.clear` for the arguments."""
        return self.objects.clear(
            folder=folder,
        )

    ##################
    # Attributes
    ##################
    def get_attr(
        self,
        obj: Union[PFGeneral, str],
        attr: str,
        parent_folder: Union[PFGeneral, Folder, str] = None,
    ) -> Union[int | float | str | PFGeneral | list]:
        """Get the value of an attribute of an object. See `self.attributes.get` for the arguments."""
        return self.attributes.get(
            obj=obj,
            attr=attr,
            parent_folder=parent_folder,
        )

    def get_attr_by_path(
        self, path_with_attr: str
    ) -> Union[int | float | str | PFGeneral | list]:
        """Get attribute using the path including the atrribute name See `self.attributes.get_by_path` for the arguments."""
        return self.attributes.get_by_path(
            path_with_attr=path_with_attr,
        )

    def set_attr(
        self,
        obj: Union[PFGeneral, str],
        params: dict,
        parent_folder: Union[PFGeneral, Folder, str] = None,
        resolve_enum_names: bool = False,
    ) -> None:
        """Set the attribute(s) of an object. See `self.attributes.set` for the arguments."""
        return self.attributes.set(
            obj=obj,
            params=params,
            parent_folder=parent_folder,
            resolve_enum_names=resolve_enum_names,
        )

    def set_attr_by_path(
        self, path_with_attr: str, value: Union[int | float | str | PFGeneral | list]
    ):
        """Set attribute using the path including the attribute name. See `self.attributes.set_by_path` for the arguments."""
        return self.attributes.set_by_path(
            path_with_attr=path_with_attr,
            value=value,
        )

    ##################
    # Handle
    ##################
    def _handle_inclusion_of_subfolders(
        self,
        path: str,
        parent_folder: Union[PFGeneral, Folder, str],
        error_if_non_existent: bool,
    ) -> Union[list, PFGeneral]:
        """Handle the inclusion of subfolders in search for objects.

        If subfolders are included, 'GetChildren' must be used instead of 'GetContents'. 'GetChildren' requires the input to be splitted between path and object name.

        Args:
            path (str): Path to object(s)

            parent_folder (Union[PFGeneral, Folder,str]): Parent folder where search is started

            error_if_non_existent (bool): Raise exception if no objects are found

        Raises:
            TypeError: If 'path' is not a string

        Returns:
            Union[list, PFGeneral]: Retrieved objects
        """
        try:
            path_folder_list = path.split("\\")
            head, tail = "\\".join(path_folder_list[:-1]), path_folder_list[-1]
        except AttributeError:
            raise TypeError("Path must be of type string.")
        if head:
            new_parent_folder = parent_folder.GetContents(head)
            if new_parent_folder:
                parent_folder = new_parent_folder[0]
            else:
                return self._handle_non_existing_obj(
                    head, parent_folder, error_if_non_existent
                )
        return parent_folder.GetChildren(1, tail, 1)

    def _handle_non_existing_obj(
        self,
        path: str,
        parent_folder: Union[PFGeneral, Folder, str],
        error_if_non_existent: bool,
    ) -> list:
        """Handle the attempted access to a non existent object.

        Args:
            path (str): path to object

            parent_folder (Union[PFGeneral, Folder, str]): search is started from here

            error_if_non_existent (bool): raise exception if non existent

        Raises:
            powfacpy.PFPathError: if 'error_if_non_existent' is True

        Returns:
            list: empty list if 'error_if_non_existent' is False
        """
        if not error_if_non_existent:
            return []
        else:
            exists_bool, existing_path, non_existing_child = self.path_exists(
                path, parent_folder, return_info=True
            )
            raise PFPathError(non_existing_child, existing_path)

    def _handle_condition_of_obj_not_met(
        self,
        path: str,
        parent_folder: Union[PFGeneral, Folder],
        error_if_non_existent: bool,
    ) -> list | None:
        """Handle the attempted access to an object with a specific condition, when such object(s) were found, but none of them meets the condition.

        Args:
            path (str): path of the object(s)

            obj (list[Union[PFGeneral, Folder]]): list of objects found using path, but none of them satisfies the condition

            error_if_non_existent (bool): raise exception

        Raises:
            PFNonExistingObjectError: If 'error_if_non_existent' is True

        Returns:
            list | None: empty list
        """
        if not error_if_non_existent:
            return []
        else:
            # head, tail = os_path.split(path)
            raise PFNonExistingObjectError(parent_folder, path, condition=True)

    def _handle_pf_object_or_path_input(
        self,
        obj_or_path: Union[PFGeneral, str],
        condition: bool = None,
        parent_folder: Union[PFGeneral, Folder, str] = None,
        error_if_non_existent: bool = True,
        include_subfolders: bool = False,
    ) -> PFGeneral | list[PFGeneral]:
        """Handles the input argument 'obj_or_path' when a method accepts either
          - a path string
          - a PF object
          - an iterable (of PF objects)

        Note: Unfortunately, it cannot be checked whether 'obj' is a PF DataObject, because the module powerfactory is not available.

        See also '_handle_single_pf_object_or_path_input'

        Args:
            obj_or_path (Union[PFGeneral, str]): see get_obj

            condition (bool, optional): see get_obj. Defaults to None.
            parent_folder (Union[PFGeneral, Folder, str], optional): see get_obj. Defaults to None.

            error_if_non_existent (bool, optional): see get_obj. Defaults to True.

            include_subfolders (bool, optional): see get_obj. Defaults to False.

        Returns:
            PFGeneral:
                - PF object(s) in a list.
                - If 'obj_or_path' is a path string, it returns the PF object(s) of that path.
                - If 'obj_or_path' is a PF object (or multiple), it does nothing and just returns the object(s).
        """
        if isinstance(obj_or_path, str):
            return self.get_obj(
                obj_or_path,
                condition=condition,
                parent_folder=parent_folder,
                error_if_non_existent=error_if_non_existent,
                include_subfolders=include_subfolders,
            )
        elif not isinstance(obj_or_path, Iterable):
            return [obj_or_path]
        elif not isinstance(obj_or_path[0], str):
            return obj_or_path
        else:
            objs = []
            for obj in obj_or_path:
                objs += self.get_obj(obj)
            return objs

    def _handle_single_pf_object_or_path_input(
        self,
        obj_or_path: Union[PFGeneral, str],
        parent_folder: Union[PFGeneral, Folder, str] = None,
        error_if_non_existent: bool = True,
        include_subfolders: bool = False,
    ) -> PFGeneral:
        """Handles the input argument when a method accepts either
          - a path string
          - or a PF object
          - but NOT an iterable of PF objects (difference to    _handle_pf_object_or_path_input)

        Note: Unfortunately, it cannot be checked whether 'obj' is a PF DataObject, because the module powerfactory is not available.

        See also method 'handle_pf_object_path_input'

        Args:
            obj (Union[PFGeneral, str]): see get_unique_obj

            parent_folder (Union[PFGeneral, Folder, str], optional): see get_unique_obj. Defaults to None.

            error_if_non_existent (bool, optional): see get_unique_obj. Defaults to True.

        Raises:
            TypeError: If 'obj_or_path' is an iterable (unexpected), a meaningfull error is raised.

        Returns:
            PFGeneral: If 'obj_or_path' is a path string, it returns the PF object of that path.
            If 'obj_or_path' is a PF object, it does nothing and just returns the object.
        """
        if isinstance(obj_or_path, str):
            return self.get_unique_obj(
                obj_or_path,
                parent_folder=parent_folder,
                error_if_non_existent=error_if_non_existent,
                include_subfolders=include_subfolders,
            )
        elif isinstance(obj_or_path, Iterable) and not isinstance(obj_or_path, Folder):
            elements_count = len(obj_or_path)
            if obj_or_path:
                first_obj_type = type(obj_or_path[0])
                try:
                    first_obj_path = self.get_path_of_object(obj_or_path[0])
                    msg_obj = f"The first element is of type {first_obj_type} and its path is {first_obj_path}."
                except AttributeError:
                    msg_obj = f"The first element is of type {first_obj_type}."
                msg = f"Expected a PowerFactory object or a path string. Instead an iterable of length {elements_count} is given. {msg_obj}"
                raise TypeError(msg)
            else:
                msg = f"Expected a PowerFactory object or a path string. Instead an empty object of type '{type(obj_or_path).__name__}' is given."
                raise TypeError(msg)
        else:  # If all former conditions are False, it is assumed that the
            # input already was a PF object.
            return obj_or_path

    ######################
    # Paths
    ######################
    def path_exists(
        self,
        path: str,
        parent: Union[PFGeneral, Folder, str] = None,
        return_info: bool = False,
    ) -> bool:
        """Check if the path exists.

        Args:
            path (str): path

            parent (Union[PFGeneral, Folder, str], optional): Parent folder where search is started. Defaults to None (i.e. 'self._obj').

            return_info (bool, optional): information about where the path is
            corrupted is returned. Defaults to False.

        Raises:
            powfacpy.PFPathInputError: If path is invalid.

        Returns:
            bool: True if path exists
        """

        parent = (
            self._obj
            if not parent
            else self._handle_single_pf_object_or_path_input(parent)
        )

        splitted_path = path.split("\\")
        if path[0] == "\\" or not splitted_path:
            raise PFPathInputError(path)
        existing_path = ""
        child = parent
        for child_name in splitted_path:
            child = child.GetContents(f"{child_name}")
            if child:
                child = child[0]
                existing_path = f"{existing_path}\\{child.loc_name}"
            else:
                if not return_info:
                    return False
                else:
                    parent_path = parent.GetFullName()
                    parent_path = strman.remove_class_names(parent_path)
                    existing_path = f"{parent_path}{existing_path}"
                    non_existent_child_name = child_name
                    return False, existing_path, non_existent_child_name
        return True

    @cached_property
    def attributes(self) -> "Attributes":
        """Helper to get and set attributes of objects (see `Attributes`)."""
        from powfacpy.base.attributes import Attributes

        return Attributes(self)

    @cached_property
    def objects(self) -> "ObjectOperations":
        """Helper to copy, move and delete objects (see `ObjectOperations`)."""
        from powfacpy.base.object_operations import ObjectOperations

        return ObjectOperations(self)

    @cached_property
    def paths(self) -> "Paths":
        """Helper to build object paths relative to this folder / the project / the user."""
        from powfacpy.base.paths import Paths

        return Paths(self)

    def get_path_of_object(self, obj: Union[PFGeneral, Folder]) -> str:
        """Get path relative to 'self._obj' without class names. See `self.paths.of`."""
        return self.paths.of(obj)

    def get_path_of_obj_with_class_names(
        self, obj: Union[PFGeneral, Folder, str]
    ) -> str:
        """Get path relative to 'self._obj' including class names. See `self.paths.of`."""
        return self.paths.of(obj, with_class_names=True)

    def get_full_path_of_object(self, obj: Union[PFGeneral, Folder]) -> str:
        """Get full path in PF database without class names. See `self.paths.absolute`."""
        return self.paths.absolute(obj)

    def get_full_path_of_object_with_class_names(
        self, obj: Union[PFGeneral, Folder, str]
    ) -> str:
        """Get path in PF database including class names. See `self.paths.absolute`."""
        return self.paths.absolute(obj, with_class_names=True)

    def get_path_of_object_in_active_project(
        self, obj: Union[PFGeneral, Folder, str]
    ) -> str:
        """Get path relative to active project without class names. See `self.paths.in_active_project`."""
        return self.paths.in_active_project(obj)

    def get_path_of_object_in_active_project_with_class_names(
        self, obj: Union[PFGeneral, Folder, str]
    ) -> str:
        """Get path relative to active project including class names. See `self.paths.in_active_project`."""
        return self.paths.in_active_project(obj, with_class_names=True)

    def get_path_of_object_in_current_user(
        self, obj: Union[PFGeneral, Folder, str]
    ) -> str:
        """Get path relative to current (active) user without class names. See `self.paths.in_current_user`."""
        return self.paths.in_current_user(obj)

    def get_path_of_object_in_current_user_with_class_names(
        self, obj: Union[PFGeneral, Folder, str]
    ) -> str:
        """Get path relative to current (active) user including class names. See `self.paths.in_current_user`."""
        return self.paths.in_current_user(obj, with_class_names=True)

    def _replace_special_PF_characters_in_path_string(self, path: str) -> str:
        """Replace '$(ExtDataDir)' / '$(WorkspaceDir)' / '$(InstallationDir)'. See `self.paths.expand_special_characters`."""
        return self.paths.expand_special_characters(path)

    def get_path_between_objects(
        self,
        obj_high: Union[PFGeneral, Folder, str],
        obj_low: Union[PFGeneral, Folder, str],
    ) -> str:
        """Get path between two objects in the PF database. See `self.paths.between`."""
        return self.paths.between(obj_high, obj_low)

    @staticmethod
    def get_loc_name_with_class(
        objects: Union[PFGeneral, list[PFGeneral]],
    ) -> Union[str, list[str]]:
        """Get local name (loc_name) including class.

        Args:
            objects (Union[PFGeneral, list[PFGeneral]]): PF objects(s)

        Returns:
            Union[str, list[str]]: local name(s)
        """
        is_list = True
        if type(objects) is not list:
            objects = [
                objects,
            ]
            is_list = False

        loc_name_with_class = []
        for powerfactory_object in objects:
            loc_name_with_class.append(
                powerfactory_object.loc_name + "." + powerfactory_object.GetClassName()
            )

        if not is_list:
            loc_name_with_class = loc_name_with_class[0]
        return loc_name_with_class

    #####################
    # Other
    #####################
    def is_pf_class(self, class_name: str) -> bool:
        """Checks if class_name is a valid PF class (using the class ID)."""
        return self.__class__.app.GetClassId(class_name) != 0

    def is_container(self, obj: Union[PFGeneral, Folder, str]) -> bool:
        """Checks whether a PF object is a container. It is assumed
        that an object is a container if it has the attribute 'contents'.
        """
        obj = self._handle_single_pf_object_or_path_input(obj)
        return obj.HasAttribute("contents")

    def get_active_project(self) -> IntPrj:
        """Get currently active project. Throw an error if no project is active."""
        active_project = self.__class__.app.GetActiveProject()
        if active_project:
            return active_project
        else:
            raise PFNotActiveError("a project")

    def get_current_user(self):
        return self.__class__.app.GetCurrentUser()
