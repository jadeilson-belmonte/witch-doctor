"""
Witch Doctor a simple dependencies injection
"""

import functools
import inspect
import sys
import typing
from abc import ABC
from enum import IntEnum
from typing import Any, Callable, List, Optional, Protocol, Type, TypeVar

DEFAULT = "_default"
CURRENT = "_current"

_POSITIONAL_KINDS = (
    inspect.Parameter.POSITIONAL_ONLY,
    inspect.Parameter.POSITIONAL_OR_KEYWORD,
)
_VARIADIC_KINDS = (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
# Position of keyword-only params: never reached by positional args.
_KEYWORD_ONLY = sys.maxsize


class InjectionType(IntEnum):
    """
    Available injections types
    """

    SINGLETON = 1
    FACTORY = 0


T = TypeVar("T")


def _is_protocol(interface: object) -> bool:
    """Whether `interface` is a user-defined `typing.Protocol` class."""
    return (
        inspect.isclass(interface)
        and interface is not Protocol
        and bool(getattr(interface, "_is_protocol", False))
    )


def _protocol_methods(interface: Type[object]) -> List[str]:
    """
    Names of the callable members a class must expose to satisfy the protocol.

    Annotation-only members (e.g. `name: str`) are ignored because they are
    usually instance attributes, which cannot be verified on the class object.
    """
    if hasattr(interface, "__protocol_attrs__"):  # Python >= 3.12
        attrs = interface.__protocol_attrs__
    else:
        attrs = typing._get_protocol_attrs(interface)  # pylint: disable=W0212
    methods = []
    for name in attrs:
        for base in interface.__mro__:
            if name in vars(base):
                value = vars(base)[name]
                if callable(value) or isinstance(
                    value, (staticmethod, classmethod, property)
                ):
                    methods.append(name)
                break
    return methods


def _is_interface(obj: object) -> bool:
    """Whether `obj` can be registered as an interface (ABC or Protocol)."""
    try:
        return inspect.isclass(obj) and (issubclass(obj, ABC) or _is_protocol(obj))
    except TypeError:
        return False


def _signature(function: Callable) -> inspect.Signature:
    """
    Function signature without failing on names that only exist for the type
    checker (`if TYPE_CHECKING:` imports). On Python >= 3.14 annotations are
    lazily evaluated, so those names are kept as `ForwardRef` instead of
    raising `NameError`.
    """
    try:
        import annotationlib  # noqa: PLC0415  # pylint: disable=C0415

        return inspect.signature(  # pylint: disable=E1123
            function, annotation_format=annotationlib.Format.FORWARDREF
        )
    except ImportError:
        return inspect.signature(function)


def _evaluate_annotation(annotation: object, function: Callable) -> object:
    """
    Turns string annotations (`from __future__ import annotations`, quoted
    annotations, `ForwardRef`) into the real object using the function module
    globals. Names that cannot be evaluated are returned as dotted strings, to be
    matched by name against the registered interfaces.
    """
    if isinstance(annotation, typing.ForwardRef):
        annotation = annotation.__forward_arg__
    if not isinstance(annotation, str):
        return annotation
    globalns = getattr(inspect.unwrap(function), "__globals__", {})
    try:
        return eval(annotation, globalns)  # pylint: disable=W0123
    except (NameError, AttributeError, SyntaxError, TypeError):
        return annotation


def _is_dotted_suffix(path: str, suffix: str) -> bool:
    return path == suffix or path.endswith(f".{suffix}")


def _same_interface(interface: Type[object], annotation: object) -> bool:
    """
    Name based match used when the identity lookup fails:

    - string annotation: `"IRepo"`, `"interfaces.IRepo"` or the full dotted path
      matches `pkg.interfaces.IRepo`;
    - class annotation: same `__qualname__` and one module path is a suffix of the
      other, which covers the same module loaded twice through different import
      paths (e.g. `app.interfaces` and `src.app.interfaces`).
    """
    if isinstance(annotation, str):
        return _is_dotted_suffix(
            f"{interface.__module__}.{interface.__qualname__}", annotation
        )
    if getattr(annotation, "__qualname__", None) != interface.__qualname__:
        return False
    module = getattr(annotation, "__module__", "")
    return _is_dotted_suffix(module, interface.__module__) or _is_dotted_suffix(
        interface.__module__, module
    )


def _implements(class_ref: object, interface: Type[object]) -> bool:
    """
    Nominal check (inheritance) for ABCs and structural check for Protocols.

    Protocols are checked here instead of through `issubclass` because that
    raises `TypeError` for protocols that are not `@runtime_checkable` or that
    declare data members.
    """
    if not inspect.isclass(class_ref):
        return False
    if interface in class_ref.__mro__:
        return True
    if _is_protocol(interface):
        return all(hasattr(class_ref, name) for name in _protocol_methods(interface))
    return issubclass(class_ref, interface)


class WitchDoctor:
    """
    WitchDoctor provides a register to sign interfaces em types and a
    decorator to inject the dependencies
    """

    _injection_map = {CURRENT: {}, DEFAULT: {}}
    _singletons = {}
    _signatures = {}

    @classmethod
    def _reset(cls):
        """Reset all internal state for test isolation."""
        cls._injection_map = {CURRENT: {}, DEFAULT: {}}
        cls._singletons = {}

    @classmethod
    def container(cls, name: str = DEFAULT):
        """
        Returns a wrapper function to register dependencies in a specific container scope.

        If the container does not exist, it will be created automatically. The returned
        function can be used to register an interface, its implementation, injection type,
        and optional constructor arguments.

        :param name: The name of the container scope. Defaults to the global DEFAULT container.
        :return: A function that registers an interface with its implementation and injection settings.
        """
        if cls._injection_map.get(name) is None:
            cls._injection_map.update({name: {}})

        def drugstore(
            interface: Type[object],
            class_ref: Type[object],
            injection_type: InjectionType,
            args: List[Any] = None,
        ):
            cls.register(
                interface=interface,
                class_ref=class_ref,
                injection_type=injection_type,
                args=args,
                container=name,
            )

        return drugstore

    @classmethod
    def load_container(cls, name: str = DEFAULT):
        """
        Loads a previously defined container scope into the current context.

        This method sets the current container by copying the contents of the specified
        container into the `CURRENT` container. It allows dynamic switching between
        different dependency scopes.

        Raises a ValueError if the specified container has not been created.

        :param name: The name of the container to load into the current scope.
                     Defaults to the global DEFAULT container.
        :return: None
        """
        if name not in cls._injection_map:
            raise ValueError(f"Container {name} not created. Go back and fix it!")
        cls._injection_map[CURRENT].update(cls._injection_map[name])

    @classmethod
    def injection(cls, function: T) -> T:
        """
        Decorator that automatically injects dependencies based on the function's parameter annotations.

        WitchDoctor will inspect the function signature, match parameter types with registered
        dependencies in the current container, and inject the appropriate instances at runtime.

        Parameters already passed in the call (positionally or by name) will not be overwritten.

        :param function: The target function to decorate. Parameters must use type annotations.
        :return: The wrapped function with automatic dependency injection.
        """

        params_signature = []
        for index, (param_name, signature) in enumerate(
            _signature(function).parameters.items()
        ):
            if signature.kind in _VARIADIC_KINDS:
                continue
            position = index if signature.kind in _POSITIONAL_KINDS else _KEYWORD_ONLY
            params_signature.append((param_name, signature.annotation, position))
        cls._signatures[function] = tuple(params_signature)
        pending = True

        @functools.wraps(function)
        def medicine(*args, **kwargs):
            nonlocal pending
            if pending:
                # Evaluated on the first call, when forward references and
                # relative imports of the decorated module are already resolved.
                cls._signatures[function] = cls.__injectable_params(function)
                pending = False
            for param, param_type, position in cls._signatures[function]:
                # Already provided by the caller, positionally or by name.
                if position < len(args) or param in kwargs:
                    continue
                if class_metadata := cls.__lookup(CURRENT, param_type):
                    instance = cls.__resolve_instance(
                        class_ref=class_metadata["cls"],
                        args=class_metadata["args"],
                        injection_type=class_metadata["injection_type"],
                        container_name=CURRENT,
                    )
                    kwargs.update({param: instance})
            return function(*args, **kwargs)

        return medicine

    @classmethod
    def resolve(cls, interface: T, container_name: str = CURRENT) -> Type[T]:
        """
        Returns an instance of the class registered for the given interface.
        Raises a TypeError if the interface is not registered.

        :param interface: The interface to resolve an implementation for. It can also
                          be its name (`"IRepo"`, `"interfaces.IRepo"` or the full dotted
                          path), useful when the interface is only imported under
                          `TYPE_CHECKING`.
        :param container_name: (Optional) The name of the container scope to use.
                               Defaults to the current active container.
        :return: An instance of the implementation bound to the given interface.
        """
        if container_name not in cls._injection_map:
            raise TypeError("Container not registered")
        if class_metadata := cls.__lookup(container_name, interface):
            return cls.__resolve_instance(
                class_ref=class_metadata["cls"],
                args=class_metadata["args"],
                injection_type=class_metadata["injection_type"],
                container_name=container_name,
            )
        raise TypeError(f"Interface was not registered on {container_name} container")

    @classmethod
    def __injectable_params(cls, function: Callable) -> tuple:
        """
        Keeps only the params whose annotation may be a registered interface,
        with string annotations evaluated whenever possible.
        """
        params = []
        for param, raw_annotation, position in cls._signatures[function]:
            annotation = _evaluate_annotation(raw_annotation, function)
            if isinstance(annotation, str) or _is_interface(annotation):
                params.append((param, annotation, position))
        return tuple(params)

    @classmethod
    def __lookup(cls, container_name: str, interface: object) -> Optional[dict]:
        """
        Finds the registered metadata for `interface`, by identity first and by
        name as a fallback (see `_same_interface`). Raises a `TypeError` if the
        name matches more than one registered interface.
        """
        registry = cls._injection_map[container_name]
        try:
            if class_metadata := registry.get(interface):
                return class_metadata
        except TypeError:  # unhashable annotation
            return None
        if not (isinstance(interface, str) or inspect.isclass(interface)):
            return None
        matches = [
            registered
            for registered in registry
            if _same_interface(registered, interface)
        ]
        if len(matches) > 1:
            names = ", ".join(
                f"{match.__module__}.{match.__qualname__}" for match in matches
            )
            raise TypeError(f"Ambiguous interface {interface!r}, matches: {names}")
        return registry[matches[0]] if matches else None

    @classmethod
    def __resolve_instance(
        cls,
        class_ref: T,
        args: list,
        injection_type: InjectionType,
        container_name: str,
    ) -> Type[T]:
        if injection_type:
            key = (container_name, class_ref)
            if cls._singletons.get(key) is None:
                cls._singletons[key] = class_ref(*args)
            return cls._singletons[key]
        return class_ref(*args)

    @classmethod
    def register(  # pylint: disable=R0913
        cls,
        interface: Type[object],
        class_ref: Type[object],
        injection_type: InjectionType,
        args: List[Any] = None,
        container: str = DEFAULT,
    ):
        """
        Registers a class implementation for a given interface in the specified container.

        This method validates that the provided interface inherits from `ABC` or is a
        `typing.Protocol`, and that the implementation class (`class_ref`) implements it:
        by inheritance for ABCs, and either by inheritance or structurally (all protocol
        methods present) for Protocols. The protocol does not need `@runtime_checkable`.
        It also checks that the `injection_type` is valid (either Factory or Singleton).
        If validation fails, a `TypeError` is raised.

        :param interface: An abstract base class (inherits from `ABC`) or a `typing.Protocol` class.
        :param class_ref: The concrete class that implements the given interface.
        :param injection_type: The injection behavior to use. Must be one of `InjectionType.FACTORY` or `InjectionType.SINGLETON`.
        :param args: Optional list of arguments to pass to the class constructor during instantiation.
        :param container: The name of the container scope where the implementation will be registered. Defaults to the global container.
        :return: The WitchDoctor class itself, to allow chaining.
        """
        if not _is_interface(interface):
            raise TypeError("Interface must inherit from ABC or be a Protocol")
        if not _implements(class_ref, interface):
            raise TypeError(f"Class reference not implements {interface.__name__}")
        if not isinstance(injection_type, InjectionType):
            raise TypeError("Invalid injection_type, must be one of InjectionType")
        if args is None:
            args = []
        cls._injection_map[container].update(
            {
                interface: {
                    "cls": class_ref,
                    "args": args,
                    "injection_type": injection_type,
                }
            }
        )
        return cls

    @classmethod
    def clear_container(cls, name: str):
        """
        Clears all singleton instances for a specific container.
        Useful for multi-tenant scenarios where you need to unload a tenant.

        :param name: The name of the container to clear singletons for.
        """
        keys_to_remove = [key for key in cls._singletons if key[0] == name]
        for key in keys_to_remove:
            del cls._singletons[key]
