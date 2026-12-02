"""  
Tests for RFC-008: Memory Salience & Spacing Effects.

Covers: memory_salience, memory_spacing, tiered_decay, config YAML apply.

Run: pytest tests/test_rfc008_salience_spacing.py -v
"""

import math
import pytest
from datetime import datetime, timedelta

from zettelforge.config import ZettelForgeConfig, _apply_yaml
from zettelforge.memory_salience import (
    SalienceConfig,
    cosine_similarity,
    compute_distinctiveness,
    compute_signal_weight,
    compute_isolation,
    compute_salience_score,
)
from zettelforge.memory_spacing import (
    SpacingConfig,
    reinforce,
    memory_strength,
    should_reinforce,
    spacing_interval_days,
    decay_strength,
)
from zettelforge.tiered_decay import (
    MemoryTier,
    DecayConfig,
    compute_tier,
    tier_multiplier,
    is_excluded,
    recompute_all_tiers,
    tier_distribution,
    TIER_MULTIPLIERS,
)
from zettelforge.note_schema import MemoryNote


# ── Fixtures ──────────────────────────────────────────────────────────────────


def make_note(
    created_at: str | None = None,
    last_accessed: str | None = None,
    reinforcement_counter: int = 0,
    salience_score: float = 0.5,
    memory_tier: str = "warm",
) -> MemoryNote:
    """Build a minimal MemoryNote for testing.

    All RFC-008 fields (reinforcement_counter, salience_score, memory_tier)
    live inside Metadata.  The top-level content.source_type, content.source_ref,
    and embedding fields are required by the schema.
    """
    # Use naive UTC to match zettelforge.tiered_decay._note_age_days which uses datetime.utcnow()
    now = datetime.utcnow().isoformat()
    created = created_at or now

    return MemoryNote(
        id="test-note-1",
        created_at=created,
        updated_at=now,
        content={
            "raw": "APT29 campaign targeting government agencies.",
            "source_type": "observation",
            "source_ref": "test:note-1",
        },
        metadata={
            "domain": "cti",
            "confidence": 0.85,
            "reinforcement_counter": reinforcement_counter,
            "salience_score": salience_score,
            "memory_tier": memory_tier,
            "last_accessed": last_accessed,
        },
        semantic={
            "entities": ["APT29"],
            "context": "nation-state espionage",
            "keywords": ["APT29", "espionage"],
            "tags": ["nation-state"],
        },
        embedding={
            "vector": [0.1] * 768,
            "dimensions": 768,
        },
    )


# =============================================================================
# memory_salience - cosine_similarity
# =============================================================================

class TestCosineSimilarity:
    def test_identical_vectors(self):
        assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0

    def test_orthogonal_vectors(self):
        sim = cosine_similarity([1.0, 0.0], [0.0, 1.0])
        assert abs(sim) < 1e-9

    def test_opposite_vectors(self):
        assert cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == -1.0

    def test_empty_vectors(self):
        assert cosine_similarity([], []) == 0.0

    def test_mismatched_length(self):
        assert cosine_similarity([1.0, 0.0], [1.0, 0.0, 0.5]) == 0.0

    def test_normalized_result(self):
        sim = cosine_similarity([0.6, 0.8], [0.6, 0.8])
        assert 0.999 < sim < 1.001


# =============================================================================
# memory_salience - compute_distinctiveness
# =============================================================================

class TestComputeDistinctiveness:
    def _emb(self, v: float) -> list[float]:
        return [v]

    def test_single_identical_embedding_is_not_distinctive(self):
        """One corpus note that is identical to this one → avg_sim=1.0 → distinctiveness=0.0."""
        assert compute_distinctiveness([0.5], [[0.5]]) == 0.0

    def test_empty_corpus_returns_05(self):
        """No corpus embeddings → no comparison possible → neutral 0.5."""
        assert compute_distinctiveness([0.5], []) == 0.5

    def test_identical_embeddings_low_distinctiveness(self):
        """High avg similarity → low distinctiveness."""
        emb = [1.0, 0.0]
        corpus = [[1.0, 0.0], [1.0, 0.0], [1.0, 0.0]]
        d = compute_distinctiveness(emb, corpus)
        assert d < 0.1  # near-identical

    def test_dissimilar_embeddings_high_distinctiveness(self):
        """Low avg similarity → high distinctiveness."""
        emb = [1.0, 0.0]
        # All orthogonal to emb
        corpus = [[0.0, 1.0], [0.0, 1.0], [0.0, 1.0]]
        d = compute_distinctiveness(emb, corpus)
        assert d > 0.9  # highly distinctive

    def test_partial_similarity(self):
        """One identical, one orthogonal → avg_sim=0.5 → distinctiveness=0.5."""
        d1 = compute_distinctiveness([1.0, 0.0], [[1.0, 0.0], [0.0, 1.0]])
        # Both orthogonal to note → avg_sim=0.0 → distinctiveness=1.0
        d2 = compute_distinctiveness([1.0, 0.0], [[0.0, 1.0], [0.0, 1.0]])
        assert d1 == 0.5
        assert d2 == 1.0


# =============================================================================
# memory_salience - compute_signal_weight
# =============================================================================

