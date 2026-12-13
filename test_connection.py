import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def main() -> None:
    env_path = Path(__file__).resolve().parent / ".env"

    print(f"Environment file exists: {env_path.exists()}")

    load_dotenv(env_path)

    database_url: str | None = os.getenv("POSTGRES_URL")

    if not database_url:
        raise ValueError("POSTGRES_URL is missing")

    url = make_url(database_url)

    print(f"Driver: {url.drivername}")
    print(f"Username: {url.username}")
    print(f"Database: {url.database}")
    print(f"Port: {url.port}")
    print(f"Host matches expected IP: {url.host == '144.202.30.99'}")
    print(f"Password provided: {bool(url.password)}")

    engine = create_engine(
        url,
        connect_args={"connect_timeout": 10},
    )

    try:
        with engine.connect() as connection:
            result = connection.execute(text("SELECT version()"))
            print(result.scalar_one())
            print("Connection successful!")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
