import pytest

from onboarder.mapping import match_columns, name_similarity
from onboarder.schema import Field

EMAIL = Field("email", "email")


@pytest.mark.parametrize("header", ["EMAIL", "E-mail", "email_address", "Mail"])
def test_same_meaning_scores_high(header):
    assert name_similarity(header, EMAIL) > 0.8


def test_a_qualifier_changes_the_meaning():
    assert name_similarity("Manager Email", EMAIL) < 0.7


def test_someone_elses_email_is_only_a_suggestion():
    (match,) = match_columns({"Manager Email": ["a@example.com"]}, [EMAIL])
    assert (match.column, match.status) == ("Manager Email", "review")


def test_values_veto_a_matching_header():
    columns = {"Email": ["yes", "no"], "Contact": ["a@example.com", "b@example.com"]}
    (match,) = match_columns(columns, [EMAIL])
    assert match.column == "Contact"


def test_enum_values_identify_a_column_with_a_useless_header():
    plan = Field("plan", "enum", values=("Starter", "Team"))
    (match,) = match_columns({"X7": ["Team", "Starter", "team"]}, [plan])
    assert match.status == "accepted"


def test_two_equally_good_columns_need_a_person():
    columns = {"Email": ["a@example.com"], "E-mail": ["b@example.com"]}
    (match,) = match_columns(columns, [EMAIL])
    assert match.status == "review"
    assert "too close" in match.reason


def test_optional_field_is_missing_only_when_nothing_could_hold_it():
    fields = [EMAIL, Field("balance", "decimal")]
    statuses = [m.status for m in match_columns({"Email": ["a@example.com"]}, fields)]
    assert statuses == ["accepted", "missing"]