class TestComputeSignalWeight:
    def test_threat_actor_highest_priority(self):
        s = compute_signal_weight("threat_actor", confidence=0.9)
        assert s == pytest.approx(0.9)  # 1.0 × 0.9 × 1.0

    def test_malware_high_priority(self):
        s = compute_signal_weight("malware", confidence=0.9)
        assert s == pytest.approx(0.81)  # 0.9 × 0.9 × 1.0

    def test_generic_low_priority(self):
        s = compute_signal_weight("generic", confidence=0.5)
        assert s == pytest.approx(0.15)  # 0.3 × 0.5 × 1.0

    def test_analyst_flagged_bonus(self):
        unflagged = compute_signal_weight("generic", confidence=0.5)
        flagged = compute_signal_weight("generic", confidence=0.5, analyst_flagged=True)
        assert flagged > unflagged
        assert flagged == pytest.approx(0.18)  # 0.3 × 0.5 × 1.2

    def test_confidence_scaling(self):
        low = compute_signal_weight("threat_actor", confidence=0.5)
        high = compute_signal_weight("threat_actor", confidence=1.0)
        assert high > low
        assert high == pytest.approx(1.0)  # capped at 1.0
        assert low == pytest.approx(0.5)

    def test_unknown_entity_type_defaults_to_generic(self):
        s = compute_signal_weight("totally_unknown_type", confidence=1.0)
        assert s == pytest.approx(0.3)


# =============================================================================
# memory_salience - compute_isolation
# =============================================================================

class TestComputeIsolation:
    def test_no_cluster_is_isolated(self):
        assert compute_isolation(None, 100, 1) == 1.0

    def test_singleton_cluster_is_isolated(self):
        assert compute_isolation("cluster-1", 100, 1) == 1.0

    def test_large_cluster_is_not_isolated(self):
        """If 99 of 99 other notes share cluster, it's not isolated."""
        d = compute_isolation("big-cluster", 100, 100)
        assert d == pytest.approx(0.0)

    def test_small_cluster_is_somewhat_isolated(self):
        """Cluster of 2 in corpus of 10: 1/9 other notes share it."""
        d = compute_isolation("small-cluster", 10, 2)
        assert 0 < d < 1.0

    def test_total_notes_of_one(self):
        assert compute_isolation("only-note", 1, 1) == 1.0


# =============================================================================
# memory_salience - compute_salience_score
# =============================================================================

class TestComputeSalienceScore:
    def _cfg(self, **kw) -> SalienceConfig:
        return SalienceConfig(**kw)

    def test_disabled_returns_05(self):
        note_emb = [1.0, 0.0]
        score = compute_salience_score(
            note_emb, [[0.0, 1.0]],
            "threat_actor", confidence=0.9,
            config=self._cfg(enabled=False),
        )
        assert score.score == 0.5

    def test_weights_sum_to_normalized_score(self):
        """With equal-weight config, score should be in [0,1]."""
        score = compute_salience_score(
            note_embedding=[1.0, 0.0],
            all_embeddings=[[0.0, 1.0]],
            entity_type="generic",
            confidence=1.0,
            config=self._cfg(distinctiveness_weight=0.4, signal_weight=0.4, isolation_weight=0.2),
        )
        assert 0.0 <= score.score <= 1.0

    def test_threat_actor_high_signal(self):
        s = compute_salience_score(
            [1.0, 0.0], [[0.5, 0.5]],
            "threat_actor", confidence=0.9,
        )
        assert s.signal_weight > 0.8  # threat_actor × 0.9 × 1.0

    def test_analyst_flagged_higher_than_unflagged(self):
        base_emb = [1.0, 0.0]
        base_embs = [[0.0, 1.0], [0.0, 1.0]]
        unflagged = compute_salience_score(base_emb, base_embs, "generic", confidence=0.5)
        flagged = compute_salience_score(base_emb, base_embs, "generic", confidence=0.5, analyst_flagged=True)
        assert flagged.score > unflagged.score

    def test_returns_all_components(self):
        score = compute_salience_score(
            [1.0, 0.0], [[0.5, 0.5]],
            "malware", confidence=0.8,
        )
        assert hasattr(score, "score")
        assert hasattr(score, "distinctiveness")
        assert hasattr(score, "signal_weight")
        assert hasattr(score, "isolation")
        assert hasattr(score, "computed_at")

    def test_score_bounded_0_to_1(self):
        """Score should never exceed [0, 1] regardless of inputs."""
        for _ in range(50):
            s = compute_salience_score(
                [0.1 * i for i in range(10)],
                [[0.1 * i for i in range(10)] for _ in range(20)],
                "threat_actor",
                confidence=0.99,
                analyst_flagged=True,
            )
            assert 0.0 <= s.score <= 1.0


# =============================================================================
# memory_spacing - memory_strength
# =============================================================================

class TestMemoryStrength:
    def _cfg(self, **kw) -> SpacingConfig:
        return SpacingConfig(**kw)

    def test_disabled_returns_max(self):
        note = make_note()
        note.metadata.reinforcement_counter = 10
        assert memory_strength(note, self._cfg(enabled=False)) == 1.0

    def test_decay_over_time(self):
        """Strength decreases as note ages."""
        note_old = make_note(
            created_at=(datetime.utcnow() - timedelta(days=30)).isoformat(),
        )
        note_new = make_note(
            created_at=datetime.utcnow().isoformat(),
        )
        old_str = memory_strength(note_old, self._cfg(half_life_days=30, decay_rate=0.02))
        new_str = memory_strength(note_new, self._cfg(half_life_days=30, decay_rate=0.02))
        assert new_str > old_str

    def test_reinforcement_boosts_strength(self):
        """Higher counter → higher strength (with diminishing returns)."""
        cfg = self._cfg(half_life_days=30, decay_rate=0.02, reinforcement_factor=0.1)
        note = make_note(created_at=(datetime.utcnow() - timedelta(days=10)).isoformat())

        note.metadata.reinforcement_counter = 0
        s0 = memory_strength(note, cfg)
        note.metadata.reinforcement_counter = 4
        s4 = memory_strength(note, cfg)
        note.metadata.reinforcement_counter = 16
        s16 = memory_strength(note, cfg)

        assert s4 > s0
        assert s16 > s4
        # Diminishing returns: 4→16 (12 step) adds less than 0→4 (4 step)
        assert (s4 - s0) > (s16 - s4)

    def test_never_exceeds_max_strength(self):
        note = make_note()
        note.metadata.reinforcement_counter = 1000
        s = memory_strength(note, self._cfg(max_strength=1.0))
        assert s <= 1.0

    def test_decay_rate_formula(self):
        """Verify e^(-decay_rate × days) formula at known points."""
        # decay_rate=0.02, 30 days: e^(-0.6) ≈ 0.5488
        result = decay_strength(1.0, 30.0, 0.02)
        assert result == pytest.approx(math.exp(-0.6), rel=1e-3)


