<img src="https://github.com/CenturyBoys/witch-doctor/blob/main/doc/logo.png" alt="drawing" style="width:400px;display: block;  margin-left: auto;margin-right: auto;"/>
By: CenturyBoys

# Witch-doctor

**A simple dependency injection library for Python**

## Register 

**Witch Doctor** provides a structured method to register interfaces, implementations, injection types, constructor arguments, and container scopes.

* The interface can be an `ABC` subclass or a `typing.Protocol`.
* For ABCs it validates the inheritance relationship between the interface and implementation. For Protocols the implementation can inherit from it or satisfy it structurally (all protocol methods present); `@runtime_checkable` is not required. If there’s a mismatch, a `TypeError` is raised.
* The injection type is also validated and must be either `"singleton"` or `"factory"`.

  * `"singleton"` returns the same instance on every injection.
  * `"factory"` creates a new instance for each injection.
    An invalid type will raise a `TypeError`.
* If no arguments are provided, the constructor will be called without parameters.
* The `container_name` allows you to isolate dependency registrations by scope, enabling multi-context injection.


```python
class WitchDoctor:
    @classmethod
    def register(
        cls,
        interface: Type[Any],
        class_ref: Any,
        injection_type: InjectionType,
        args: List[any] = None,
        container: str = DEFAULT,
    ):
        """
        WitchDoctor.register will check inherit of the interface and class_ref.
        Will raise a TypeError on validation error\n
        :param interface: Interface that inherits from ABC or is a typing.Protocol
        :param class_ref: A implementation of the interface
        :param injection_type: The injection type that must be used for this register. Allowed Factory or Singleton
        :param args: List of args tha will be used to instantiate the class object
        :param container: Container name where the reference will be saved.
        """
        pass
```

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

```python
class WitchDoctor:
    @classmethod
    def resolve(cls, interface: T, container_name: str = CURRENT) -> Type[T]:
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