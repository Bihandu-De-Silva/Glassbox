"""The package contains the modules from section 4.3 of the spec, and no others."""

import importlib
import pkgutil

import glassbox

MODULES = {
    "api",
    "audit",
    "config",
    "data",
    "domain",
    "explain",
    "fairness",
    "features",
    "letters",
    "modeling",
    "monitoring",
    "policy",
    "store",
    "ui",
}


def test_every_specified_module_exists_and_states_its_purpose() -> None:
    packages = {module.name for module in pkgutil.iter_modules(glassbox.__path__) if module.ispkg}

    assert packages == MODULES
    for name in packages:
        assert importlib.import_module(f"glassbox.{name}").__doc__