# =============================================================================
# memory_spacing - should_reinforce
# =============================================================================

class TestShouldReinforce:
    def _cfg(self, **kw) -> SpacingConfig:
        return SpacingConfig(half_life_days=30, reinforcement_threshold=3, **kw)

    def test_disabled_never_reinforces(self):
        note = make_note()
        assert should_reinforce(note, self._cfg(enabled=False)) is False

    def test_first_access_should_reinforce(self):
        """Never accessed → should reinforce."""
        note = make_note(last_accessed=None)
        assert should_reinforce(note, self._cfg()) is True

    def test_recent_access_should_not_reinforce(self):
        """Accessed 1 day ago with counter=0: interval = 30 days → no reinforce."""
        note = make_note(
            last_accessed=(datetime.utcnow() - timedelta(days=1)).isoformat(),
            reinforcement_counter=0,
        )
        assert should_reinforce(note, self._cfg()) is False

    def test_counter_shrinks_interval(self):
        """Higher counter → shorter interval →reinforce fires sooner."""
        note_new = make_note(
            last_accessed=(datetime.utcnow() - timedelta(days=5)).isoformat(),
            reinforcement_counter=0,
        )
        note_old = make_note(
            last_accessed=(datetime.utcnow() - timedelta(days=5)).isoformat(),
            reinforcement_counter=9,
        )
        # counter=0, interval=30d → 5d not enough
        # counter=9, interval=30/10=3d → 5d is enough
        assert should_reinforce(note_new, self._cfg()) is False
        assert should_reinforce(note_old, self._cfg()) is True

    def test_interval_floors_at_1_day(self):
        """Very high counter → interval floors at 1 day."""
        note = make_note(
            last_accessed=(datetime.utcnow() - timedelta(hours=12)).isoformat(),
            reinforcement_counter=1000,
        )
        # interval = 30/(1+1000) ≈ 0.03 → floored to 1 day; 12h < 1d → False
        assert should_reinforce(note, self._cfg()) is False


# =============================================================================
# memory_spacing - spacing_interval_days
# =============================================================================

class TestSpacingIntervalDays:
    def _cfg(self, **kw) -> SpacingConfig:
        return SpacingConfig(half_life_days=30, **kw)

    def test_counter_zero_returns_half_life(self):
        note = make_note(reinforcement_counter=0)
        assert spacing_interval_days(note, self._cfg()) == 30.0

    def test_counter_decreases_interval(self):
        note0 = make_note(reinforcement_counter=0)
        note3 = make_note(reinforcement_counter=3)
        note9 = make_note(reinforcement_counter=9)
        assert spacing_interval_days(note0, self._cfg()) > spacing_interval_days(note3, self._cfg())
        assert spacing_interval_days(note3, self._cfg()) > spacing_interval_days(note9, self._cfg())

    def test_interval_floors_at_1(self):
        note = make_note(reinforcement_counter=999)
        assert spacing_interval_days(note, self._cfg()) == 1.0


# =============================================================================
# memory_spacing - reinforce
# =============================================================================

class TestReinforce:
    def test_increments_counter(self):
        note = make_note(reinforcement_counter=2)
        reinforce(note)
        assert note.metadata.reinforcement_counter == 3

    def test_updates_last_accessed(self):
        note = make_note(last_accessed=None)
        before = datetime.utcnow()
        reinforce(note)
        after = datetime.utcnow()
        assert note.metadata.last_accessed is not None
        accessed = datetime.fromisoformat(note.metadata.last_accessed)
        assert before <= accessed <= after


# =============================================================================
# tiered_decay - compute_tier
# =============================================================================

