"""
Witch Doctor a simple dependencies injection
"""

import ast
import contextlib
import contextvars
import dis
import functools
import importlib
import inspect
import sys
import typing
from abc import ABC
from enum import IntEnum
from typing import (
    Any,
    Callable,
    List,
    Optional,
    Protocol,
    Tuple,
    Type,
    TypeVar,
    Union,
    overload,
)

DEFAULT = "_default"
CURRENT = "_current"

_POSITIONAL_KINDS = (
    inspect.Parameter.POSITIONAL_ONLY,
    inspect.Parameter.POSITIONAL_OR_KEYWORD,
)
_VARIADIC_KINDS = (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
# Position of keyword-only params: never reached by positional args.
_KEYWORD_ONLY = sys.maxsize
# Opcodes that carry no meaning when reading the body of a `lambda: Name`.
_IGNORED_OPCODES = frozenset({"RESUME", "CACHE", "NOP", "EXTENDED_ARG"})

_scope_var: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar(
    "witch_doctor_scope", default=None
)
_resolving_var: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "witch_doctor_resolving", default=False
)
_initializing_singleton_var: contextvars.ContextVar[Optional[object]] = (
    contextvars.ContextVar("witch_doctor_initializing_singleton", default=None)
)


class InjectionType(IntEnum):
    """
    Available injections types
    """

    SINGLETON = 1
    FACTORY = 0
    SCOPED = 2


T = TypeVar("T")


def _has_active_context() -> bool:
    """Whether a scope is already open or dependency resolution is in progress."""
    return _scope_var.get() is not None or _resolving_var.get()


def _raise_async_in_sync(instance: Any) -> None:
    raise RuntimeError(
        f"Async resource '{type(instance).__name__}' requires an 'async def' "
        "entrypoint decorated with '@WitchDoctor.injection' or "
        "'async with WitchDoctor.scope():'."
    )


def _call_sync_teardown(teardown: Callable[[Any], Any], instance: Any) -> None:
    result = teardown(instance)
    if inspect.isawaitable(result):
        if inspect.iscoroutine(result):
            result.close()
        _raise_async_in_sync(instance)


async def _call_async_teardown(teardown: Callable[[Any], Any], instance: Any) -> None:
    result = teardown(instance)
    if inspect.isawaitable(result):
        await result


def _close_sync_store(
    store: dict,
    exc_type: Any = None,
    exc_val: Any = None,
    exc_tb: Any = None,
) -> None:
    stack = contextlib.ExitStack()
    for instance, teardown in store.values():
        if teardown is not None:
            stack.callback(_call_sync_teardown, teardown, instance)
        elif getattr(type(instance), "__exit__", None) is not None:
            stack.push(instance)
        elif getattr(type(instance), "__aexit__", None) is not None:
            stack.callback(_raise_async_in_sync, instance)
    stack.__exit__(exc_type, exc_val, exc_tb)


async def _close_async_store(
    store: dict,
    exc_type: Any = None,
    exc_val: Any = None,
    exc_tb: Any = None,
) -> None:
    stack = contextlib.AsyncExitStack()
    for instance, teardown in store.values():
        if teardown is not None:
            stack.push_async_callback(_call_async_teardown, teardown, instance)
        elif getattr(type(instance), "__aexit__", None) is not None:
            stack.push_async_exit(instance)
        elif getattr(type(instance), "__exit__", None) is not None:
            stack.push(instance)
    await stack.__aexit__(exc_type, exc_val, exc_tb)


class _ScopeContext:
    """Context manager supporting both sync (`with`) and async (`async with`) scopes."""

    def __init__(self) -> None:
        self._store: dict = {}
        self._token: Optional[contextvars.Token] = None

    def __enter__(self) -> "_ScopeContext":
        self._token = _scope_var.set(self._store)
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        try:
            if self._store:
                _close_sync_store(self._store, exc_type, exc_val, exc_tb)
        finally:
            self._store.clear()
            if self._token is not None:
                _scope_var.reset(self._token)

    async def __aenter__(self) -> "_ScopeContext":
        self._token = _scope_var.set(self._store)
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        try:
            if self._store:
                await _close_async_store(self._store, exc_type, exc_val, exc_tb)
        finally:
            self._store.clear()
            if self._token is not None:
                _scope_var.reset(self._token)


