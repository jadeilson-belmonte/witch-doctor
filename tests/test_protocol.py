from typing import Protocol, runtime_checkable

import pytest

from witch_doctor import InjectionType, WitchDoctor


class IGreeter(Protocol):
    def greet(self, name: str) -> str: ...


@runtime_checkable
class IRuntimeGreeter(Protocol):
    def greet(self, name: str) -> str: ...


class IDataProtocol(Protocol):
    label: str

    def greet(self, name: str) -> str: ...


class IExtendedGreeter(IGreeter, Protocol):
    def bye(self, name: str) -> str: ...


class StructuralGreeter:
    def greet(self, name: str) -> str:
        return f"hi {name}"


class NominalGreeter(IGreeter):
    def greet(self, name: str) -> str:
        return f"hello {name}"


class FullGreeter(StructuralGreeter):
    def bye(self, name: str) -> str:
        return f"bye {name}"


class NotAGreeter:
    pass


class GreeterWithArgs:
    def __init__(self, prefix: str):
        self.prefix = prefix

    def greet(self, name: str) -> str:
        return f"{self.prefix} {name}"


@pytest.mark.parametrize(
    "protocol", [IGreeter, IRuntimeGreeter, IDataProtocol], ids=lambda p: p.__name__
)
def test_register_structural_implementation(protocol):
    WitchDoctor.register(protocol, StructuralGreeter, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert WitchDoctor.resolve(protocol).greet("a") == "hi a"


def test_register_nominal_implementation_of_protocol():
    WitchDoctor.register(IGreeter, NominalGreeter, InjectionType.SINGLETON)
    WitchDoctor.load_container()
    assert WitchDoctor.resolve(IGreeter).greet("a") == "hello a"


def test_register_protocol_inheritance_requires_all_methods():
    with pytest.raises(TypeError) as error:
        WitchDoctor.register(IExtendedGreeter, StructuralGreeter, InjectionType.FACTORY)
    assert error.value.args == ("Class reference not implements IExtendedGreeter",)
    WitchDoctor.register(IExtendedGreeter, FullGreeter, InjectionType.FACTORY)


def test_register_protocol_invalid_class_reference():
    with pytest.raises(TypeError) as error:
        WitchDoctor.register(IGreeter, NotAGreeter, InjectionType.FACTORY)
    assert error.value.args == ("Class reference not implements IGreeter",)


def test_register_protocol_itself_is_invalid():
    with pytest.raises(TypeError):
        WitchDoctor.register(Protocol, StructuralGreeter, InjectionType.FACTORY)


def test_register_protocol_rejects_non_class_reference():
    with pytest.raises(TypeError):
        WitchDoctor.register(IGreeter, StructuralGreeter(), InjectionType.FACTORY)


def test_injection_decorator_with_protocol_and_args():
    WitchDoctor.register(IGreeter, GreeterWithArgs, InjectionType.FACTORY, args=["yo"])
    WitchDoctor.load_container()

    @WitchDoctor.injection
    def run(greeter: IGreeter):
        return greeter.greet("x")

    assert run() == "yo x"


def test_protocol_singleton_and_container_scope():
    WitchDoctor.container("t1")(IGreeter, StructuralGreeter, InjectionType.SINGLETON)
    WitchDoctor.load_container("t1")
    assert WitchDoctor.resolve(IGreeter) is WitchDoctor.resolve(IGreeter)
