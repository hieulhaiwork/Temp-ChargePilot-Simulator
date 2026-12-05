# PROVENANCE: ported verbatim from src/optimizer/bbf.py @ f6c109d (sha256 d6da50e8a7ecf505ad47172d636308903faea53feb8366148930097e27fb1e53); PR-O4, see tests/test_optimizer/test_o2_port_provenance.py
"""Opt-in policy pack `bbf`: LAB2-BBF (lab2-0.2) — controlled integration, ADR-023. NOT enabled in production.

Policy LAB2-BBF = DC dispatch `llf` + AC dispatch `ac_bbf_exact_tail` (dispatch/bbf.py) + AC optimizer
`ac_lp_v2_taperfix2` (zones/ac_lp_taperfix.py) + DC optimizer `rolling_lp_rt` + coordinator `reclaim_share`, exactly the
composition of the frozen research registration (cycle2.py POLICIES "LAB2-BBF"; only the AC component KEYS are renamed
from the lab names `lab2_ac_bb_full` / `lab_ac_lp_taperfix2`). It runs under the RT3 decision deadline + Fallback E
machinery (registry.DEADLINE_POLICIES), like RT3-C2. Component parameters are the frozen defaults; the dispatch exposes
no tunable parameter (same as the frozen Registration), the LP keeps the ACConfigV2 parameter surface of the frozen one.

Registration is on demand only (POLICY_PACKS=bbf, services/runtime.enable_policy_packs); `Settings` refuses policy packs
in production. Rollback: unset POLICY_PACKS / LIVE_POLICY_ID (or planning.policy_id) ⇒ default registry, M3a live.
"""

from src.optimizer import registry
from src.optimizer.dispatch.bbf import VERSION, BBFDispatch
from src.optimizer.registry import PolicySpec, Registration
from src.optimizer.zones.ac_lp_taperfix import VERSION as TAPERFIX_VERSION
from src.optimizer.zones.ac_lp_taperfix import TaperFixLP
from src.optimizer.zones.ac_lp_v2 import ACConfigV2

BBF_DISPATCH = "ac_bbf_exact_tail"
TAPERFIX_OPTIMIZER = "ac_lp_v2_taperfix2"
POLICY_ID = "LAB2-BBF"


def _bbf_configure(params, scenario):
    # Frozen registration (cycle2._bb_reg(True)): no tunable parameter; metadata identical to the research run.
    return BBFDispatch(), {"parameters": {"full": True, "kpi_tol_kwh": 0.0}}


def _taperfix_configure(params, scenario):
    cfg = ACConfigV2(**{k: v for k, v in params.items()})
    return TaperFixLP(cfg), {"parameters": {"mode": "taper"}, "inner": "ac_rolling_lp_v2 (frozen RT3)"}


BBF_DISPATCH_REGISTRATION = Registration(BBFDispatch, version=VERSION, configure=_bbf_configure)
TAPERFIX_REGISTRATION = Registration(
    TaperFixLP,
    version=TAPERFIX_VERSION,
    parameters=tuple(ACConfigV2.__dataclass_fields__),
    configure=_taperfix_configure,
)

LAB2_BBF = PolicySpec(
    POLICY_ID,
    VERSION,
    "llf",
    TAPERFIX_OPTIMIZER,
    "rolling_lp_rt",
    "reclaim_share",
    "exact-tail over ALL waiting vehicles via bound-based elimination (controlled integration, ADR-023)",
    BBF_DISPATCH,
)


def register_bbf_policies() -> list[str]:
    """Idempotent: registers the BBF components and policy if missing; never overwrites an existing id."""
    registry.DISPATCH.setdefault(BBF_DISPATCH, BBF_DISPATCH_REGISTRATION)
    registry.OPTIMIZERS.setdefault(TAPERFIX_OPTIMIZER, TAPERFIX_REGISTRATION)
    if POLICY_ID not in registry.POLICIES:
        registry.register_policy(LAB2_BBF)
        registry.DEADLINE_POLICIES.add(POLICY_ID)
    return [POLICY_ID]


def unregister_bbf_policies() -> None:
    registry.unregister_policy(POLICY_ID)
    registry.DISPATCH.pop(BBF_DISPATCH, None)
    registry.OPTIMIZERS.pop(TAPERFIX_OPTIMIZER, None)
