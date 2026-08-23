from rca_common.graph import KNOWN_SERVICES, downstream, upstream


def test_graph_directions():
    assert downstream("order") == ["payment", "inventory", "auth"]
    assert upstream("payment") == ["order"]
    assert downstream("auth") == []
    assert set(KNOWN_SERVICES) == {"order", "payment", "inventory", "auth"}
