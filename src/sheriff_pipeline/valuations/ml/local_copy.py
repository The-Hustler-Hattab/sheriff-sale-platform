"""One-time read-only publication snapshot into the dedicated loopback cluster."""

from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import Literal

from dotenv import dotenv_values
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Connection, Engine, make_url

from sheriff_pipeline.transactions.snapshot import enforce_read_only

DIR = Path("data/avm/local")
SQL = Path("deploy/public-platform")
SCHEMA = "sheriff_sale_public"
RELATIONS = "rolling_market_listings calendar deeds assessments listing_market_areas market_quarterly_statistics rolling_market_history dashboard_market_current".split()
type Target = Literal["avm_test", "avm_local", "postgres"]


def local(name: str) -> Engine:
    """Never construct a publisher from application connection strings."""
    if name not in ("avm_test", "avm_local", "postgres"):
        raise ValueError(name)
    password = dotenv_values(DIR / "admin.env")["POSTGRES_PASSWORD"]
    return create_engine(
        URL.create(
            "postgresql+psycopg2", "postgres", password, "127.0.0.1", 55496, name
        ),
        hide_parameters=True,
    )


def copy_views(src: Connection, dst: Connection) -> None:
    """Copy only the allowlisted relations consumed by the public reader."""
    for name in RELATIONS:
        table = f"{SCHEMA}.{name}"
        fields = src.exec_driver_sql(
            f"select quote_ident(attname),format_type(atttypid,atttypmod) from pg_attribute where attrelid='{table}'::regclass and attnum>0 and not attisdropped order by attnum"
        ).all()
        dst.exec_driver_sql(
            f"create table {table} ("
            + ", ".join(f"{col} {typ}" for col, typ in fields)
            + ")"
        )
        source = src.connection.driver_connection
        target = dst.connection.driver_connection
        if source is None or target is None:
            raise ConnectionError()
        with (
            SpooledTemporaryFile(max_size=64 << 20) as buf,
            source.cursor() as reader,
            target.cursor() as writer,
        ):
            reader.copy_expert(f"copy (select * from {table}) to stdout with csv", buf)
            buf.seek(0)
            writer.copy_expert(f"copy {table} from stdin with csv", buf)
        print(name, dst.exec_driver_sql(f"select count(*) from {table}").scalar())


def setup(name: Target) -> None:
    """Provision a fresh disposable or development publication, once."""
    if name == "postgres":
        raise ValueError(name)
    with (
        local("postgres")
        .connect()
        .execution_options(isolation_level="AUTOCOMMIT") as admin
    ):
        if not admin.exec_driver_sql(
            "select 1 from pg_roles where rolname='avm_reader'"
        ).scalar():
            secret = make_url(
                str(dotenv_values(DIR / "reader.env")["PUBLIC_DATABASE_URL"])
            ).password
            admin.exec_driver_sql("create role avm_reader login password %s", (secret,))
            admin.exec_driver_sql(
                "alter role avm_reader set default_transaction_read_only=on"
            )
        if not admin.exec_driver_sql(
            "select 1 from pg_database where datname=%s", (name,)
        ).scalar():
            admin.exec_driver_sql(f"create database {name}")
    with local(name).begin() as dst:
        if dst.exec_driver_sql(
            "select to_regclass('sheriff_sale_public.rolling_market_listings')"
        ).scalar():
            return
        dst.exec_driver_sql(f"create schema {SCHEMA}")
        source = make_url(str(dotenv_values(".env")["PUBLIC_DATABASE_URL"]))
        with create_engine(source, hide_parameters=True).begin() as src:
            enforce_read_only(src)
            print(
                source.host,
                src.exec_driver_sql(
                    "select current_database(),current_user,current_setting('transaction_read_only')"
                ).first(),
            )
            copy_views(src, dst)
        ddl = (
            (SQL / "002-experimental-benchmarks.sql")
            .read_text()
            .split("CREATE VIEW resolved_listings")[0]
        )
        dst.exec_driver_sql(ddl.removeprefix("BEGIN;"))
        dst.exec_driver_sql(
            "create unique index on rolling_market_listings(listing_id)"
        )
        dst.exec_driver_sql("create index on rolling_market_listings(property_id)")
        dst.exec_driver_sql("grant usage on schema sheriff_sale_public to avm_reader")
        dst.exec_driver_sql(
            "grant select on " + ",".join(RELATIONS[1:]) + " to avm_reader"
        )
        print("committed on successful exit", name)
