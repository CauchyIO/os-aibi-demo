"""The Unity Catalog secret read of a job (CAU-2155 AC5).

`dbutils.secrets.get(catalog=, schema=, key=)`, the value never in an error.
"""

from typing import Any

import pytest

from bookdesk.model import ModelError
from bookdesk.model.secrets import read_uc_secret_in_job

pytestmark = pytest.mark.unit

VALUE = "sk-test-value-not-a-key"


class FakeSecrets:
    def __init__(self, value: Any = VALUE, error: Exception | None = None) -> None:
        self.value = value
        self.error = error
        self.calls: list[dict[str, str]] = []

    def get(self, **kwargs: str) -> Any:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.value


class FakeDbutils:
    def __init__(self, secrets: FakeSecrets) -> None:
        self.secrets = secrets


def test_reads_the_secret_by_catalog_schema_and_key() -> None:
    secrets = FakeSecrets()
    assert read_uc_secret_in_job("book_desk_cauchy.secrets.anthropic_api_key", FakeDbutils(secrets)) == VALUE
    assert secrets.calls == [{"catalog": "book_desk_cauchy", "schema": "secrets", "key": "anthropic_api_key"}]


@pytest.mark.parametrize("name", ["anthropic_api_key", "secrets.anthropic_api_key", "a..b", "a.b.c.d"])
def test_refuses_a_name_without_three_parts(name: str) -> None:
    with pytest.raises(ModelError, match="three parts"):
        read_uc_secret_in_job(name, FakeDbutils(FakeSecrets()))


def test_an_error_names_the_secret_and_its_type_and_never_the_value() -> None:
    secrets = FakeSecrets(error=RuntimeError(f"denied, value was {VALUE}"))
    with pytest.raises(ModelError) as caught:
        read_uc_secret_in_job("book_desk_cauchy.secrets.anthropic_api_key", FakeDbutils(secrets))
    message = str(caught.value)
    assert "book_desk_cauchy.secrets.anthropic_api_key" in message and "RuntimeError" in message
    assert VALUE not in message and caught.value.__cause__ is None


def test_an_empty_value_is_an_error() -> None:
    with pytest.raises(ModelError, match="returned no value"):
        read_uc_secret_in_job("book_desk_cauchy.secrets.anthropic_api_key", FakeDbutils(FakeSecrets(value="")))
