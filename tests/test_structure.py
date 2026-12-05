"""Guards for the one-module-per-domain layout."""

import importlib
import inspect
import pkgutil

import openads.data.models as db_models
from openads.data.models import Base


def test_every_table_is_registered_in_package():
    """A table module missing from data/models/__init__.py would be skipped by create_all."""
    missing = []
    for info in pkgutil.iter_modules(db_models.__path__):
        module = importlib.import_module(f"{db_models.__name__}.{info.name}")
        for name, obj in inspect.getmembers(module, inspect.isclass):
            is_table = issubclass(obj, Base) and obj is not Base and obj.__module__ == module.__name__
            if is_table and name not in db_models.__all__:
                missing.append(f"{info.name}.{name}")
    assert not missing, f"Add to openads/data/models/__init__.py: {missing}"


def test_metadata_has_campaign_table():
    assert "campaign_snapshots" in Base.metadata.tables
