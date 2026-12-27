"""Read a YAML file into a typed model, with errors that say where to look."""

from collections.abc import Callable
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError


class ConfigError(ValueError):
    """A setting is missing or wrong. The message names the place and the key, not the value."""


def load_yaml[Model: BaseModel](path: Path, model: type[Model]) -> Model:
    """Read and check one file."""
    try:
        content = path.read_bytes()
    except OSError as error:
        raise ConfigError(f"{path}: cannot be read ({error.strerror})") from error
    return parse_yaml(content, model, str(path))


def parse_yaml[Model: BaseModel](content: bytes, model: type[Model], place: str) -> Model:
    """Check content that has already been read. `place` is what an error message names."""
    try:
        values = yaml.safe_load(content)
    except yaml.YAMLError as error:
        mark = error.problem_mark if isinstance(error, yaml.MarkedYAMLError) else None
        where = f", line {mark.line + 1}" if mark else ""
        raise ConfigError(f"{place}: not valid YAML{where}") from None
    try:
        return model.model_validate(values)
    except ValidationError as error:
        raise ConfigError(describe(error, place)) from None


def describe(error: ValidationError, place: str, rename: Callable[[str], str] = str) -> str:
    """One line per problem. Values are left out, because one of them may be a secret."""
    lines = []
    for problem in error.errors(include_input=False, include_url=False):
        key = ".".join(str(part) for part in problem["loc"])
        lines.append(": ".join([place, *([rename(key)] if key else []), problem["msg"]]))
    return "\n".join(lines)
