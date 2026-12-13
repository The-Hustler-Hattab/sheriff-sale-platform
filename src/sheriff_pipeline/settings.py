"""Typed environment configuration shared by ingestion and migrations."""

from pathlib import Path

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from sheriff_pipeline.discovery import BrowserMode


class ConfigurationError(ValueError):
    """A safe message about an invalid or missing setting."""


class Settings(BaseSettings):
    """Environment variables take precedence over the project's dotenv file."""

    model_config = SettingsConfigDict(
        extra="ignore", env_file_encoding="utf-8", hide_input_in_errors=True
    )

    postgres_url: SecretStr | None = Field(
        default=None, validation_alias="POSTGRES_URL"
    )
    postgres_schema: str | None = Field(
        default=None, validation_alias="POSTGRES_SCHEMA"
    )
    data_dir: Path = Field(default=Path("data"), validation_alias="SHERIFF_DATA_DIR")
    browser: BrowserMode = Field(
        default=BrowserMode.AUTO, validation_alias="SHERIFF_BROWSER"
    )
    include_archive: bool = Field(
        default=False, validation_alias="SHERIFF_INCLUDE_ARCHIVE"
    )
    ocr: bool = Field(default=True, validation_alias="SHERIFF_OCR")
    auction_dates: str = Field(default="", validation_alias="SHERIFF_AUCTION_DATES")
    assessment_resource_id: str | None = Field(
        default=None, validation_alias="SHERIFF_ASSESSMENT_RESOURCE_ID"
    )
    assessment_timeout: float = Field(
        default=60, ge=5, le=600, validation_alias="SHERIFF_ASSESSMENT_TIMEOUT"
    )
    assessment_retries: int = Field(
        default=2, ge=0, le=5, validation_alias="SHERIFF_ASSESSMENT_RETRIES"
    )
    assessment_memory_mb: int = Field(
        default=768, ge=128, le=16384, validation_alias="SHERIFF_ASSESSMENT_MEMORY_MB"
    )
    assessment_threads: int = Field(
        default=2, ge=1, le=16, validation_alias="SHERIFF_ASSESSMENT_THREADS"
    )

    def database_url(self) -> URL:
        """Return the validated synchronous URL without exposing its credentials."""
        if (
            self.postgres_url is None
            or not self.postgres_url.get_secret_value().strip()
        ):
            raise ConfigurationError(
                "POSTGRES_URL is required. Set it in the environment or the project .env file."
            )
        return postgres_url(self.postgres_url.get_secret_value())

    def database_schema(self) -> str:
        """Require an explicit schema for every database command."""
        return postgres_schema(self.postgres_schema)


def load_settings() -> Settings:
    """Find the dotenv file from the project root, or the working directory in an installed image."""
    module = Path(__file__).resolve()
    project = next(
        (parent for parent in module.parents if (parent / "pyproject.toml").is_file()),
        Path.cwd(),
    )
    try:
        return Settings(_env_file=project / ".env")
    except ValidationError as exc:
        fields = ", ".join(
            str(error["loc"][0])
            for error in exc.errors(include_input=False)
            if error["loc"]
        )
        raise ConfigurationError(f"Invalid configuration for {fields}") from None


def postgres_url(value: str) -> URL:
    """Parse and require an explicit PostgreSQL database using psycopg2."""
    try:
        url = make_url(value)
        if url.drivername != "postgresql+psycopg2" or not url.database:
            raise ValueError
        return url
    except (ArgumentError, ValueError):
        raise ConfigurationError(
            "Use a valid POSTGRES_URL in postgresql+psycopg2://user:password@host:port/database format."
        ) from None


def postgres_schema(value: str | None) -> str:
    """Validate a PostgreSQL schema identifier before SQLAlchemy quotes it."""
    name = value.strip() if value else ""
    if not name:
        raise ConfigurationError(
            "POSTGRES_SCHEMA is required. Set it in the environment or project .env file."
        )
    if len(name.encode("utf-8")) > 63 or "\x00" in name:
        raise ConfigurationError(
            "A PostgreSQL schema name must fit in 63 UTF-8 bytes and contain no NUL characters."
        )
    if name.startswith("pg_") or name == "information_schema":
        raise ConfigurationError(
            "Choose an application schema outside the PostgreSQL system schemas."
        )
    return name
