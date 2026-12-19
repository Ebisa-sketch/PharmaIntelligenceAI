from pathlib import Path
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.core.config import settings


def test_alembic_upgrade_and_downgrade(tmp_path: Path, monkeypatch):
    """Verifies Alembic migrations upgrade to head, downgrade, and re-upgrade cleanly."""
    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setattr(settings, "DATABASE_URL", db_url)

    backend_dir = Path(__file__).resolve().parent.parent
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "app" / "database" / "migrations"))

    command.upgrade(alembic_cfg, "head")
    engine = create_engine(db_url)
    tables_after_up = set(inspect(engine).get_table_names())
    assert "users" in tables_after_up
    assert "system_configurations" in tables_after_up
    assert "model_experiments" in tables_after_up
    assert "revoked_tokens" in tables_after_up
    assert "user_session_revocations" in tables_after_up
    assert "notification_reads" in tables_after_up

    inspector_up = inspect(engine)
    fac_cols_up = {c["name"] for c in inspector_up.get_columns("facilities")}
    med_cols_up = {c["name"] for c in inspector_up.get_columns("medicines")}
    assert "has_cold_chain" in fac_cols_up
    assert "storage_requirement" in med_cols_up

    command.downgrade(alembic_cfg, "0001_initial_schema")
    tables_after_down = set(inspect(engine).get_table_names())
    assert "system_configurations" not in tables_after_down
    assert "model_experiments" not in tables_after_down
    assert "revoked_tokens" not in tables_after_down
    assert "notification_reads" not in tables_after_down
    assert "has_cold_chain" not in {c["name"] for c in inspect(engine).get_columns("facilities")}

    command.upgrade(alembic_cfg, "head")
    tables_final = set(inspect(engine).get_table_names())
    assert "system_configurations" in tables_final
    assert "model_experiments" in tables_final
    assert "revoked_tokens" in tables_final
    assert "user_session_revocations" in tables_final
    assert "notification_reads" in tables_final
    assert "has_cold_chain" in {c["name"] for c in inspect(engine).get_columns("facilities")}
    assert "storage_requirement" in {c["name"] for c in inspect(engine).get_columns("medicines")}

    from sqlalchemy import text
    import pytest

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audit_logs (action, entity_type, entity_id, details, timestamp, created_at, updated_at) "
                "VALUES ('MIGRATION_TEST', 'AuditLog', '1', 'ok', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        with pytest.raises(Exception, match="immutable"):
            conn.execute(text("UPDATE audit_logs SET action = 'TAMPERED' WHERE action = 'MIGRATION_TEST'"))
        with pytest.raises(Exception, match="immutable"):
            conn.execute(text("DELETE FROM audit_logs WHERE action = 'MIGRATION_TEST'"))

    engine.dispose()