class TestComputeTier:
    def _cfg(self, **kw) -> DecayConfig:
        return DecayConfig(
            hot_threshold=3,
            hot_max_age_days=7,
            warm_threshold_days=30,
            frozen_threshold_days=90,
            relevance_freeze_threshold=0.1,
            **kw,
        )

    def test_disabled_returns_warm(self):
        note = make_note(reinforcement_counter=0)
        assert compute_tier(note, self._cfg(enabled=False)) == MemoryTier.WARM

    def test_hot_requires_confirmations_and_recency(self):
        note = make_note(
            reinforcement_counter=3,
            salience_score=0.5,
            last_accessed=(datetime.utcnow() - timedelta(days=2)).isoformat(),
            created_at=(datetime.utcnow() - timedelta(days=2)).isoformat(),
        )
        assert compute_tier(note, self._cfg()) == MemoryTier.HOT

    def test_hot_requires_both_conditions(self):
        """Sufficient confirmations but too old → not HOT."""
        note = make_note(
            reinforcement_counter=3,
            salience_score=0.5,
            last_accessed=(datetime.utcnow() - timedelta(days=14)).isoformat(),
            created_at=(datetime.utcnow() - timedelta(days=14)).isoformat(),
        )
        # 14d > hot_max_age_days(7) → too old for HOT
        assert compute_tier(note, self._cfg()) != MemoryTier.HOT

    def test_warm_tier(self):
        note = make_note(
            reinforcement_counter=1,
            salience_score=0.5,
            last_accessed=(datetime.utcnow() - timedelta(days=5)).isoformat(),
            created_at=(datetime.utcnow() - timedelta(days=5)).isoformat(),
        )
        assert compute_tier(note, self._cfg()) == MemoryTier.WARM

    def test_cold_tier(self):
        note = make_note(
            reinforcement_counter=0,
            salience_score=0.5,
            last_accessed=(datetime.utcnow() - timedelta(days=60)).isoformat(),
            created_at=(datetime.utcnow() - timedelta(days=60)).isoformat(),
        )
        assert compute_tier(note, self._cfg()) == MemoryTier.COLD

    def test_frozen_by_age(self):
        note = make_note(
            reinforcement_counter=0,
            salience_score=0.5,
            last_accessed=(datetime.utcnow() - timedelta(days=120)).isoformat(),
            created_at=(datetime.utcnow() - timedelta(days=120)).isoformat(),
        )
        assert compute_tier(note, self._cfg()) == MemoryTier.FROZEN

    def test_frozen_by_low_salience(self):
        """High-age but adequate salience → still frozen by relevance."""
        note = make_note(
            reinforcement_counter=0,
            salience_score=0.05,  # below 0.1 threshold
            last_accessed=(datetime.utcnow() - timedelta(days=120)).isoformat(),
            created_at=(datetime.utcnow() - timedelta(days=120)).isoformat(),
        )
        # Would be WARM by age (120d < 90d? no, 120 > 90) → FROZEN by age
        # But also frozen by relevance
        assert compute_tier(note, self._cfg()) == MemoryTier.FROZEN

    def test_low_salience_without_age_still_frozen(self):
        """Recent note but below relevance threshold → frozen."""
        note = make_note(
            reinforcement_counter=0,
            salience_score=0.05,
            last_accessed=datetime.utcnow().isoformat(),
            created_at=datetime.utcnow().isoformat(),
        )
        assert compute_tier(note, self._cfg()) == MemoryTier.FROZEN

    def test_boundary_warm_vs_cold_gives_clear_answer(self):
        """Age just inside vs just outside warm_threshold_days should differ in tier.

        warm_threshold_days=30:
          30.001d → COLD (no longer < 30)
          29.999d → WARM (< 30)
        """
        cfg = self._cfg()

        warm_note = make_note(
            reinforcement_counter=0,
            salience_score=0.5,
            # ~29.9 days — clearly inside WARM
            last_accessed=(datetime.utcnow() - timedelta(days=29, hours=22)).isoformat(),
            created_at=(datetime.utcnow() - timedelta(days=29, hours=22)).isoformat(),
        )
        cold_note = make_note(
            reinforcement_counter=0,
            salience_score=0.5,
            # ~30.1 days — just outside WARM → COLD
            last_accessed=(datetime.utcnow() - timedelta(days=30, hours=2)).isoformat(),
            created_at=(datetime.utcnow() - timedelta(days=30, hours=2)).isoformat(),
        )

        assert compute_tier(warm_note, cfg) == MemoryTier.WARM
        assert compute_tier(cold_note, cfg) == MemoryTier.COLD


# =============================================================================
# tiered_decay - tier_multiplier
# =============================================================================

class TestTierMultiplier:
    def _cfg(self, **kw) -> DecayConfig:
        return DecayConfig(**kw)

    def test_hot_multiplier_is_1(self):
        assert tier_multiplier(MemoryTier.HOT) == 1.0

    def test_warm_multiplier_is_05(self):
        assert tier_multiplier(MemoryTier.WARM) == 0.5

    def test_cold_multiplier_is_01(self):
        assert tier_multiplier(MemoryTier.COLD) == 0.1

    def test_frozen_multiplier_is_zero(self):
        assert tier_multiplier(MemoryTier.FROZEN) == 0.0

    def test_disabled_config_returns_1(self):
        assert tier_multiplier(MemoryTier.FROZEN, self._cfg(enabled=False)) == 1.0


# =============================================================================
# tiered_decay - is_excluded
# =============================================================================

class TestIsExcluded:
    def test_frozen_is_excluded(self):
        assert is_excluded(MemoryTier.FROZEN) is True

    def test_warm_not_excluded(self):
        assert is_excluded(MemoryTier.WARM) is False

    def test_hot_not_excluded(self):
        assert is_excluded(MemoryTier.HOT) is False

    def test_cold_not_excluded(self):
        assert is_excluded(MemoryTier.COLD) is False


# =============================================================================
# tiered_decay - recompute_all_tiers
# =============================================================================

