from alembic import context
from app.database import Base, engine
from app import models  # Register table metadata.

target_metadata = Base.metadata

if context.is_offline_mode():
    context.configure(url=engine.url.render_as_string(hide_password=False), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        is_sqlite = engine.dialect.name == "sqlite"
        if is_sqlite:
            # Batch migrations rebuild tables. Check references only after the schema change.
            connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
            connection.commit()
        context.configure(connection=connection, target_metadata=target_metadata,
                          render_as_batch=is_sqlite, transactional_ddl=True)
        with context.begin_transaction():
            # Python's SQLite driver may defer BEGIN past DDL. Keep schema changes,
            # their data backfill and the Alembic version update in one transaction.
            if is_sqlite and not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            elif engine.dialect.name == "postgresql":
                # Several serverless instances may start at once; only one migrates.
                connection.exec_driver_sql("SELECT pg_advisory_xact_lock(5133637)")
            context.run_migrations()
        if is_sqlite:
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
            connection.commit()
