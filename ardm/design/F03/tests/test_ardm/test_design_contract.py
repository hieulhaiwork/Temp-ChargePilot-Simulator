from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCUMENTS = tuple(ROOT.glob("*.md"))
TEXT = "\n".join(path.read_text(encoding="utf-8") for path in DOCUMENTS)

AC_IDS = tuple(f"F03-AC-{number:02d}" for number in range(1, 11))
TEST_IDS = (
    *(f"ARDM-QG03-T{number:02d}" for number in range(1, 11)),
    *(f"ARDM-QG04-T{number:02d}" for number in range(1, 6)),
    *(f"ARDM-QG05-T{number:02d}" for number in range(1, 6)),
    *(f"ARDM-QG06-T{number:02d}" for number in range(1, 7)),
    "ARDM-HZ2-T01",
    "ARDM-HZ5-T01",
    "ARDM-R5-HZ-B1",
    "ARDM-R5-HZ-B2",
    "ARDM-R5-RC11",
    "ARDM-W0C-R2-01",
    "ARDM-W0C-R2-02",
    "ARDM-W0C-R2-03",
    "ARDM-W0C-R2-04",
    "ARDM-W0C-R2-06",
    "ARDM-W0C-CE5",
    "ARDM-W0C-CE7",
)


def test_every_assigned_acceptance_criterion_is_traced() -> None:
    missing = [criterion for criterion in AC_IDS if criterion not in TEXT]
    assert not missing, f"Thiếu acceptance criterion: {missing}"


def test_every_assigned_test_id_has_an_oracle() -> None:
    verification = (ROOT / "VERIFICATION.md").read_text(encoding="utf-8")
    missing = [test_id for test_id in TEST_IDS if f"| {test_id} |" not in verification]
    assert not missing, f"Thiếu oracle cho test ID: {missing}"


def test_locked_g1_values_and_fail_closed_rules_are_explicit() -> None:
    required = (
        "horizon 720 phút",
        "lead 15 phút",
        "dwell AC 840 phút, DC 180 phút",
        "TTL 300 giây",
        "tối đa 800 ms",
        "tổng tối đa 2400 ms",
        "FEASIBLE chỉ khi có robust witness",
        "INDETERMINATE(RUNTIME_LAG)",
        "INDETERMINATE(SNAPSHOT_STALE)",
        "OCCUPANCY_POLICY_GAP",
    )
    missing = [rule for rule in required if rule not in TEXT]
    assert not missing, f"Thiếu giá trị/quy tắc G1: {missing}"


def test_design_forbids_rollout_under_site_lock() -> None:
    algorithm = (ROOT / "ALGORITHM.md").read_text(encoding="utf-8")
    forbidden_under_lock = (
        "Không gọi C-03, runtime catch-up, solver, fork hay alternative generator trong transaction này"
    )
    assert forbidden_under_lock in algorithm
    assert "compare và write nằm trong **cùng critical section**" in algorithm


def test_api_feasible_mapping_is_unambiguous() -> None:
    contracts = (ROOT / "CONTRACTS.md").read_text(encoding="utf-8")
    assert "`ScheduleProposal.feasible` được gán duy nhất bằng `verdict == FEASIBLE`" in contracts
    assert "INDETERMINATE thành HTTP success có nghĩa cam kết" in contracts