class TestRecomputeAllTiers:
    def _cfg(self, **kw) -> DecayConfig:
        return DecayConfig(
            hot_threshold=3,
            hot_max_age_days=7,
            warm_threshold_days=30,
            frozen_threshold_days=90,
            relevance_freeze_threshold=0.1,
            **kw,
        )

    def _note(self, counter: int, days_ago: int, salience: float = 0.5) -> MemoryNote:
        return make_note(
            reinforcement_counter=counter,
            salience_score=salience,
            last_accessed=(datetime.utcnow() - timedelta(days=days_ago)).isoformat(),
            created_at=(datetime.utcnow() - timedelta(days=days_ago)).isoformat(),
        )

    def test_hot_notes_sorted_first(self):
        hot = self._note(counter=5, days_ago=1)
        warm = self._note(counter=1, days_ago=5)
        cold = self._note(counter=0, days_ago=60)
        frozen = self._note(counter=0, days_ago=120)

        result = recompute_all_tiers([frozen, cold, warm, hot], self._cfg())
        tiers = [MemoryTier(n.metadata.memory_tier) for n in result]
        assert tiers[0] == MemoryTier.HOT

    def test_same_tier_sorted_by_salience(self):
        """HOT notes with higher salience rank first within tier."""
        n1 = self._note(counter=5, days_ago=1, salience=0.3)
        n2 = self._note(counter=5, days_ago=1, salience=0.9)
        result = recompute_all_tiers([n1, n2], self._cfg())
        tiers = [MemoryTier(n.metadata.memory_tier) for n in result]
        assert tiers == [MemoryTier.HOT, MemoryTier.HOT]
        # Both HOT; n2 (0.9) should come before n1 (0.3)
        saliences = [n.metadata.salience_score for n in result]
        assert saliences == [0.9, 0.3]

    def test_all_tiers_represented(self):
        notes = [
            self._note(counter=5, days_ago=1),   # HOT
            self._note(counter=1, days_ago=5),   # WARM
            self._note(counter=0, days_ago=60), # COLD
            self._note(counter=0, days_ago=120), # FROZEN
        ]
        result = recompute_all_tiers(notes, self._cfg())
        tiers = {MemoryTier(n.metadata.memory_tier) for n in result}
        assert tiers == {MemoryTier.HOT, MemoryTier.WARM, MemoryTier.COLD, MemoryTier.FROZEN}


# =============================================================================
# tiered_decay - tier_distribution
# =============================================================================

class TestTierDistribution:
    def _note(self, tier: str) -> MemoryNote:
        return make_note(memory_tier=tier)

    def test_counts_all_tiers(self):
        notes = [
            self._note("hot"),
            self._note("hot"),
            self._note("warm"),
            self._note("cold"),
            self._note("cold"),
            self._note("cold"),
            self._note("frozen"),
        ]
        dist = tier_distribution(notes)
        assert dist["hot"] == 2
        assert dist["warm"] == 1
        assert dist["cold"] == 3
        assert dist["frozen"] == 1

    def test_empty_returns_zeros(self):
        dist = tier_distribution([])
        assert all(v == 0 for v in dist.values())


# =============================================================================
# config - RFC-008 sections in _apply_yaml
# =============================================================================

class TestConfigRFC008Apply:
    def test_salience_section_applied(self):
        cfg = ZettelForgeConfig()
        _apply_yaml(cfg, {
            "salience": {
                "enabled": False,
                "distinctiveness_weight": 0.2,
            }
        })
        assert cfg.salience.enabled is False
        assert cfg.salience.distinctiveness_weight == 0.2
        # Unchanged fields stay at defaults
        assert cfg.salience.signal_weight == 0.4

    def test_spacing_section_applied(self):
        cfg = ZettelForgeConfig()
        _apply_yaml(cfg, {
            "spacing": {
                "enabled": True,
                "half_life_days": 60,
                "reinforcement_factor": 0.08,
            }
        })
        assert cfg.spacing.enabled is True
        assert cfg.spacing.half_life_days == 60
        assert cfg.spacing.reinforcement_factor == 0.08

    def test_decay_section_applied(self):
        cfg = ZettelForgeConfig()
        _apply_yaml(cfg, {
            "decay": {
                "enabled": True,
                "hot_threshold": 5,
                "hot_max_age_days": 14,
                "warm_threshold_days": 60,
                "frozen_threshold_days": 180,
            }
        })
        assert cfg.decay.enabled is True
        assert cfg.decay.hot_threshold == 5
        assert cfg.decay.hot_max_age_days == 14
        assert cfg.decay.warm_threshold_days == 60
        assert cfg.decay.frozen_threshold_days == 180

    def test_retrieval_weights_section_applied(self):
        cfg = ZettelForgeConfig()
        _apply_yaml(cfg, {
            "retrieval_weights": {
                "salience_weight": 0.8,
                "tier_hot_multiplier": 1.5,
                "tier_warm_multiplier": 0.6,
                "tier_cold_multiplier": 0.2,
                "tier_frozen_multiplier": 0.0,
            }
        })
        assert cfg.retrieval_weights.salience_weight == 0.8
        assert cfg.retrieval_weights.tier_hot_multiplier == 1.5
        assert cfg.retrieval_weights.tier_warm_multiplier == 0.6

    def test_all_rfc008_sections_applied_together(self):
        cfg = ZettelForgeConfig()
        _apply_yaml(cfg, {
            "salience": {"enabled": True, "distinctiveness_weight": 0.3},
            "spacing": {"enabled": True, "half_life_days": 45},
            "decay": {"enabled": True, "hot_threshold": 4},
            "retrieval_weights": {"salience_weight": 1.0},
        })
        assert cfg.salience.enabled is True
        assert cfg.spacing.half_life_days == 45
        assert cfg.decay.hot_threshold == 4
        assert cfg.retrieval_weights.salience_weight == 1.0

    def test_unknown_keys_ignored(self):
        """No AttributeError on unknown keys - they're silently ignored."""
        cfg = ZettelForgeConfig()
        _apply_yaml(cfg, {
            "salience": {"totally_fake_field": 999},
            "spacing": {"another_fake": "ignored"},
        })
        # Should not raise - unknown fields ignored
        assert cfg.salience.enabled is True  # default unchanged


