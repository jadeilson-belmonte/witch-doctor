# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `typing.Protocol` support as interface in `register`/`container` (structural check, no `@runtime_checkable` needed)
- Injection of string annotations: `from __future__ import annotations`, quoted annotations, forward references and interfaces imported (relatively or not) only under `TYPE_CHECKING`, including Python 3.14 lazy annotations
- Name based fallback lookup in `injection` and `resolve`: `resolve("IRepo")`, `resolve("interfaces.IRepo")`, and interfaces loaded twice through different import paths (e.g. `app.x` and `src.app.x`)
- `TypeError` when a name matches more than one registered interface
- Factory functions as implementation: validated through the return annotation, called with `args`, may use `@WitchDoctor.injection`
- Lazy registration with `lambda: Name`: the `from ... import Name` statement of the same module (usually under `TYPE_CHECKING`) is imported and validated on the first resolution, and import errors point to the statement
- `WitchDoctor.preload()`: imports and validates every lazy registration of a container without instantiating anything (e.g. before an AWS Lambda SnapStart snapshot, or in a test that checks every registration)
- `InjectionType.SCOPED`: one instance per scope, closed in reverse creation order when the scope ends (`teardown` callable, `__aexit__` or `__exit__`)
- `WitchDoctor.scope()`: explicit scope for `with` and `async with`; a scope inside another one is an independent sub-scope
- Implicit scope: the outermost call of a function decorated with `@WitchDoctor.injection` (sync, async, generator or async generator) opens one, and nested calls reuse it
- `teardown` param in `register`/`container`
- `RuntimeError` for a `SINGLETON` that depends on a `SCOPED` registration (captive dependency) and for a `SCOPED` resolution without an active scope

### Fixed

- `injection` no longer injects a dependency already passed positionally (which raised `got multiple values for argument`), including in methods
- `*args`/`**kwargs` params are never injected

### Changed

- Error message for invalid interface is now `Interface must inherit from ABC or be a Protocol`
- `clear_container` also closes the container's sync scoped instances of the active scope
- `resolve` is typed as `resolve(interface: Callable[..., T]) -> T`: type checkers see an instance of the interface (it was `Type[T]`), and `Protocol`/`ABC` interfaces do not trigger mypy's `type-abstract` error

## [1.3.0] - 2026-02-26

### Added

- CI/CD pipeline with GitHub Actions (lint, test, build, publish)
- `_reset()` method for test isolation
- Test fixtures with autouse for automatic state cleanup
- Concurrency tests (threading)
- Edge case tests (special container names, duplicate registration, invalid types)
- Performance benchmark tests with pytest-benchmark
- CHANGELOG.md with retroactive version history

### Fixed

- Typing: `List[any]` changed to `List[Any]`
- Test isolation: tests no longer share state

### Changed

- Test count increased from 14 to 48
- Test/code ratio improved from 1.18 to 3.81

## [1.2.1] - 2024

### Changed

- Updated documentation and docstrings for the `resolve` method

## [1.2.0] - 2024

### Added

- `resolve()` method to explicitly retrieve an instance of a registered interface
- Support for resolving from specific container by name

## [1.1.0] - 2024

### Changed

- Performance improvements for function signature inspection
- Cached function signatures to avoid repeated introspection

### Added

- Pre-commit hooks configuration

## [1.0.0] - 2024

### Added

- Named container support with `container()` method
- `load_container()` method to switch between container contexts
- `InjectionType` enum with `SINGLETON` and `FACTORY` options
- Support for constructor arguments via `args` parameter

### Changed

- Breaking: New registration API with injection types

## [0.1.2] - 2023

### Fixed

- Set `__wrapped__` attribute on decorated functions

## [0.1.1] - 2023

### Fixed

- Version number correction
- Respect original function signature in decorated functions

## [0.1.0] - 2023

### Added

- Initial release
- Basic dependency injection decorator `@WitchDoctor.injection`
- Interface registration with `register()` method
- ABC-based interface validation
- Type hint based dependency resolution
