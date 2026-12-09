import importlib
import pkgutil
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlmodel import SQLModel

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
import app.models
from app.dependencies import get_settings, get_sql_db_uri

# Import every model module, so all tables are registered on SQLModel.metadata.
# (app/models/__init__.py is empty, so `from app.models import *` imports none)
for module in pkgutil.iter_modules(app.models.__path__):
    importlib.import_module(f"app.models.{module.name}")

target_metadata = SQLModel.metadata


def database_url() -> str:
    """The app's database, or the one given with `alembic -x db_url=...`."""
    return context.get_x_argument(as_dictionary=True).get("db_url") or (
        get_sql_db_uri()
    )


def connect_args() -> dict[str, str]:
    """Set the search_path to the app's schema, as the app's engine does.

    The database role's default search_path may not include it, and then
    nothing can be created ("no schema has been selected to create in").
    With `-x db_url=...` the app settings may not exist: give the schema with
    `-x schema=...`, or the role's default is used.
    """
    x_args = context.get_x_argument(as_dictionary=True)
    schema = x_args.get("schema")
    if schema is None and "db_url" not in x_args:
        schema = get_settings().apl_golf_league_api_database_schema
    return {"options": f"-c search_path={schema}"} if schema else {}


print(f"Alembic sees {len(target_metadata.tables)} tables")

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_server_default=True,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = engine_from_config(
        {"sqlalchemy.url": database_url()},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args(),
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_server_default=True,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
