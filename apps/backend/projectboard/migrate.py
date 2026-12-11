"""Apply the deployment schema and provision its least-privilege application role."""

import os

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy.engine import make_url

RUNTIME_ROLE = "projectboard_app"


def configure_runtime(connection, password: str):
    role = sql.Identifier(RUNTIME_ROLE)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext('projectboard_app_role'))")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = %s)", (RUNTIME_ROLE,))
        exists = cursor.fetchone()[0]
        action = sql.SQL("ALTER ROLE") if exists else sql.SQL("CREATE ROLE")
        cursor.execute(sql.SQL(
            "{} {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD {}"
        ).format(action, role, sql.Literal(password)))
        cursor.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
        cursor.execute(sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(role))
        cursor.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}").format(role))
        cursor.execute(sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(role))
        cursor.execute(sql.SQL("REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM {}").format(role))


def main():
    admin_url = make_url(os.environ["DATABASE_URL"])
    password = os.environ["POSTGRES_RUNTIME_PASSWORD"]
    if len(password) < 20 or admin_url.password == password:
        raise SystemExit("Set a distinct PostgreSQL application password with at least 20 characters")
    command.upgrade(Config("alembic.ini"), "head")
    try:
        with psycopg.connect(admin_url.set(drivername="postgresql").render_as_string(hide_password=False)) as connection:
            configure_runtime(connection, password)
    except psycopg.Error as error:
        raise SystemExit(f"PostgreSQL application role setup failed ({error.sqlstate or 'connection error'})") from None


if __name__ == "__main__":
    main()
