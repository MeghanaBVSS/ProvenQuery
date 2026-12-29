"""Disposable databases on the sandbox server.

A source is copied once into a frozen template. Every candidate then gets its own file-level clone of that
template, so all candidates start from byte-identical heaps and statistics, and are dropped afterwards.
"""

import os
import re
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import structlog
from psycopg import conninfo, sql

from provenquery.config import env
from provenquery.errors import Conflict, SourceError

log = structlog.get_logger(__name__)
Conn = psycopg.Connection[Any]
PREFIX = "pq_sbx_"
MEASURE_LOCK = 0x51504D  # one experiment at a time per sandbox server
SCRATCH_LOCK = MEASURE_LOCK + 1


def _dsn(dbname: str, app: str) -> str:
    return conninfo.make_conninfo(env().sandbox_dsn, dbname=dbname, application_name=app[:63])


def admin() -> Conn:
    return psycopg.connect(_dsn("postgres", "pq:admin"), autocommit=True)


def template_name(connection_id: str) -> str:
    return "pq_tpl_" + re.sub(r"[^a-z0-9]", "", connection_id.lower())[:24]


def exists(name: str) -> bool:
    with admin() as c:
        return c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone() is not None


def drop(name: str) -> None:
    if not name.startswith(("pq_sbx_", "pq_tpl_")):
        raise ValueError(f"refusing to drop {name}")
    with admin() as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


def snapshot(source_dsn: str, connection_id: str) -> dict[str, Any]:
    """Copy the public schema of a source into a template database, reading through pg_dump only."""
    started = time.perf_counter()
    limit = env().max_snapshot_mb
    try:
        with psycopg.connect(source_dsn, connect_timeout=8) as src:
            size = src.execute("SELECT pg_database_size(current_database())").fetchone()[0]  # type: ignore[index]
    except psycopg.Error as e:
        raise SourceError(f"Could not read the source database: {str(e).splitlines()[0]}") from e
    if size > limit * 1024 * 1024:
        raise SourceError(f"The source is {size // 1048576} MB, above the {limit} MB snapshot limit (PQ_MAX_SNAPSHOT_MB)")
    target = template_name(connection_id)
    staging = target + "_new"
    drop(staging)
    with admin() as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(staging)))

    def pg(dsn: str) -> tuple[list[str], dict[str, str]]:
        # The password travels in the environment so that it never shows up in a process listing.
        p = conninfo.conninfo_to_dict(dsn)
        password = str(p.pop("password", "") or "")
        return ["-d", conninfo.make_conninfo(**p)], {**os.environ, "PGPASSWORD": password}  # type: ignore[arg-type]

    src_args, src_env = pg(source_dsn)
    dst_args, dst_env = pg(_dsn(staging, "pq:snapshot"))
    dump = subprocess.Popen(["pg_dump", "-Fc", "-Z0", "-n", "public", "--no-owner", "--no-acl", "--no-comments", "--no-publications", "--no-subscriptions", *src_args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=src_env)  # fmt: skip
    dump_err: list[bytes] = []
    reader = threading.Thread(target=lambda: dump_err.append(dump.stderr.read() if dump.stderr else b""), daemon=True)
    reader.start()
    restore = subprocess.run(["pg_restore", "--no-owner", "--no-acl", "--clean", "--if-exists", "--exit-on-error", *dst_args], stdin=dump.stdout, capture_output=True, env=dst_env)
    if dump.stdout:
        dump.stdout.close()
    dump.wait()
    reader.join(5)
    if dump.returncode or restore.returncode:
        drop(staging)
        err = (b"".join(dump_err) or restore.stderr).decode(errors="replace").strip().splitlines()
        raise SourceError(f"Snapshot failed: {err[0] if err else 'unknown error'}")
    with psycopg.connect(_dsn(staging, "pq:snapshot"), autocommit=True) as c:
        # Freezing sets hint bits and the visibility map now, so no measured run pays for it later.
        c.execute("VACUUM (FREEZE, ANALYZE)")
        size = c.execute("SELECT pg_database_size(current_database())").fetchone()[0]  # type: ignore[index]
    with admin() as c:
        c.execute("SELECT pg_advisory_lock(%s)", (MEASURE_LOCK,))
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(target)))
        c.execute(sql.SQL("ALTER DATABASE {} RENAME TO {}").format(sql.Identifier(staging), sql.Identifier(target)))
    return {"template": target, "bytes": size, "seconds": round(time.perf_counter() - started, 2)}


def clone(template: str, name: str) -> float:
    """Create a disposable clone and return how long it took in milliseconds."""
    started = time.perf_counter()
    with admin() as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        c.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {} STRATEGY FILE_COPY").format(sql.Identifier(name), sql.Identifier(template)))
    return (time.perf_counter() - started) * 1000


def connect(name: str, owner: str, timeout_s: float, read_only: bool = True) -> Conn:
    c = psycopg.connect(_dsn(name, f"pq:{owner}"), autocommit=True)
    c.execute(f"SET statement_timeout = {int(timeout_s * 1000)}")
    c.execute("SET timezone = 'UTC'")
    if read_only:
        c.execute("SET default_transaction_read_only = on")
    return c


@contextmanager
def measuring(wait_s: float = 1800) -> Iterator[None]:
    """Serialise everything that is timed. The lock lives on the sandbox server, so it holds across workers."""
    with admin() as c:
        c.execute(f"SET statement_timeout = {int(wait_s * 1000)}")
        c.execute("SET lock_timeout = 0")
        try:
            c.execute("SELECT pg_advisory_lock(%s)", (MEASURE_LOCK,))
        except psycopg.errors.QueryCanceled as e:
            raise Conflict("Another experiment held the sandbox for too long") from e
        yield


def cancel(owner: str) -> int:
    """Cancel whatever an investigation is running right now."""
    with admin() as c:
        return len(c.execute("SELECT pg_cancel_backend(pid) FROM pg_stat_activity WHERE application_name = %s AND state <> 'idle'", (f"pq:{owner}"[:63],)).fetchall())


def cleanup(owner: str | None = None) -> list[str]:
    """Drop the clones of one owner, or every clone nobody is connected to."""
    pattern = f"{PREFIX}{owner}_%" if owner else f"{PREFIX}%"
    with admin() as c:
        names = [r[0] for r in c.execute(
            "SELECT datname FROM pg_database d WHERE datname LIKE %s AND (%s OR NOT EXISTS (SELECT 1 FROM pg_stat_activity a WHERE a.datname = d.datname))",
            (pattern, owner is not None),
        ).fetchall()]  # fmt: skip
        for n in names:
            c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(n)))
    if names:
        log.info("sandbox_cleanup", dropped=names)
    return names


def sweep_orphans() -> list[str]:
    """Run at worker start, while holding the measurement lock, so no live experiment can own a clone."""
    with admin() as c:
        got = c.execute("SELECT pg_try_advisory_lock(%s)", (MEASURE_LOCK,)).fetchone()
        if not got or not got[0]:
            return []
        return cleanup()
