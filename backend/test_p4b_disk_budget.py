import pytest
from pipeline.verify_p4b_colorado import capped_disk_usage


def test_budget_includes_formatting_overhead_and_keeps_five_gb_free():
    # df used is below20GB here, but only4.9GB is free within the paid25GB cap.
    usage=capped_disk_usage('size used avail\n24427294720 19400000000 4900000000\n')
    assert usage['filesystem_used_bytes']<20_000_000_000
    assert usage['capacity_consumed_bytes']==20_100_000_000
    boundary=capped_disk_usage('24427294720 19400000000 5000000000')
    assert boundary['capacity_consumed_bytes']==20_000_000_000


def test_uncapped_host_filesystem_cannot_masquerade_as_capped_practice():
    with pytest.raises(ValueError,match='25GB'):
        capped_disk_usage('1000000000000 100000000000 900000000000')