class TestConfigRFC008Defaults:
    def test_salience_default_enabled(self):
        cfg = ZettelForgeConfig()
        assert cfg.salience.enabled is True
        assert cfg.salience.distinctiveness_weight == 0.4
        assert cfg.salience.signal_weight == 0.4
        assert cfg.salience.isolation_weight == 0.2

    def test_spacing_default_enabled(self):
        cfg = ZettelForgeConfig()
        assert cfg.spacing.enabled is True
        assert cfg.spacing.half_life_days == 30
        assert cfg.spacing.reinforcement_factor == 0.1
        assert cfg.spacing.decay_rate == 0.02
        assert cfg.spacing.reinforcement_threshold == 3

    def test_decay_default_enabled(self):
        cfg = ZettelForgeConfig()
        assert cfg.decay.enabled is True
        assert cfg.decay.hot_threshold == 3
        assert cfg.decay.hot_max_age_days == 7
        assert cfg.decay.warm_threshold_days == 30
        assert cfg.decay.frozen_threshold_days == 90
        assert cfg.decay.relevance_freeze_threshold == 0.1

    def test_retrieval_weights_defaults(self):
        cfg = ZettelForgeConfig()
        assert cfg.retrieval_weights.salience_weight == 0.5
        assert cfg.retrieval_weights.tier_hot_multiplier == 1.0
        assert cfg.retrieval_weights.tier_warm_multiplier == 0.5
        assert cfg.retrieval_weights.tier_cold_multiplier == 0.1
        assert cfg.retrieval_weights.tier_frozen_multiplier == 0.0


class TestTierConstants:
    def test_frozen_multiplier_is_zero(self):
        """FROZEN notes must be excluded from retrieval (multiplier = 0)."""
        assert TIER_MULTIPLIERS[MemoryTier.FROZEN] == 0.0

    def test_hot_is_highest_multiplier(self):
        """HOT should have the highest retrieval weight."""
        assert TIER_MULTIPLIERS[MemoryTier.HOT] == 1.0

    def test_tier_order(self):
        """HOT > WARM > COLD > FROZEN in multiplier value."""
        multipliers = {
            MemoryTier.HOT: TIER_MULTIPLIERS[MemoryTier.HOT],
            MemoryTier.WARM: TIER_MULTIPLIERS[MemoryTier.WARM],
            MemoryTier.COLD: TIER_MULTIPLIERS[MemoryTier.COLD],
            MemoryTier.FROZEN: TIER_MULTIPLIERS[MemoryTier.FROZEN],
        }
        assert multipliers[MemoryTier.HOT] > multipliers[MemoryTier.WARM]
        assert multipliers[MemoryTier.WARM] > multipliers[MemoryTier.COLD]
        assert multipliers[MemoryTier.COLD] > multipliers[MemoryTier.FROZEN]


class TestBlendedRetrieverRFC008:
    """Verify RFC-008 Phase 3 salience + tier boosts on master's scored BlendedRetriever."""

    def _scored_note(self, note_id: str, tier: str, salience: float, score: float):
        note = make_note(memory_tier=tier, salience_score=salience)
        note.id = note_id
        return (note, score)

    def test_hot_high_salience_ranks_above_warm_and_cold_and_excludes_frozen(self):
        from zettelforge.blended_retriever import BlendedRetriever

        cold = self._scored_note("n-cold", "cold", 0.5, 0.8)
        warm = self._scored_note("n-warm", "warm", 0.5, 0.8)
        hot = self._scored_note("n-hot", "hot", 0.9, 0.8)
        frozen = self._scored_note("n-frozen", "frozen", 0.9, 0.95)

        retriever = BlendedRetriever()
        results = retriever.blend(
            vector_results=[cold, warm, hot, frozen],
            graph_results=[],
            policy={"vector": 1.0, "graph": 0.0},
            note_lookup=lambda _: None,
            k=10,
            salience_scores={
                "n-cold": 0.5,
                "n-warm": 0.5,
                "n-hot": 0.9,
                "n-frozen": 0.9,
            },
        )
        ids = [n.id for n in results]
        assert "n-frozen" not in ids
        assert ids == ["n-hot", "n-warm", "n-cold"]

    def test_blend_rrf_excludes_frozen_and_boosts_hot(self):
        from zettelforge.blended_retriever import BlendedRetriever

        warm = self._scored_note("n-warm", "warm", 0.5, 0.9)
        hot = self._scored_note("n-hot", "hot", 0.9, 0.85)
        frozen = self._scored_note("n-frozen", "frozen", 0.9, 0.99)

        retriever = BlendedRetriever()
        results = retriever.blend_rrf(
            vector_results=[frozen, warm, hot],
            graph_results=[],
            note_lookup=lambda _: None,
            k=10,
        )
        ids = [n.id for n in results]
        assert "n-frozen" not in ids
        assert ids[0] == "n-hot"

    def test_frozen_graph_hit_does_not_distort_active_graph_normalization(self):
        """A higher-scoring frozen graph hit must not normalize the active graph hit to 0."""
        from zettelforge.blended_retriever import BlendedRetriever
        from zettelforge.graph_retriever import ScoredResult

        vec_only = self._scored_note("n-vec", "warm", 0.5, 0.9)
        graph_warm = make_note(memory_tier="warm", salience_score=0.5)
        graph_warm.id = "n-graph-warm"
        graph_frozen = make_note(memory_tier="frozen", salience_score=0.5)
        graph_frozen.id = "n-graph-frozen"

        lookup = {
            "n-vec": vec_only[0],
            "n-graph-warm": graph_warm,
            "n-graph-frozen": graph_frozen,
        }
        retriever = BlendedRetriever()
        results = retriever.blend(
            vector_results=[vec_only],
            graph_results=[
                ScoredResult(note_id="n-graph-frozen", score=1.0, hops=1),
                ScoredResult(note_id="n-graph-warm", score=0.5, hops=2),
            ],
            policy={"vector": 0.4, "graph": 0.6},
            note_lookup=lambda nid: lookup.get(nid),
            k=10,
        )
        ids = [n.id for n in results]
        assert "n-graph-frozen" not in ids
        # With frozen excluded before min-max, both singletons normalize to 0.5,
        # so graph_weight=0.6 > vector_weight=0.4 places n-graph-warm first.
        assert ids == ["n-graph-warm", "n-vec"]


