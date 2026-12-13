## Python Type Safety and Coding Standards

This project must follow strict Python typing conventions to improve
maintainability, readability, refactoring safety, and developer experience.

Apply these requirements to all existing and future Python code.

### Type Annotations

- Explicitly annotate all function and method parameters.
- Explicitly annotate all return types, including None.
- Annotate class attributes and instance variables.
- Annotate local variables when their types are not immediately obvious.
- Use modern Python 3.12 type syntax.
- Use str | None instead of Optional[str].
- Use list[str] instead of List[str].
- Use dict[str, int] instead of Dict[str, int].
- Avoid Any whenever possible.
- Never use Any to silence type-checking errors.
- Avoid unnecessary type casts.
- Prefer specific domain types over generic dictionaries.
- Use type aliases for complex or repeated types.

### Domain Models

- Use Pydantic models for external data validation.
- Use dataclasses for internal data structures where appropriate.
- Use SQLAlchemy 2.0 Mapped types for database models.
- Use StrEnum for predefined string values.
- Use Decimal for monetary values.
- Use date for calendar dates.
- Use timezone-aware datetime for timestamps.
- Use Path for filesystem paths.
- Use UUID where appropriate for identifiers.
- Use TypedDict for structured dictionaries when a dedicated
  model is unnecessary.
- Use Protocol for interfaces when multiple implementations
  are expected.

### Static Type Checking

Install and configure mypy with strict mode enabled.

All application code and tests must pass static type checking.

Configure pyproject.toml with:

[tool.mypy]
python_version = "3.12"
strict = true
warn_unreachable = true
show_error_codes = true
pretty = true
plugins = ["pydantic.mypy"]

Do not globally disable type-checking rules.

If an external library lacks type annotations:

- Install available type stubs when possible.
- Isolate untyped interactions within a dedicated adapter.
- Validate external data before returning it to business logic.
- Document unavoidable exceptions.

Avoid using:

- # type: ignore
- Unnecessary cast()
- Untyped function definitions
- Unstructured dictionaries for domain entities
- Magic strings for predefined statuses

Any unavoidable type suppression must include the specific
error code and a comment explaining why it is necessary.

### Code Quality

Use Ruff for formatting and linting.

Before completing any implementation, execute:

uv run ruff format .
uv run ruff check .
uv run mypy --strict src tests
uv run pytest

Resolve all errors before declaring the implementation complete.

### Architecture

- Keep functions small and focused.
- Use descriptive method and variable names.
- Make dependencies explicit.
- Prefer composition over inheritance.
- Use dependency injection where beneficial.
- Separate database entities from external input models.
- Keep parsing, validation, and persistence responsibilities separate.
- Avoid unnecessary design patterns and abstraction layers.
- Write docstrings for public functions and classes.
- Document complex business rules and assumptions.

Persist these requirements in the repository's root AGENTS.md
so future development sessions follow the same standards.

## Administration dashboard

All future administration dashboard features must be self-documenting.
Every new page, metric, chart, filter, and operational action must explain
its purpose, data source, behavior, and limitations for a new user.
