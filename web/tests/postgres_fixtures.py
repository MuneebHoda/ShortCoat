"""Own disposable PostgreSQL only; never consume application database settings."""

import shutil
import socket
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pytest
from matchwise_web.db import create_metadata_engine, migrate
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.engine import URL

POSTGRES_IMAGE = "postgres@sha256:18cfe3ef5e6815560c98237d6216d1e5119702fb0f3894c8785dd58b8bbe5d73"
_SERVER_OPTIONS = (
    "log_statement=none",
    "log_min_messages=panic",
    "log_min_error_statement=panic",
    "log_parameter_max_length=0",
    "log_parameter_max_length_on_error=0",
    "log_error_verbosity=terse",
)


def _command(
    arguments: list[str], phase: str, *, stderr: bool = False, missing_container_ok: bool = False
) -> str:
    failed = False
    result: subprocess.CompletedProcess[str] | None = None
    try:
        result = subprocess.run(arguments, capture_output=True, text=True, timeout=45, check=False)
        failed = result.returncode != 0 and not (
            missing_container_ok and "No such container" in result.stderr
        )
    except (OSError, subprocess.TimeoutExpired):
        failed = True
    if failed or result is None:
        raise RuntimeError(f"Disposable PostgreSQL prerequisite failed: {phase}.")
    return result.stdout + (result.stderr if stderr else "")


def _native_binaries() -> Path | None:
    candidates: list[Path] = []
    found = shutil.which("initdb")
    if found is not None:
        candidates.append(Path(found).parent)
    pg_config = shutil.which("pg_config")
    if pg_config is not None:
        candidates.append(Path(_command([pg_config, "--bindir"], "pg_config").strip()))
    candidates.extend(sorted(Path("/usr/lib/postgresql").glob("*/bin"), reverse=True))
    candidates.extend(Path("/opt/homebrew/opt").glob("postgresql*/bin"))
    return next(
        (
            candidate
            for candidate in candidates
            if all((candidate / name).is_file() for name in ("initdb", "pg_ctl"))
        ),
        None,
    )


@dataclass(frozen=True)
class PostgresServer:
    url: URL
    version: str
    _log_file: Path | None = None
    _container: str | None = None

    @contextmanager
    def database(self) -> Iterator[Engine]:
        # Generated identifiers contain only this fixed prefix and hexadecimal UUID.
        name = f"shortcoat_test_{uuid4().hex}"
        admin = create_metadata_engine(SecretStr(self.url.render_as_string(hide_password=False)))
        admin = admin.execution_options(isolation_level="AUTOCOMMIT")
        engine: Engine | None = None
        try:
            with admin.connect() as connection:
                connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
            engine = create_metadata_engine(
                SecretStr(self.url.set(database=name).render_as_string(hide_password=False))
            )
            yield engine
        finally:
            if engine is not None:
                engine.dispose()
            with admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
            admin.dispose()

    def logs(self) -> str:
        if self._log_file is not None:
            return self._log_file.read_text()
        assert self._container is not None
        return _command(["docker", "logs", self._container], "owned container logs", stderr=True)


def _ready(url: URL) -> str:
    engine = create_metadata_engine(SecretStr(url.render_as_string(hide_password=False)))
    deadline = time.monotonic() + 30
    try:
        while time.monotonic() < deadline:
            try:
                with engine.connect() as connection:
                    return str(connection.execute(text("SHOW server_version")).scalar_one())
            except Exception:
                time.sleep(0.1)
    finally:
        engine.dispose()
    raise RuntimeError("Disposable PostgreSQL prerequisite failed: startup readiness.")


@pytest.fixture(scope="session")
def postgres_server() -> Iterator[PostgresServer]:
    binaries = _native_binaries()
    if binaries is not None:
        with tempfile.TemporaryDirectory(prefix="shortcoat-postgres-") as temporary:
            root = Path(temporary)
            data = root / "data"
            log = root / "server.log"
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            _command(
                [
                    str(binaries / "initdb"),
                    "-D",
                    str(data),
                    "-A",
                    "trust",
                    "-U",
                    "shortcoat_test",
                    "--no-locale",
                    "--encoding=UTF8",
                ],
                "native initdb (run tests as a non-root user)",
            )
            options = f"-h 127.0.0.1 -p {port} -k {root} " + " ".join(
                f"-c {option}" for option in _SERVER_OPTIONS
            )
            try:
                _command(
                    [
                        str(binaries / "pg_ctl"),
                        "-D",
                        str(data),
                        "-l",
                        str(log),
                        "-o",
                        options,
                        "-w",
                        "start",
                    ],
                    "native startup",
                )
                url = URL.create(
                    "postgresql+psycopg",
                    username="shortcoat_test",
                    host="127.0.0.1",
                    port=port,
                    database="postgres",
                )
                yield PostgresServer(url, _ready(url), _log_file=log)
            finally:
                if (data / "postmaster.pid").exists():
                    _command(
                        [
                            str(binaries / "pg_ctl"),
                            "-D",
                            str(data),
                            "-m",
                            "immediate",
                            "-w",
                            "stop",
                        ],
                        "native shutdown",
                    )
        return

    if shutil.which("docker") is None:
        raise RuntimeError(
            "Disposable PostgreSQL required: install PostgreSQL server binaries or cache "
            "the documented official Docker image. Tests cannot use SQLite or skip."
        )
    name = f"shortcoat-test-{uuid4().hex}"
    try:
        _command(
            [
                "docker",
                "run",
                "--detach",
                "--rm",
                "--pull=never",
                "--name",
                name,
                "--label",
                f"shortcoat.disposable={name}",
                "--tmpfs",
                "/var/lib/postgresql/data:rw,nosuid,noexec,size=128m",
                "--publish",
                "127.0.0.1::5432",
                "--env",
                "POSTGRES_USER=shortcoat_test",
                "--env",
                "POSTGRES_DB=postgres",
                "--env",
                "POSTGRES_HOST_AUTH_METHOD=trust",
                POSTGRES_IMAGE,
                "postgres",
                *(argument for option in _SERVER_OPTIONS for argument in ("-c", option)),
            ],
            "Docker startup (engine and cached documented image required)",
        )
        binding = _command(["docker", "port", name, "5432/tcp"], "owned container port").strip()
        if not binding.startswith("127.0.0.1:") or not binding.removeprefix("127.0.0.1:").isdigit():
            raise RuntimeError("Disposable PostgreSQL prerequisite failed: loopback binding.")
        url = URL.create(
            "postgresql+psycopg",
            username="shortcoat_test",
            host="127.0.0.1",
            port=int(binding.rsplit(":", 1)[1]),
            database="postgres",
        )
        yield PostgresServer(url, _ready(url), _container=name)
    finally:
        _command(
            ["docker", "rm", "--force", name],
            "owned container shutdown",
            missing_container_ok=True,
        )


@pytest.fixture
def empty_postgres_engine(postgres_server: PostgresServer) -> Iterator[Engine]:
    with postgres_server.database() as engine:
        yield engine


@pytest.fixture
def postgres_engine(empty_postgres_engine: Engine) -> Engine:
    with empty_postgres_engine.begin() as connection:
        migrate(connection)
    return empty_postgres_engine