class TestSQLiteRFC008Persistence:
    """Verify all 5 RFC-008 metadata fields round-trip cleanly in SQLiteBackend."""

    def test_write_rewrite_and_read_rfc008_metadata(self, tmp_path):
        from zettelforge.sqlite_backend import SQLiteBackend

        backend = SQLiteBackend(data_dir=str(tmp_path))
        backend.initialize()
        try:
            note = make_note(
                reinforcement_counter=4,
                salience_score=0.88,
                memory_tier="hot",
            )
            note.id = "note_rfc008_persist_1"
            note.metadata.salience_breakdown = {
                "distinctiveness": 0.9,
                "signal_weight": 0.85,
                "isolation": 0.8,
            }
            note.metadata.last_salience_update = "2026-06-01T12:00:00"
            backend.write_note(note)

            loaded = backend.get_note_by_id(note.id)
            assert loaded is not None
            assert loaded.metadata.salience_score == pytest.approx(0.88)
            assert loaded.metadata.salience_breakdown == {
                "distinctiveness": 0.9,
                "signal_weight": 0.85,
                "isolation": 0.8,
            }
            assert loaded.metadata.last_salience_update == "2026-06-01T12:00:00"
            assert loaded.metadata.reinforcement_counter == 4
            assert loaded.metadata.memory_tier == "hot"

            # Mutate and rewrite
            loaded.metadata.reinforcement_counter = 6
            loaded.metadata.memory_tier = "cold"
            loaded.metadata.salience_score = 0.42
            backend.rewrite_note(loaded)

            reloaded = backend.get_note_by_id(note.id)
            assert reloaded is not None
            assert reloaded.metadata.reinforcement_counter == 6
            assert reloaded.metadata.memory_tier == "cold"
            assert reloaded.metadata.salience_score == pytest.approx(0.42)
        finally:
            backend.close()


class TestMemoryManagerRFC008Lifecycle:
    """Verify write-time salience, reinforcement, tier refresh, and excluded-tier filtering."""

    def test_remember_computes_salience_and_lifecycle_updates_tiers(self, tmp_path, monkeypatch):
        from zettelforge.config import get_config, reload_config
        from zettelforge.memory_manager import MemoryManager

        monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
        monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
        monkeypatch.setenv("ZETTELFORGE_ENRICHMENT_ENABLED", "false")
        reload_config()

        mm = MemoryManager(
            jsonl_path=str(tmp_path / "memories.jsonl"),
            lance_path=str(tmp_path / "lance"),
        )
        try:
            note, _ = mm.remember(
                "APT29 deployed WellMess targeting CVE-2026-9999.",
                domain="cti",
                sync=True,
            )
            loaded = mm.store.get_note_by_id(note.id)
            assert loaded is not None
            assert loaded.metadata.last_salience_update is not None
            assert "distinctiveness" in loaded.metadata.salience_breakdown

            # Reinforce 3 times -> promotes to hot
            for _ in range(3):
                updated = mm.reinforce_note(note.id)
            assert updated is not None
            assert updated.metadata.reinforcement_counter == 3
            assert updated.metadata.memory_tier == "hot"

            # Verify zero-weight tier exclusion applies across entity augmentation too
            cfg = get_config()
            orig_hot = cfg.retrieval_weights.tier_hot_multiplier
            cfg.retrieval_weights.tier_hot_multiplier = 0.0
            try:
                recalled = mm.recall("CVE-2026-9999", k=5)
                assert all(n.id != note.id for n in recalled)
            finally:
                cfg.retrieval_weights.tier_hot_multiplier = orig_hot

            # Age note to 120 days and run refresh_memory_tiers -> frozen
            aged = mm.store.get_note_by_id(note.id)
            assert aged is not None
            old_ts = (datetime.utcnow() - timedelta(days=120)).isoformat()
            aged.created_at = old_ts
            aged.metadata.last_accessed = old_ts
            mm.store.rewrite_note(aged)

            dist = mm.refresh_memory_tiers()
            assert dist["frozen"] >= 1
            refreshed = mm.store.get_note_by_id(note.id)
            assert refreshed is not None
            assert refreshed.metadata.memory_tier == "frozen"
        finally:
            mm.store.close()


