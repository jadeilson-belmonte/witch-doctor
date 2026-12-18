import asyncio
from abc import ABC, abstractmethod

import pytest

from witch_doctor import InjectionType, WitchDoctor


class ISession(ABC):
    @abstractmethod
    def execute(self): ...


class IRepository(ABC):
    @abstractmethod
    def get(self): ...


class IClient(ABC):
    @abstractmethod
    def call(self): ...


events: list = []


class Session(ISession):
    """Sync resource: closed through `__exit__`."""

    def __init__(self):
        self.closed = False

    def execute(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.closed = True
        events.append(("session", exc_type))


class AsyncSession(ISession):
    """Async resource: closed through `__aexit__`, like SQLAlchemy's `AsyncSession`."""

    def __init__(self):
        self.closed = False

    def execute(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self.closed = True
        events.append(("session", exc_type))


class AsyncClient(IClient):
    """Async resource created after the session: must be closed before it."""

    def __init__(self):
        self.closed = False

    def call(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self.closed = True
        events.append(("client", exc_type))


class Repository(IRepository):
    @WitchDoctor.injection
    def __init__(self, session: ISession):
        self.session = session

    def get(self):
        return self.session


@pytest.fixture(autouse=True)
def clear_events():
    events.clear()


def _register(session_cls=AsyncSession, repository_type=InjectionType.FACTORY, **kw):
    container = WitchDoctor.container()
    container(ISession, session_cls, InjectionType.SCOPED, **kw)
    container(IRepository, Repository, repository_type)
    WitchDoctor.load_container()


class TestScopedResolution:
    def test_same_instance_within_a_scope(self):
        _register(Session)

        with WitchDoctor.scope():
            assert WitchDoctor.resolve(ISession) is WitchDoctor.resolve(ISession)

    def test_new_instance_for_each_scope(self):
        _register(Session)

        with WitchDoctor.scope():
            first = WitchDoctor.resolve(ISession)
        with WitchDoctor.scope():
            second = WitchDoctor.resolve(ISession)

        assert first is not second

    def test_factories_of_the_same_scope_share_the_scoped_dependency(self):
        _register(Session)

        with WitchDoctor.scope():
            first = WitchDoctor.resolve(IRepository)
            second = WitchDoctor.resolve(IRepository)

        assert first is not second
        assert first.session is second.session

    def test_refuses_resolution_outside_a_scope(self):
        _register(Session)

        with pytest.raises(RuntimeError, match="without an active scope"):
            WitchDoctor.resolve(ISession)

    def test_constructor_does_not_open_a_scope(self):
        """Only entrypoints open scopes: resolving a FACTORY outside one fails."""
        _register(Session)

        with pytest.raises(RuntimeError, match="without an active scope"):
            WitchDoctor.resolve(IRepository)

    def test_factory_function_registration(self):
        def open_session() -> ISession:
            return AsyncSession()

        _register(open_session)

        async def run():
            async with WitchDoctor.scope():
                session = WitchDoctor.resolve(ISession)
                assert session is WitchDoctor.resolve(ISession)
            return session

        assert asyncio.run(run()).closed

    def test_nested_explicit_scope_is_a_new_scope(self):
        """An explicit `scope()` inside another opens a sub-scope (e.g. per SQS record)."""
        _register(Session)

        with WitchDoctor.scope():
            outer = WitchDoctor.resolve(ISession)
            with WitchDoctor.scope():
                inner = WitchDoctor.resolve(ISession)
            assert inner.closed
            assert not outer.closed
            assert WitchDoctor.resolve(ISession) is outer

        assert inner is not outer
        assert outer.closed


class TestDispose:
    def test_sync_scope_calls_exit(self):
        _register(Session)

        with WitchDoctor.scope():
            session = WitchDoctor.resolve(ISession)
            assert not session.closed

        assert session.closed

    def test_async_scope_calls_aexit(self):
        _register(AsyncSession)

        async def run():
            async with WitchDoctor.scope():
                return WitchDoctor.resolve(ISession)

        assert asyncio.run(run()).closed

    def test_closes_in_reverse_creation_order(self):
        container = WitchDoctor.container()
        container(ISession, AsyncSession, InjectionType.SCOPED)
        container(IClient, AsyncClient, InjectionType.SCOPED)
        WitchDoctor.load_container()

        async def run():
            async with WitchDoctor.scope():
                WitchDoctor.resolve(ISession)
                WitchDoctor.resolve(IClient)

        asyncio.run(run())

        assert [name for name, _ in events] == ["client", "session"]

    def test_passes_the_exception_to_aexit_and_propagates_it(self):
        _register(AsyncSession)

        async def run():
            async with WitchDoctor.scope():
                WitchDoctor.resolve(ISession)
                raise ValueError("boom")

        with pytest.raises(ValueError, match="boom"):
            asyncio.run(run())

        assert events == [("session", ValueError)]

    def test_unused_scope_creates_nothing(self):
        _register(AsyncSession)

        async def run():
            async with WitchDoctor.scope():
                pass

        asyncio.run(run())

        assert events == []

    def test_async_scope_closes_sync_resources(self):
        _register(Session)

        async def run():
            async with WitchDoctor.scope():
                return WitchDoctor.resolve(ISession)

        assert asyncio.run(run()).closed

    def test_sync_teardown(self):
        closed = []
        _register(Session, teardown=closed.append)

        with WitchDoctor.scope():
            session = WitchDoctor.resolve(ISession)

        assert closed == [session]
        assert not session.closed, "teardown replaces __exit__"

    def test_async_teardown(self):
        closed = []

        async def close(instance):
            closed.append(instance)

        _register(AsyncSession, teardown=close)

        async def run():
            async with WitchDoctor.scope():
                return WitchDoctor.resolve(ISession)

        session = asyncio.run(run())

        assert closed == [session]

    def test_async_resource_in_sync_scope_raises(self):
        _register(AsyncSession)

        with pytest.raises(RuntimeError, match="requires an 'async def'"):
            with WitchDoctor.scope():
                WitchDoctor.resolve(ISession)

    def test_async_teardown_in_sync_scope_raises(self):
        async def close(instance): ...

        _register(Session, teardown=close)

        with pytest.raises(RuntimeError, match="requires an 'async def'"):
            with WitchDoctor.scope():
                WitchDoctor.resolve(ISession)

    def test_scope_is_reset_after_exit(self):
        _register(Session)

        with WitchDoctor.scope():
            WitchDoctor.resolve(ISession)

        with pytest.raises(RuntimeError, match="without an active scope"):
            WitchDoctor.resolve(ISession)


class TestCaptiveDependency:
    def test_singleton_cannot_inject_scoped(self):
        _register(Session, repository_type=InjectionType.SINGLETON)

        with WitchDoctor.scope():
            with pytest.raises(RuntimeError, match="Captive dependency detected"):
                WitchDoctor.resolve(IRepository)

    def test_singleton_cannot_inject_scoped_through_a_factory(self):
        class IService(ABC):
            @abstractmethod
            def run(self): ...

        class Service(IService):
            @WitchDoctor.injection
            def __init__(self, repository: IRepository):
                self.repository = repository

            def run(self): ...

        _register(Session)
        WitchDoctor.container()(IService, Service, InjectionType.SINGLETON)
        WitchDoctor.load_container()

        with WitchDoctor.scope():
            with pytest.raises(RuntimeError, match="Captive dependency detected"):
                WitchDoctor.resolve(IService)

    def test_scoped_may_inject_singleton(self):
        class IConfig(ABC):
            @abstractmethod
            def value(self): ...

        class Config(IConfig):
            def value(self): ...

        class ConfiguredSession(Session):
            @WitchDoctor.injection
            def __init__(self, config: IConfig):
                super().__init__()
                self.config = config

        container = WitchDoctor.container()
        container(IConfig, Config, InjectionType.SINGLETON)
        container(ISession, ConfiguredSession, InjectionType.SCOPED)
        WitchDoctor.load_container()

        with WitchDoctor.scope():
            first = WitchDoctor.resolve(ISession)
        with WitchDoctor.scope():
            second = WitchDoctor.resolve(ISession)

        assert first.config is second.config


class TestImplicitScope:
    def test_async_entrypoint_opens_and_closes_a_scope(self):
        _register(AsyncSession)

        @WitchDoctor.injection
        async def handler(repository: IRepository, session: ISession):
            assert repository.session is session
            return session

        session = asyncio.run(handler())

        assert session.closed

    def test_sync_entrypoint_opens_and_closes_a_scope(self):
        _register(Session)

        @WitchDoctor.injection
        def handler(session: ISession):
            return session

        assert handler().closed

    def test_each_call_gets_its_own_scope(self):
        _register(Session)

        @WitchDoctor.injection
        def handler(session: ISession):
            return session

        assert handler() is not handler()

    def test_nested_calls_share_the_outer_scope(self):
        _register(AsyncSession)

        @WitchDoctor.injection
        async def inner(session: ISession):
            assert not session.closed
            return session

        @WitchDoctor.injection
        async def outer(session: ISession):
            assert await inner() is session
            assert not session.closed, "inner call must not close the outer scope"
            return session

        assert asyncio.run(outer()).closed

    def test_decorated_call_inside_explicit_scope_reuses_it(self):
        _register(AsyncSession)

        @WitchDoctor.injection
        async def handler(session: ISession):
            return session

        async def run():
            async with WitchDoctor.scope():
                session = await handler()
                assert not session.closed
                assert WitchDoctor.resolve(ISession) is session
            return session

        assert asyncio.run(run()).closed

    def test_closes_the_scope_when_the_entrypoint_fails(self):
        _register(AsyncSession)

        @WitchDoctor.injection
        async def handler(session: ISession):
            raise ValueError("boom")

        with pytest.raises(ValueError, match="boom"):
            asyncio.run(handler())

        assert events == [("session", ValueError)]

    def test_async_generator_keeps_the_scope_across_yields(self):
        _register(AsyncSession)

        @WitchDoctor.injection
        async def dependency(session: ISession):
            yield session
            assert not session.closed

        async def run():
            agen = dependency()
            session = await agen.__anext__()
            assert not session.closed
            with pytest.raises(StopAsyncIteration):
                await agen.__anext__()
            return session

        assert asyncio.run(run()).closed

    def test_generator_keeps_the_scope_across_yields(self):
        _register(Session)

        @WitchDoctor.injection
        def dependency(session: ISession):
            yield session
            assert not session.closed

        gen = dependency()
        session = next(gen)
        assert not session.closed
        with pytest.raises(StopIteration):
            next(gen)

        assert session.closed

    def test_async_generator_inside_a_scope_reuses_it(self):
        _register(AsyncSession)

        @WitchDoctor.injection
        async def dependency(session: ISession):
            yield session

        async def run():
            async with WitchDoctor.scope():
                session = [item async for item in dependency()][0]
                assert not session.closed
                assert WitchDoctor.resolve(ISession) is session
            return session

        assert asyncio.run(run()).closed

    def test_generator_inside_a_scope_reuses_it(self):
        _register(Session)

        @WitchDoctor.injection
        def dependency(session: ISession):
            yield session

        with WitchDoctor.scope():
            session = list(dependency())[0]
            assert not session.closed
            assert WitchDoctor.resolve(ISession) is session

        assert session.closed


class TestConcurrency:
    def test_child_tasks_share_the_scope(self):
        _register(AsyncSession)

        async def from_child():
            return WitchDoctor.resolve(ISession)

        async def run():
            async with WitchDoctor.scope():
                first, second = await asyncio.gather(from_child(), from_child())
                assert first is second is WitchDoctor.resolve(ISession)

        asyncio.run(run())

    def test_concurrent_scopes_are_isolated(self):
        """Two requests at the same time in one process (e.g. uvicorn) never share."""
        _register(AsyncSession)

        @WitchDoctor.injection
        async def request(session: ISession):
            await asyncio.sleep(0)
            assert WitchDoctor.resolve(ISession) is session
            return session

        async def run():
            return await asyncio.gather(request(), request())

        first, second = asyncio.run(run())

        assert first is not second
        assert first.closed and second.closed


class TestClearContainer:
    def test_closes_sync_scoped_instances_of_the_container(self):
        _register(Session)

        with WitchDoctor.scope():
            session = WitchDoctor.resolve(ISession)
            WitchDoctor.clear_container("_current")
            assert session.closed
            assert WitchDoctor.resolve(ISession) is not session

    def test_keeps_scoped_instances_of_other_containers(self):
        _register(Session)

        with WitchDoctor.scope():
            session = WitchDoctor.resolve(ISession)
            WitchDoctor.clear_container("tenant")
            assert not session.closed
            assert WitchDoctor.resolve(ISession) is session


class TestReset:
    def test_reset_drops_the_active_scope(self):
        _register(Session)
        scope = WitchDoctor.scope()
        scope.__enter__()

        WitchDoctor._reset()
        _register(Session)

        with pytest.raises(RuntimeError, match="without an active scope"):
            WitchDoctor.resolve(ISession)
