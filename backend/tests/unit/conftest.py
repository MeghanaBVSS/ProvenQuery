import pytest

from provenquery.inspection.catalog import Catalog, Column, ForeignKey, Index, Table


def table(name: str, rows: float, columns: dict[str, str], fks: dict[str, str] | None = None, unique: list[str] | None = None) -> Table:
    """Columns are written as "type" or "type?" for nullable ones. The first column is the primary key."""
    first = next(iter(columns))
    idx = [Index(name=f"{name}_{c}_key", definition=f"CREATE UNIQUE INDEX ON {name} ({c})", columns=[c], unique=True, primary=c == first, partial=False, expression=False, bytes=1 << 20) for c in [first, *(unique or [])]]
    return Table(
        name=name, rows=rows, bytes=int(rows * 100), indexes=idx,
        columns=[Column(name=c, type=t.rstrip("?"), nullable=t.endswith("?"), n_distinct=-0.1, null_frac=0.1 if t.endswith("?") else 0) for c, t in columns.items()],
        foreign_keys=[ForeignKey(name=f"{name}_{c}_fkey", columns=[c], ref_table=r, ref_columns=["id"], validated=True) for c, r in (fks or {}).items()],
    )  # fmt: skip


@pytest.fixture
def catalog() -> Catalog:
    ts = "timestamp with time zone"
    tables = [
        table("customers", 40_000, {"id": "integer", "email": "text", "country": "text", "opted_in": "boolean?", "created_at": ts}, unique=["email"]),
        table("orders", 200_000, {"id": "integer", "customer_id": "integer", "status": "text", "coupon": "text?", "total_amount": "numeric", "created_at": ts}, {"customer_id": "customers"}),
        table("fraud_flags", 5_000, {"id": "integer", "customer_id": "integer?"}, {"customer_id": "customers"}),
    ]
    return Catalog(tables={t.name: t for t in tables}, server_version="16", fingerprint="test", database_bytes=1 << 28)
