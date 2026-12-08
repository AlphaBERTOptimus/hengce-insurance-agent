import sys
from pathlib import Path

from insurance_assistant.family.gap import round_up_100k as family_round

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-test"))
from hengce_core.gap import round_up_100k as local_round  # noqa: E402

# 金额单位是元：0、4 万、10 万、14 万、15 万。
CASES = (
    (0, 0),
    (40_000, 100_000),
    (100_000, 100_000),
    (140_000, 200_000),
    (150_000, 200_000),
    (-5, 0),
)


def test_both_packages_ceil_coverage_to_100k():
    for amount, expected in CASES:
        assert family_round(amount) == expected
        assert local_round(amount) == expected
        assert family_round(amount) == local_round(amount)