class TestSpec002RFC008Hardening:
    """Spec 002 Phase 1 regression tests for salience, decay protection, UTC, and spacing."""

    def test_entity_extractor_types_resolve_to_cti_priorities(self):
        from zettelforge.memory_salience import resolve_entity_priority

        assert resolve_entity_priority("actor") == 1.0
        assert resolve_entity_priority("intrusion_set") == 1.0
        assert resolve_entity_priority("cve") == 0.85
        assert resolve_entity_priority("attack_pattern") == 0.8
        assert resolve_entity_priority("sigma_rule") == 0.75
        assert resolve_entity_priority("ipv4") == 0.75
        assert resolve_entity_priority("domain") == 0.75
        assert resolve_entity_priority("sha256") == 0.75
        assert resolve_entity_priority("organization") == 0.5
        assert resolve_entity_priority("unknown_bucket") == 0.3

    def test_remember_preserves_caller_salience_and_scores_cti_entities(
        self, tmp_path, monkeypatch
    ):
        from zettelforge.config import reload_config
        from zettelforge.memory_manager import MemoryManager
        from zettelforge.note_schema import Metadata

        monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
        monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
        monkeypatch.setenv("ZETTELFORGE_ENRICHMENT_ENABLED", "false")
        reload_config()

        mm = MemoryManager(
            jsonl_path=str(tmp_path / "memories.jsonl"),
            lance_path=str(tmp_path / "lance"),
        )
        try:
            # Caller explicitly sets salience_score -> must be preserved
            custom, _ = mm.remember(
                "Routine host check note.",
                domain="cti",
                sync=True,
                metadata=Metadata(salience_score=0.95),
            )
            assert custom.metadata.salience_score == pytest.approx(0.95)

            # APT28 (intrusion_set) + CVE -> must get signal_weight 1.0, not 0.3
            cti_note, _ = mm.remember(
                "APT28 exploited CVE-2024-3094 in target infrastructure.",
                domain="cti",
                sync=True,
            )
            assert cti_note.metadata.salience_breakdown["signal_weight"] == pytest.approx(1.0)
        finally:
            mm.store.close()

    def test_protected_cti_notes_cap_at_cold_instead_of_freezing(self):
        from datetime import UTC

        from zettelforge.note_schema import DetectionMeta, VulnerabilityMeta
        from zettelforge.tiered_decay import DecayConfig, MemoryTier, compute_tier

        cfg = DecayConfig(frozen_threshold_days=90, relevance_freeze_threshold=0.1)
        old_ts = (datetime.now(UTC) - timedelta(days=180)).isoformat()

        # 1. Tier A authoritative note
        tier_a = make_note(created_at=old_ts, last_accessed=old_ts, salience_score=0.05)
        tier_a.metadata.tier = "A"
        assert compute_tier(tier_a, cfg) == MemoryTier.COLD

        # 2. persistence_semantics == "knowledge"
        knowledge = make_note(created_at=old_ts, last_accessed=old_ts)
        knowledge.metadata.persistence_semantics = "knowledge"
        assert compute_tier(knowledge, cfg) == MemoryTier.COLD

        # 3. CISA KEV vulnerability note
        kev = make_note(created_at=old_ts, last_accessed=old_ts)
        kev.metadata.vuln = VulnerabilityMeta(cisa_kev=True, cvss_v3_score=9.8)
        assert compute_tier(kev, cfg) == MemoryTier.COLD

        # 4. Detection rule note (Sigma/YARA DetectionMeta)
        det = make_note(created_at=old_ts, last_accessed=old_ts)
        det.metadata.detection = DetectionMeta(rule_level="high")
        assert compute_tier(det, cfg) == MemoryTier.COLD

        # Control: ordinary tier B memory note still freezes
        regular = make_note(created_at=old_ts, last_accessed=old_ts)
        regular.metadata.tier = "B"
        regular.metadata.persistence_semantics = "memory"
        assert compute_tier(regular, cfg) == MemoryTier.FROZEN

    def test_timezone_aware_iso_timestamps_handled_in_spacing_and_decay(self):
        from datetime import UTC, timezone

        from zettelforge.memory_spacing import (
            SpacingConfig,
            memory_strength,
            should_reinforce,
        )
        from zettelforge.tiered_decay import DecayConfig, MemoryTier, compute_tier

        old_utc_z = (datetime.now(UTC) - timedelta(days=45)).strftime("%Y-%m-%dT%H:%M:%SZ")
        old_pst = (
            datetime.now(UTC) - timedelta(days=100)
        ).astimezone(timezone(timedelta(hours=-8))).isoformat()

        note_z = make_note(created_at=old_utc_z, last_accessed=old_utc_z)
        scfg = SpacingConfig(half_life_days=30, decay_rate=0.02)
        dcfg = DecayConfig(warm_threshold_days=30, frozen_threshold_days=90)

        assert memory_strength(note_z, scfg) < 0.6
        assert should_reinforce(note_z, scfg) is True
        assert compute_tier(note_z, dcfg) == MemoryTier.COLD

        note_pst = make_note(created_at=old_pst, last_accessed=old_pst)
        assert compute_tier(note_pst, dcfg) == MemoryTier.FROZEN

    def test_blended_retriever_applies_spacing_strengths(self):
        from zettelforge.blended_retriever import BlendedRetriever

        n_weak = make_note(memory_tier="warm", salience_score=0.5)
        n_weak.id = "n-weak"
        n_strong = make_note(memory_tier="warm", salience_score=0.5)
        n_strong.id = "n-strong"

        retriever = BlendedRetriever()
        results = retriever.blend(
            vector_results=[(n_weak, 0.8), (n_strong, 0.8)],
            graph_results=[],
            policy={"vector": 1.0, "graph": 0.0},
            note_lookup=lambda _: None,
            k=2,
            spacing_strengths={"n-weak": 0.25, "n-strong": 0.95},
        )
        assert [n.id for n in results] == ["n-strong", "n-weak"]

        rrf_results = retriever.blend_rrf(
            vector_results=[(n_weak, 0.8), (n_strong, 0.8)],
            graph_results=[],
            note_lookup=lambda _: None,
            k=2,
            spacing_strengths={"n-weak": 0.25, "n-strong": 0.95},
        )
        assert [n.id for n in rrf_results] == ["n-strong", "n-weak"]
