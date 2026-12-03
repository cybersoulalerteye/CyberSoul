"""Database naming and UTC timestamp conventions."""

from datetime import datetime, timedelta, timezone

import pytest

from app.extensions import db
from app.models.types import UTCDateTime
from sqlalchemy.dialects.sqlite import dialect as sqlite_dialect


def test_every_model_table_has_created_at_and_mutable_tables_have_updated_at(
    app,
) -> None:
    mutable_tables = {
        "organisations",
        "users",
        "sites",
        "video_sources",
        "video_assets",
        "processing_jobs",
        "worker_tasks",
        "evidence_deletion_requests",
        "worker_heartbeats",
        "incidents",
        "rules",
    }

    for table in db.metadata.tables.values():
        assert "created_at" in table.c, table.name
        if table.name in mutable_tables:
            assert "updated_at" in table.c, table.name
        for column in table.columns:
            if column.name.endswith("_at") or column.name in {"captured_at", "last_seen"}:
                assert isinstance(column.type, UTCDateTime), (table.name, column.name)


def test_utc_datetime_normalizes_offsets_and_rejects_naive_values() -> None:
    timestamp_type = UTCDateTime()
    offset_value = datetime(
        2026, 12, 3, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)),
    )

    stored_value = timestamp_type.process_bind_param(offset_value, sqlite_dialect())

    assert stored_value == datetime(2026, 12, 3, 4, 30)
    with pytest.raises(ValueError, match="timezone information"):
        timestamp_type.process_bind_param(datetime(2026, 12, 3, 10, 0), sqlite_dialect())