def _build_wrapper(function: Any, populate: Callable[[tuple, dict], None]) -> Any:
    """
    Wraps `function` so the outermost non-constructor call opens and closes a
    `_ScopeContext` matching its execution model (sync, async, or generator),
    while nested calls reuse the active scope.
    """
    if function.__name__ in ("__init__", "__new__"):

        @functools.wraps(function)
        def constructor_medicine(*args, **kwargs):
            populate(args, kwargs)
            return function(*args, **kwargs)

        return constructor_medicine

    if inspect.iscoroutinefunction(function):

        @functools.wraps(function)
        async def async_medicine(*args, **kwargs):
            if _has_active_context():
                populate(args, kwargs)
                return await function(*args, **kwargs)
            async with _ScopeContext():
                populate(args, kwargs)
                return await function(*args, **kwargs)

        return async_medicine

    if inspect.isasyncgenfunction(function):

        @functools.wraps(function)
        async def async_gen_medicine(*args, **kwargs):
            if _has_active_context():
                populate(args, kwargs)
                async for item in function(*args, **kwargs):
                    yield item
                return
            async with _ScopeContext():
                populate(args, kwargs)
                async for item in function(*args, **kwargs):
                    yield item

        return async_gen_medicine

    if inspect.isgeneratorfunction(function):

        @functools.wraps(function)
        def gen_medicine(*args, **kwargs):
            if _has_active_context():
                populate(args, kwargs)
                return (yield from function(*args, **kwargs))
            with _ScopeContext():
                populate(args, kwargs)
                return (yield from function(*args, **kwargs))

        return gen_medicine

    @functools.wraps(function)
    def medicine(*args, **kwargs):
        if _has_active_context():
            populate(args, kwargs)
            return function(*args, **kwargs)
        with _ScopeContext():
            populate(args, kwargs)
            return function(*args, **kwargs)

    return medicine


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


def _return_type(factory: Callable) -> object:
    """Evaluated return annotation of `factory`, or `None` when it has none."""
    annotation = _signature(factory).return_annotation
    if annotation is inspect.Signature.empty:
        return None
    return _evaluate_annotation(annotation, factory)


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


def _validate_implementation(class_ref: object, interface: Type[object]):
    """
    Raises a `TypeError` unless `class_ref` implements `interface`. A class is
    checked directly; a factory function is checked through its return
    annotation, which can be the interface itself or one of its implementations.
    """
    if inspect.isclass(class_ref):
        implements = _implements(class_ref, interface)
    elif callable(class_ref):
        return_type = _return_type(class_ref)
        if return_type is None:
            name = getattr(class_ref, "__qualname__", repr(class_ref))
            hint = ""
            if getattr(class_ref, "__name__", None) == "<lambda>":
                hint = " (a lambda only registers lazily as `lambda: Name`)"
            raise TypeError(f"Factory {name} must annotate its return type{hint}")
        if isinstance(return_type, str):
            implements = _same_interface(interface, return_type)
        else:
            implements = _implements(return_type, interface)
    else:
        implements = False
    if not implements:
        raise TypeError(f"Class reference not implements {interface.__name__}")


def _lazy_name(class_ref: object) -> Optional[str]:
    """
    The global name returned by `class_ref` when it is exactly `lambda: Name`,
    or `None` for anything else (classes, factory functions and lambdas that do
    more than read one name, e.g. `lambda: Name()`).
    """
    if not inspect.isfunction(class_ref) or class_ref.__name__ != "<lambda>":
        return None
    code = class_ref.__code__
    if (
        code.co_argcount
        or code.co_kwonlyargcount
        or code.co_flags & (inspect.CO_VARARGS | inspect.CO_VARKEYWORDS)
    ):
        return None
    instructions = [
        instruction
        for instruction in dis.get_instructions(class_ref)
        if instruction.opname not in _IGNORED_OPCODES
    ]
    if (
        len(instructions) == 2  # noqa: PLR2004
        and instructions[0].opname == "LOAD_GLOBAL"
        and instructions[1].opname == "RETURN_VALUE"
    ):
        return instructions[0].argval
    return None


