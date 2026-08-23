from rca_common.drainx import TemplateMinerFacade, mask_message, template_id_for


def test_mask_message_stabilizes_parameters():
    a = mask_message("user 42 paid 99 usd for order 7f3e")
    b = mask_message("user 1337 paid 5 usd for order 9a2b")
    assert a == b
    assert "<NUM>" in a


def test_mask_quoted_strings_and_ips():
    masked = mask_message("connect to 'db-prod-1' at 10.0.0.12:5432 failed")
    assert "<STR>" in masked
    assert "<IP>" in masked


def test_fallback_miner_clusters_variants():
    miner = TemplateMinerFacade()  # no persistence; drain3 used if installed
    id_a, template_a = miner.add("payment: simulated internal failure (mode=errors, rate=0.8)")
    id_b, template_b = miner.add("payment: simulated internal failure (mode=errors, rate=0.9)")
    assert template_a == template_b
    assert id_a == id_b


def test_different_failures_get_different_templates():
    miner = TemplateMinerFacade()
    _id_a, template_a = miner.add("order: downstream call to payment failed after 9000ms")
    _id_b, template_b = miner.add("auth: token validation rejected user")
    assert template_a != template_b


def test_template_id_is_stable_and_short():
    tid = template_id_for("some template")
    assert len(tid) == 16
    assert tid == template_id_for("some template")
