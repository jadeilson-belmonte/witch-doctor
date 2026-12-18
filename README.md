<img src="https://github.com/CenturyBoys/witch-doctor/blob/main/doc/logo.png" alt="drawing" style="width:400px;display: block;  margin-left: auto;margin-right: auto;"/>
By: CenturyBoys

# Witch-doctor

**A simple dependency injection library for Python**

## Register 

**Witch Doctor** provides a structured method to register interfaces, implementations, injection types, constructor arguments, and container scopes.

* The interface can be an `ABC` subclass or a `typing.Protocol`.
* For ABCs it validates the inheritance relationship between the interface and implementation. For Protocols the implementation can inherit from it or satisfy it structurally (all protocol methods present); `@runtime_checkable` is not required. If there’s a mismatch, a `TypeError` is raised.
* The injection type is also validated and must be `SINGLETON`, `FACTORY` or `SCOPED`.

  * `SINGLETON` returns the same instance on every injection.
  * `FACTORY` creates a new instance for each injection.
  * `SCOPED` returns the same instance within a [scope](#scoped) and closes it when the scope ends.
    An invalid type will raise a `TypeError`.
* The implementation (`class_ref`) can be a class, a [factory function](#factory-function) or a [lazy registration](#lazy-registration) (`lambda: Name`).
* If no arguments are provided, the constructor will be called without parameters.
* The `container_name` allows you to isolate dependency registrations by scope, enabling multi-context injection.


```python
class WitchDoctor:
    @classmethod
    def register(
        cls,
        interface: Type[Any],
        class_ref: Union[Type[Any], Callable[..., Any]],
        injection_type: InjectionType,
        args: List[any] = None,
        container: str = DEFAULT,
        teardown: Optional[Callable[[Any], Any]] = None,
    ):
        """
        WitchDoctor.register will check inherit of the interface and class_ref.
        Will raise a TypeError on validation error\n
        :param interface: Interface that inherits from ABC or is a typing.Protocol
        :param class_ref: A implementation of the interface: a class, a factory function or `lambda: Name`
        :param injection_type: The injection type that must be used for this register. Allowed Factory or Singleton
        :param args: List of args tha will be used to instantiate the class object
        :param container: Container name where the reference will be saved.
        :param teardown: Cleanup callable `(instance) -> None | Awaitable` run when a SCOPED instance's scope ends
        """
        pass
```

### Factory function

Register a function when the object needs to be built in a specific way (a configured HTTP client, a provider URL, ...). The function's **return annotation** replaces the inheritance check: it must be the interface or one of its implementations, and a `TypeError` is raised when it is missing or does not match. The function is called with `args` and can use `@WitchDoctor.injection` to receive its own dependencies. `SINGLETON` calls it once.

```python
@WitchDoctor.injection
def build_pod_gateway(base_url: str, cache: ICache) -> IDecisionGateway:
    return PodDecisionGateway(HttpClient(base_url=base_url), cache)


container(IDecisionGateway, build_pod_gateway, InjectionType.FACTORY, args=[SETTINGS.pod.url])
```

### Lazy registration

Registering a class requires importing it, and importing it loads everything its module imports. On environments where startup time matters (e.g. AWS Lambda cold starts) the registration can defer the import to the first resolution:

```python
from typing import TYPE_CHECKING

from .application.download_ccb.interface import DownloadCcbHandlerInterface

if TYPE_CHECKING:
    from .application.download_ccb.handler import DownloadCcbHandler

container(DownloadCcbHandlerInterface, lambda: DownloadCcbHandler, InjectionType.FACTORY)
```

* The implementation is exactly `lambda: Name`. Witch Doctor reads the lambda bytecode and, in the source of the same module, the `from ... import Name` statement (absolute or relative, aliases allowed). Since it sits under `if TYPE_CHECKING:`, IDEs, refactorings and type checkers still follow the real path, but nothing is imported at registration.
* On the first `resolve` or injection the statement is imported, the class is validated against the interface and cached. Every container the registration was loaded into shares that cache.
* A wrong path raises an `ImportError` pointing to the statement, e.g. ``container.py:7: `from .handlr import DownloadCcbHandler` failed: No module named ...``. A name without a matching `from ... import` raises a `TypeError` at registration.
* If `Name` is imported at runtime, `lambda: Name` is a regular (eager) registration. Any other lambda, such as `lambda: Name()`, is treated as a factory function, and a lambda cannot annotate its return type.
* The module source must be available at runtime (`inspect.getsource`). Because errors move from registration to the first resolution, keep a test that preloads the container (see below).

#### Preload

`WitchDoctor.preload(container_name=CURRENT)` imports and validates every lazy registration of a container, without instantiating anything: no constructor, no factory function and no singleton runs. Afterwards, resolutions no longer pay the import.

```python
import os

WitchDoctor.load_container()

# e.g. AWS Lambda SnapStart: import everything before the snapshot,
# but create no object (clients, sessions) that would be frozen in it.
if os.environ.get("AWS_LAMBDA_INITIALIZATION_TYPE") == "snap-start":
    WitchDoctor.preload()
```

It raises the same errors as the first resolution would, so a test can check every lazy registration without building real objects:

```python
def test_every_lazy_registration_imports_and_implements_its_interface():
    init_container()
    WitchDoctor.preload()
```

### Scoped

A `SCOPED` registration has one instance per scope, like ASP.NET Core's scoped services: a database session per request, an HTTP client per message. When the scope ends, every instance created in it is closed in reverse creation order: the `teardown` callable when given, otherwise `__aexit__` / `__exit__`. The exception that ended the scope, if any, is passed to them.

```python
def open_session() -> AsyncSession:
    return AsyncSessionLocal()


container(ISession, open_session, InjectionType.SCOPED)
container(IRepository, Repository, InjectionType.FACTORY)
```

A scope is opened in two ways:

* **Explicitly**, with `WitchDoctor.scope()` (`with` or `async with`). An explicit scope inside another one is a new, independent sub-scope, which fits a scope per record in a batch:

```python
# ASGI middleware: one scope per request
async with WitchDoctor.scope():
    await self.app(scope, receive, send)

# SQS: one scope per record
for record in event["Records"]:
    async with WitchDoctor.scope():
        await process_record(record)
```

* **Implicitly**, by the outermost call of a function decorated with `@WitchDoctor.injection` (sync, async, generator or async generator). Nested decorated calls, and decorated calls inside an explicit scope, reuse the active scope. Constructors (`__init__`) never open a scope.

```python
@WitchDoctor.injection
async def handle(event: dict, use_case: ICreateProposal) -> None:
    await use_case.execute(event)   # the session is closed when handle returns
```

Rules:

* Resolving a `SCOPED` dependency without an active scope raises a `RuntimeError`.
* A `SINGLETON` cannot depend on a `SCOPED` one (a captive dependency, which would keep the first scope's instance forever): it raises a `RuntimeError` while the singleton is built. Register it as `FACTORY` or `SCOPED`.
* Async resources (`__aexit__` or an async `teardown`) need an async scope; closing them in a sync scope raises a `RuntimeError`.
* The scope lives in a `ContextVar`: concurrent requests in the same process never share it, and tasks created inside a scope (e.g. `asyncio.gather`) share the parent's.
* An implicit scope ends when the decorated call returns. An instance that outlives it (returned, or kept by an object created inside it) holds a closed resource, so open the scope where the unit of work starts and ends, such as the request or the message.

## Container

You can register your injections using containers. The method `contianer` will provide a container register with the same signature as teh register without the container param. To use the created container you need to load it using `load_container`.
The base work load will set all registers in the DEFAULT group

```python
from abc import ABC, abstractmethod

from witch_doctor import WitchDoctor, InjectionType

class IStubFromABCClass(ABC):
    @abstractmethod
    def sum(self, a: int, b: int):
        pass
    
class StubFromABCClass(IStubFromABCClass):
    def sum(self, a: int, b: int):
        return a + b

container = WitchDoctor.container("prod")
WitchDoctor.register(IStubFromABCClass, StubFromABCClass, InjectionType.SINGLETON)   
WitchDoctor.load_container("prod")

```
## Injection 

Witch Doctor can be used as decorator. The function signature will ber check and if some values was not provide Witch Doctor will search on the registered interfaces to inject the dependencies.

```python
class WitchDoctor:
    @classmethod
    def injection(cls, function: Callable):
        """
        WitchDoctor.injection is a function decorator that will match the
        function params signature and inject the  dependencies.
        Will raise AttributeError is some args was pass throw\n

        :type function: Callable
        """
        pass
```

### Relative imports and string annotations

Annotations that are strings are resolved too: modules with `from __future__ import annotations`, quoted annotations, forward references and interfaces imported only for the type checker (common with relative imports to avoid circular imports).

```python
# app/services.py
from __future__ import annotations

from typing import TYPE_CHECKING

from witch_doctor import WitchDoctor

if TYPE_CHECKING:
    from .interfaces import IRepo


@WitchDoctor.injection
def handler(repo: IRepo):  # annotation is the string "IRepo"
    return repo.get()
```

The annotation is evaluated on the first call using the module globals. When it can not be evaluated (e.g. `TYPE_CHECKING` imports) it is matched by name against the registered interfaces: `"IRepo"`, `"interfaces.IRepo"` and `"app.interfaces.IRepo"` all match `app.interfaces.IRepo`. If a name matches more than one registered interface a `TypeError` is raised; use a more qualified name (`interfaces.IRepo`) to disambiguate.

The same fallback covers an interface module loaded twice through different import paths (e.g. `app.interfaces` and `src.app.interfaces`), and `resolve` also accepts the interface name: `WitchDoctor.resolve("IRepo")`.

## Usage example

```python
from abc import ABC, abstractmethod

from witch_doctor import WitchDoctor, InjectionType


# Abstract class
class IStubFromABCClass(ABC):
    @abstractmethod
    def sum(self, a: int, b: int):
        pass

    
# Implementation
class StubFromABCClass(IStubFromABCClass):
    def __init__(self, a: int):
        self.a = a

    def sum(self, a: int, b: int):
        return a + b + self.a

# Usage
@WitchDoctor.injection
def func_t(a: int, b: int, c: IStubFromABCClass):
    return c.sum(a, b)

# Containers
container = WitchDoctor.container()
container(IStubFromABCClass, StubFromABCClass, InjectionType.FACTORY, args=[10])

container = WitchDoctor.container("prod")
container(IStubFromABCClass, StubFromABCClass, InjectionType.SINGLETON, args=[20])

# Loading and using
WitchDoctor.load_container()

result_a1 = func_t(a=1, b=2)
result_a2 = func_t(a=2, b=2)

assert result_a1 == 13
assert result_a2 == 14

WitchDoctor.load_container("prod")

result_a1 = func_t(a=1, b=2)
result_a2 = func_t(a=2, b=2)

assert result_a1 == 23
assert result_a2 == 24
```


## Resolve 

The `resolve` method is used to retrieve an instance of a class registered in Witch Doctor.
It validates the class signature and searches for the matching implementation based on the registered interfaces. Dependencies are automatically injected.

Type checkers see the result as an instance of the interface (`resolve(IRepo)` is an `IRepo`), including `Protocol` and `ABC` interfaces. Resolving by name (`resolve("IRepo")`) returns `Any`.

```python
class WitchDoctor:
    @classmethod
    def resolve(cls, interface: Callable[..., T], container_name: str = CURRENT) -> T:
        """
        WitchDoctor.resolve will return an instance of the registered class_ref interface.
        Will raise a TypeError if interface is not registered\n
        :param interface: A implementation of the interface
        :param container_name: You can specify the container name to be used by the resolve method
        """
        pass
```

## Usage example

```python
from abc import ABC, abstractmethod

from witch_doctor import WitchDoctor, InjectionType


# Abstract class
class IStubFromABCClass(ABC):
    @abstractmethod
    def sum(self, a: int, b: int):
        pass

    
# Implementation
class StubFromABCClass(IStubFromABCClass):
    def __init__(self, a: int):
        self.a = a

    def sum(self, a: int, b: int):
        return a + b + self.a

# Usage
@WitchDoctor.injection
def func_t(a: int, b: int, c: IStubFromABCClass):
    return c.sum(a, b)

# Containers
container = WitchDoctor.container()
container(IStubFromABCClass, StubFromABCClass, InjectionType.FACTORY, args=[10])

# Loading and using
WitchDoctor.load_container()

result_a1 = WitchDoctor.resolve(IStubFromABCClass)
result_a2 = WitchDoctor.resolve(IStubFromABCClass)


```