from rca_common.chatparse import parse_query
from rca_common.graph import find_services_in_text, neighborhood


def test_finds_service_in_question():
    parsed = parse_query("What happened to payment at 14:32?")
    assert parsed["services"] == ["payment"]
    assert parsed["when"] is not None
    assert parsed["when"].hour == 14 and parsed["when"].minute == 32


def test_no_services_no_time():
    parsed = parse_query("is everything fine?")
    assert parsed["services"] == []
    assert parsed["when"] is None
    assert parsed["minutes_window"] is None


def test_last_n_minutes_window():
    parsed = parse_query("show me auth issues over the last 30 minutes")
    assert parsed["services"] == ["auth"]
    assert parsed["minutes_window"] == 30


def test_word_boundary_matching():
    # "inventory" must not match inside other words and vice versa
    assert find_services_in_text("auth is slow") == ["auth"]
    assert find_services_in_text("ordering more pizza") == []
    assert find_services_in_text("PAYMENT down") == ["payment"]


def test_neighborhood_includes_both_directions():
    assert set(neighborhood("payment")) == {"payment", "order", "auth"}
    assert set(neighborhood("auth")) == {"auth", "order", "payment"}