@functools.lru_cache(maxsize=None)
def _from_imports(source: str) -> dict:
    """
    `from ... import` statements of a module source, by the name they bind:
    `{name: {(module, level, attribute): lineno}}`. Cached so a module with many
    lazy registrations is parsed once.
    """
    imports: dict = {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.ImportFrom):
            continue
        for alias in node.names:
            statements = imports.setdefault(alias.asname or alias.name, {})
            statements.setdefault((node.module, node.level, alias.name), node.lineno)
    return imports


class _LazyImport:
    """
    Where a lazily registered implementation comes from: the
    `from <module> import <attribute>` statement that binds the name read by the
    `lambda: Name` loader. The import only runs on `load`.
    """

    __slots__ = ("attribute", "filename", "level", "lineno", "module", "package")

    def __init__(  # pylint: disable=R0913
        self,
        module: Optional[str],
        level: int,
        attribute: str,
        package: Optional[str],
        filename: str,
        lineno: int,
    ):
        self.module = module
        self.level = level
        self.attribute = attribute
        self.package = package
        self.filename = filename
        self.lineno = lineno

    @classmethod
    def from_loader(cls, loader: Callable, name: str) -> "_LazyImport":
        """
        Finds, in the source of the module where `loader` was defined, the
        `from ... import` statement that binds `name`. Usually it sits under
        `if TYPE_CHECKING:`, so IDEs and type checkers still follow the path
        while nothing is imported at runtime. Raises a `TypeError` when the
        statement cannot be found.
        """
        module_name = str(loader.__globals__.get("__name__"))
        module = sys.modules.get(module_name)
        try:
            if module is None:
                raise TypeError(f"module {module_name!r} is not loaded")
            source = inspect.getsource(module)
        except (OSError, TypeError) as error:
            raise TypeError(
                f"Cannot read the source of {module_name!r} to find where "
                f"{name!r} is imported for the lazy registration"
            ) from error
        filename = inspect.getsourcefile(module) or module_name
        found: dict[Tuple[Optional[str], int, str], int] = _from_imports(source).get(
            name, {}
        )
        if not found:
            raise TypeError(
                f"{filename}: lazy registration of {name!r} needs a "
                f"`from ... import {name}` statement in the same module"
            )
        if len(found) > 1:
            lines = ", ".join(str(lineno) for lineno in found.values())
            raise TypeError(
                f"{filename}: {name!r} is imported from more than one place "
                f"(lines {lines})"
            )
        (import_from, level, attribute), lineno = next(iter(found.items()))
        return cls(
            module=import_from,
            level=level,
            attribute=attribute,
            package=loader.__globals__.get("__package__"),
            filename=filename,
            lineno=lineno,
        )

    def statement(self) -> str:
        return f"from {'.' * self.level}{self.module or ''} import {self.attribute}"

    def load(self) -> object:
        """Runs the import and returns the imported object."""
        try:
            module = importlib.import_module(
                f"{'.' * self.level}{self.module or ''}", self.package
            )
            return getattr(module, self.attribute)
        except (ImportError, AttributeError) as error:
            raise ImportError(
                f"{self.filename}:{self.lineno}: `{self.statement()}` failed: {error}"
            ) from error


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
        _scope_var.set(None)
        _resolving_var.set(False)
        _initializing_singleton_var.set(None)

    @classmethod
    def scope(cls) -> _ScopeContext:
        """
        Opens an isolated scope for `InjectionType.SCOPED` dependencies (`with` or
        `async with`). Useful for direct `WitchDoctor.resolve()` calls in tests/scripts
        or explicit per-item sub-scopes (such as SQS batch loops).
        """
        return _ScopeContext()

    @classmethod
    def container(cls, name: str = DEFAULT):
        """
        Returns a wrapper function to register dependencies in a specific container scope.

        If the container does not exist, it will be created automatically. The returned
        function can be used to register an interface, its implementation, injection type,
        optional constructor arguments, and an optional teardown callback.

        :param name: The name of the container scope. Defaults to the global DEFAULT container.
        :return: A function that registers an interface with its implementation and injection settings.
        """
        if cls._injection_map.get(name) is None:
            cls._injection_map.update({name: {}})

        def drugstore(
            interface: Type[object],
            class_ref: Union[Type[object], Callable[..., object]],
            injection_type: InjectionType,
            args: List[Any] = None,
            teardown: Optional[Callable[[Any], Any]] = None,
        ):
            cls.register(
                interface=interface,
                class_ref=class_ref,
                injection_type=injection_type,
                args=args,
                container=name,
                teardown=teardown,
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

        The outermost non-constructor call decorated with `@WitchDoctor.injection`
        automatically opens an isolated scope for `InjectionType.SCOPED` dependencies
        and closes any context managers (`__exit__` / `__aexit__`) or `teardown`
        callbacks on exit. Nested calls share that active scope.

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

        def _populate_kwargs(args: tuple, kwargs: dict) -> None:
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
                    instance = cls.__resolve_instance(class_metadata, CURRENT)
                    kwargs.update({param: instance})

        return _build_wrapper(function, _populate_kwargs)

    @overload
    @classmethod
    def resolve(
        cls, interface: Callable[..., T], container_name: str = CURRENT
    ) -> T: ...

    @overload
    @classmethod
    def resolve(cls, interface: str, container_name: str = CURRENT) -> Any: ...

    @classmethod
    def resolve(cls, interface: Any, container_name: str = CURRENT) -> Any:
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
            return cls.__resolve_instance(class_metadata, container_name)
        raise TypeError(f"Interface was not registered on {container_name} container")

    @classmethod
    def preload(cls, container_name: str = CURRENT):
        """
        Imports and validates every lazy registration of a container, without
        instantiating anything: no constructor, no factory function and no singleton
        runs. After it, resolutions no longer pay the import.

        Useful to move the imports back to startup when it is cheap there (e.g.
        before an AWS Lambda SnapStart snapshot) and, in tests, to check that every
        lazy registration imports and implements its interface. Raises the same
        errors as the first resolution would: an `ImportError` pointing to the
        import statement, or a `TypeError` for an implementation that does not
        implement its interface. Calling it again does nothing new.

        :param container_name: (Optional) The name of the container scope to use.
                               Defaults to the current active container.
        :return: The WitchDoctor class itself, to allow chaining.
        """
        if container_name not in cls._injection_map:
            raise TypeError("Container not registered")
        for class_metadata in cls._injection_map[container_name].values():
            cls.__load_implementation(class_metadata)
        return cls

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

    @staticmethod
    def __load_implementation(class_metadata: dict) -> Any:
        """
        Returns the registered implementation. A lazy registration is imported and
        validated the first time, then kept: the metadata is shared by every
        container the registration was loaded into.
        """
        class_ref = class_metadata["cls"]
        if class_ref is None:
            class_ref = class_metadata["lazy"].load()
            _validate_implementation(class_ref, class_metadata["interface"])
            class_metadata["cls"] = class_ref
        return class_ref

    @classmethod
    def __resolve_instance(cls, class_metadata: dict, container_name: str) -> Any:
        class_ref = cls.__load_implementation(class_metadata)
        args = class_metadata["args"]
        injection_type = class_metadata["injection_type"]
        resolving_token = _resolving_var.set(True)
        try:
            if injection_type == InjectionType.SINGLETON:
                key = (container_name, class_ref)
                if cls._singletons.get(key) is None:
                    singleton_token = _initializing_singleton_var.set(class_ref)
                    try:
                        cls._singletons[key] = class_ref(*args)
                    finally:
                        _initializing_singleton_var.reset(singleton_token)
                return cls._singletons[key]
            if injection_type == InjectionType.SCOPED:
                return cls.__resolve_scoped(
                    class_ref=class_ref,
                    args=args,
                    container_name=container_name,
                    teardown=class_metadata.get("teardown"),
                )
            return class_ref(*args)
        finally:
            _resolving_var.reset(resolving_token)

    @classmethod
    def __resolve_scoped(
        cls,
        class_ref: Any,
        args: list,
        container_name: str,
        teardown: Optional[Callable[[Any], Any]] = None,
    ) -> Any:
        singleton_owner = _initializing_singleton_var.get()
        if singleton_owner is not None:
            owner_name = getattr(singleton_owner, "__qualname__", repr(singleton_owner))
            target_name = getattr(class_ref, "__qualname__", repr(class_ref))
            raise RuntimeError(
                f"Captive dependency detected: SINGLETON '{owner_name}' cannot inject "
                f"SCOPED '{target_name}' during initialization. "
                f"Register '{owner_name}' as SCOPED or FACTORY."
            )

        scope_store = _scope_var.get()
        if scope_store is None:
            target_name = getattr(class_ref, "__qualname__", repr(class_ref))
            raise RuntimeError(
                f"Cannot resolve SCOPED dependency '{target_name}' without an active scope. "
                "Decorate your entrypoint with @WitchDoctor.injection "
                "or wrap the call with 'with WitchDoctor.scope():'."
            )

        key = (container_name, class_ref)
        if key not in scope_store:
            scope_store[key] = (class_ref(*args), teardown)
        return scope_store[key][0]

    @classmethod
    def register(  # pylint: disable=R0913
        cls,
        interface: Type[object],
        class_ref: Union[Type[object], Callable[..., object]],
        injection_type: InjectionType,
        args: List[Any] = None,
        container: str = DEFAULT,
        teardown: Optional[Callable[[Any], Any]] = None,
    ):
        """
        Registers a class implementation for a given interface in the specified container.

        This method validates that the provided interface inherits from `ABC` or is a
        `typing.Protocol`, and that the implementation class (`class_ref`) implements it:
        by inheritance for ABCs, and either by inheritance or structurally (all protocol
        methods present) for Protocols. The protocol does not need `@runtime_checkable`.
        It also checks that the `injection_type` is valid. If validation fails, a
        `TypeError` is raised.

        `class_ref` can be:

        - a class that implements the interface;
        - a factory function, validated through its return annotation (the interface or
          an implementation). It is called with `args` and may use `@WitchDoctor.injection`;
        - `lambda: Name`, a lazy registration. `Name` comes from a `from ... import Name`
          statement in the same module, usually under `if TYPE_CHECKING:`. The import and
          the validation run on the first resolution, not here. If `Name` is already
          imported at runtime, the registration is a regular one.

        :param interface: An abstract base class (inherits from `ABC`) or a `typing.Protocol` class.
        :param class_ref: The implementation: a class, a factory function or `lambda: Name`.
        :param injection_type: One of `InjectionType.FACTORY`, `InjectionType.SINGLETON`, or `InjectionType.SCOPED`.
        :param args: Optional list of arguments to pass to the class constructor during instantiation.
        :param container: The name of the container scope where the implementation will be registered. Defaults to the global container.
        :param teardown: Optional cleanup callable `(instance) -> None | Awaitable` executed when a `SCOPED` context exits. If omitted, `__aexit__` / `__exit__` is called automatically when present.
        :return: The WitchDoctor class itself, to allow chaining.
        """
        if not _is_interface(interface):
            raise TypeError("Interface must inherit from ABC or be a Protocol")
        lazy = None
        if (name := _lazy_name(class_ref)) is not None:
            loader_globals = getattr(class_ref, "__globals__", {})
            if name in loader_globals:
                # Already imported at runtime: nothing left to defer.
                class_ref = loader_globals[name]
            else:
                lazy = _LazyImport.from_loader(class_ref, name)
        if lazy is None:
            _validate_implementation(class_ref, interface)
        if not isinstance(injection_type, InjectionType):
            raise TypeError("Invalid injection_type, must be one of InjectionType")
        if args is None:
            args = []
        cls._injection_map[container].update(
            {
                interface: {
                    "cls": None if lazy else class_ref,
                    "lazy": lazy,
                    "interface": interface,
                    "args": args,
                    "injection_type": injection_type,
                    "teardown": teardown,
                }
            }
        )
        return cls

    @classmethod
    def clear_container(cls, name: str):
        """
        Clears all singleton and active sync scoped instances for a specific container.
        Useful for multi-tenant scenarios where you need to unload a tenant.

        :param name: The name of the container to clear instances for.
        """
        keys_to_remove = [key for key in cls._singletons if key[0] == name]
        for key in keys_to_remove:
            del cls._singletons[key]

        scope_store = _scope_var.get()
        if scope_store is not None:
            scoped_to_close = {k: v for k, v in scope_store.items() if k[0] == name}
            try:
                if scoped_to_close:
                    _close_sync_store(scoped_to_close)
            finally:
                for key in scoped_to_close:
                    del scope_store[key]
