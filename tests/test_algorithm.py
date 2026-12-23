import math
import pytest
from datetime import datetime, timedelta, timezone
import algorithm as alg
import models
from config import Settings

NOW = datetime(2026, 6, 5, tzinfo=timezone.utc)

def days_ago(n):  # helper
    return NOW - timedelta(days=n)

def test_clamp_and_lerp():
    assert alg.clamp(5, 0, 1) == 1
    assert alg.clamp(-2, 0, 1) == 0
    assert alg.lerp(0, 10, 0.5) == 5
    assert alg.lerp(0, 10, 2) == 10   # t clamped

def test_completion_factor_floor_and_cap():
    # no file duration → floor
    assert alg.completion_factor(100, 2, None, 0.25) == 0.25
    # full completion capped at 1.0
    assert alg.completion_factor(1000, 1, 100, 0.25) == 1.0
    # half watched
    assert alg.completion_factor(50, 1, 100, 0.25) == 0.5
    # tiny sample floored
    assert alg.completion_factor(1, 1, 100, 0.25) == 0.25

def test_decay_weight_halves_each_half_life():
    assert alg.decay_weight(0, 90) == 1.0
    assert alg.decay_weight(90, 90) == 0.5
    assert math.isclose(alg.decay_weight(180, 90), 0.25)

def _scene(**kw):
    base = dict(id="s", title="t", play_history=[], o_history=[], play_count=0,
        o_counter=0, play_duration=0.0, resume_time=None, last_played_at=None,
        file_duration=100.0, height=1080, marker_count=0, organized=False,
        date=None, created_at=days_ago(400), rating100=None, tag_ids=[],
        performer_ids=[], studio_id=None, custom_fields={}, has_file=True)
    base.update(kw)
    return models.SceneData(**base)

def test_extract_events_play_and_o_values():
    s = _scene(play_history=[days_ago(0)], o_history=[days_ago(0)],
               play_count=1, o_counter=1, play_duration=100.0)
    ev = alg.extract_events(s, Settings())
    kinds = sorted(e.kind for e in ev)
    assert kinds == ["o", "play"]
    o_event = next(e for e in ev if e.kind == "o")
    play_event = next(e for e in ev if e.kind == "play")
    assert o_event.value == 4.0
    assert play_event.value == 1.0   # full completion

def test_abandonment_penalty_when_resumed_early_and_no_o_after():
    s = _scene(play_history=[days_ago(1)], play_count=1, play_duration=10.0,
               resume_time=5.0, file_duration=100.0)  # 5% in, no o
    ev = alg.extract_events(s, Settings())
    assert any(e.kind == "penalty" and e.value == -0.5 for e in ev)

def test_no_abandonment_penalty_if_o_after_play():
    s = _scene(play_history=[days_ago(2)], o_history=[days_ago(1)], play_count=1,
               o_counter=1, play_duration=10.0, resume_time=5.0, file_duration=100.0)
    ev = alg.extract_events(s, Settings())
    assert not any(e.kind == "penalty" for e in ev)

def test_decayed_event_sum_decays_old_events():
    recent = _scene(o_history=[days_ago(0)], o_counter=1)
    old = _scene(o_history=[days_ago(90)], o_counter=1)
    s_recent = alg.decayed_event_sum(alg.extract_events(recent, Settings()), NOW, 90)
    s_old = alg.decayed_event_sum(alg.extract_events(old, Settings()), NOW, 90)
    assert math.isclose(s_recent, 4.0)
    assert math.isclose(s_old, 2.0)   # one 90-day half-life

def test_n_events_counts_play_and_o_only():
    s = _scene(play_history=[days_ago(1)], o_history=[days_ago(1)], play_count=1,
               o_counter=1, play_duration=10.0, resume_time=1.0, file_duration=100.0)
    ev = alg.extract_events(s, Settings())
    assert alg.n_events(ev) == 2   # penalty not counted

def test_freshness_curve_shape():
    cfg = Settings()
    assert alg.freshness(0, cfg) == -0.9          # just watched: buried
    assert alg.freshness(1.9, cfg) == -0.9
    assert math.isclose(alg.freshness(21, cfg), 0.0, abs_tol=1e-9)   # cooldown end
    assert alg.freshness(11.5, cfg) < 0           # mid-cooldown still negative
    assert alg.freshness(180, cfg) == cfg.rediscovery_bonus   # full rediscovery (D13)
    assert alg.freshness(5000, cfg) == cfg.rediscovery_bonus  # capped
    assert 0 < alg.freshness(100, cfg) < cfg.rediscovery_bonus  # rediscovery ramp

def test_freshness_is_monotonic_nondecreasing_after_2_days():
    cfg = Settings()
    xs = [alg.freshness(d, cfg) for d in range(2, 400)]
    assert all(b >= a - 1e-12 for a, b in zip(xs, xs[1:]))

def test_novelty_decays_by_half_every_30_days():
    cfg = Settings()
    assert math.isclose(alg.novelty(0, cfg), 0.3)
    assert math.isclose(alg.novelty(30, cfg), 0.15)
    assert math.isclose(alg.novelty(60, cfg), 0.075)

def test_daily_jitter_is_deterministic_and_bounded():
    a = alg.daily_jitter("scene-1", "2026-06-05", 0.06)
    b = alg.daily_jitter("scene-1", "2026-06-05", 0.06)
    c = alg.daily_jitter("scene-1", "2026-06-06", 0.06)
    assert a == b              # same id+date → identical
    assert a != c              # next day differs
    assert -0.03 <= a <= 0.03  # ±amplitude/2

def test_daily_jitter_differs_across_ids():
    a = alg.daily_jitter("scene-1", "2026-06-05", 0.06)
    b = alg.daily_jitter("scene-2", "2026-06-05", 0.06)
    assert a != b

def test_percentiles_spread_min_to_max():
    pcts = alg.percentiles([10.0, 20.0, 30.0])
    assert pcts == [0.0, 0.5, 1.0]

def test_percentiles_average_rank_for_ties():
    # two tied at the top share the average of ranks 1 and 2 (0-based)
    pcts = alg.percentiles([5.0, 9.0, 9.0])
    assert pcts[0] == 0.0
    assert pcts[1] == pcts[2] == ((1 + 2) / 2) / 2  # avg 0-based rank 1.5 / (n-1=2)

def test_percentiles_single_and_empty():
    assert alg.percentiles([]) == []
    assert alg.percentiles([42.0]) == [1.0]

def test_to_restash_score_floor_and_round():
    assert alg.to_restash_score(0.0) == 1     # floored at 1
    assert alg.to_restash_score(1.0) == 100
    assert alg.to_restash_score(0.874) == 87

def test_affinity_lift_is_neutral_when_watches_match_chance():
    # Half the library is watched. "common" (1000 scenes) and "rare" (10) are both
    # watched at exactly that rate, so popularity alone must not earn any affinity.
    lift = alg.affinity_lift({"common": 500.0, "rare": 5.0}, {"common": 1000, "rare": 10},
                             typical_value=1.0, watch_rate=0.5, k=2.0)
    assert math.isclose(lift["common"], 0.0, abs_tol=1e-9)
    assert math.isclose(lift["rare"], 0.0, abs_tol=1e-9)

def test_affinity_lift_prefers_a_loved_rare_tag_over_a_ubiquitous_one():
    # "rare" is watched on every one of its scenes; "common" merely has more watches.
    lift = alg.affinity_lift({"common": 50.0, "rare": 8.0}, {"common": 1000, "rare": 8},
                             typical_value=1.0, watch_rate=0.05, k=2.0)
    assert lift["rare"] > 1.0 > lift["common"]

def test_affinity_lift_grows_with_evidence():
    # Every scene watched in all three cases; only the number of scenes differs.
    lift = alg.affinity_lift({"one": 1.0, "three": 3.0, "ten": 10.0},
                             {"one": 1, "three": 3, "ten": 10},
                             typical_value=1.0, watch_rate=0.01, k=2.0)
    assert 0.0 < math.tanh(lift["one"]) < 0.6      # one watch is a hint, not a verdict
    assert lift["one"] < lift["three"] < lift["ten"]

def test_affinity_lift_unwatched_is_near_neutral_until_a_watch_was_expected():
    lift = alg.affinity_lift({"small": 0.0, "huge": 0.0},
                             {"small": 15, "huge": 3000},
                             typical_value=1.0, watch_rate=0.0025, k=2.0)
    assert -0.1 < lift["small"] < 0.0
    assert lift["huge"] < -1.0

def test_affinity_lift_without_positive_history_is_neutral():
    assert alg.affinity_lift({"a": 0.0}, {"a": 5}, typical_value=0.0, watch_rate=0.0, k=2.0) == {"a": 0.0}
    assert alg.affinity_lift({"a": -1.0}, {"a": 5}, typical_value=-1.0, watch_rate=0.2, k=2.0) == {"a": 0.0}

def test_affinity_lift_survives_heavy_abandonment():
    lift = alg.affinity_lift({"bad": -50.0, "good": 100.0}, {"bad": 100, "good": 100},
                             typical_value=1.0, watch_rate=0.5, k=2.0)
    assert math.tanh(lift["bad"]) < -0.9 and lift["good"] > 0.0

def test_build_affinities_ignores_ubiquity():
    # Tag "all" is on every scene, so it says nothing about taste; "fav" is on 10
    # scenes and all 10 are watched.
    cfg = Settings()
    watched = [_scene(id=f"w{i}", o_history=[days_ago(40)], o_counter=1,
                      tag_ids=["all", "fav"], performer_ids=["p1"]) for i in range(10)]
    rest = [_scene(id=f"r{i}", tag_ids=["all"], performer_ids=["p2"]) for i in range(290)]
    aff = alg.build_affinities(watched + rest, NOW, cfg, favorites=set(), ratings={})
    assert aff["tags"]["fav"] > 0.9
    assert math.isclose(aff["tags"]["all"], 0.0, abs_tol=1e-9)

def test_performer_favorite_bonus_and_rating_blend():
    base = {"p1": 0.0}
    fav = alg.apply_performer_priors(dict(base), favorites={"p1"}, ratings={},
                                     cfg=Settings())
    assert fav["p1"] > 0   # +0.5 then tanh
    rated = alg.apply_performer_priors({"p2": 0.0}, favorites=set(),
                                       ratings={"p2": 100}, cfg=Settings())
    assert rated["p2"] > 0   # (100-50)/50*0.5 = +0.5 then tanh

def test_satiation_multiplier_thresholds():
    cfg = Settings()
    assert alg.satiation_multiplier(0.10, cfg) == 1.0     # below 25% → no damping
    assert alg.satiation_multiplier(0.25, cfg) == 1.0     # exactly at threshold
    assert math.isclose(alg.satiation_multiplier(0.625, cfg), 0.5)  # halfway → 0.5
    assert alg.satiation_multiplier(1.0, cfg) == 0.3      # total binge floored at 0.3

def test_trailing_shares_sum_to_one_over_window():
    cfg = Settings(satiation_min_scenes=0.0)
    s1 = _scene(id="s1", o_history=[days_ago(1)], o_counter=1, performer_ids=["p1"])
    s2 = _scene(id="s2", o_history=[days_ago(2)], o_counter=1, performer_ids=["p2"])
    shares = alg.trailing_category_shares([s1, s2], NOW, cfg, attr="performer_ids")
    assert math.isclose(shares["p1"] + shares["p2"], 1.0)
    assert math.isclose(shares["p1"], 0.5)

def test_apply_satiation_damps_only_overexposed_categories():
    cfg = Settings()
    # p is binged this week (→ ×0.3); q has no recent activity (×1.0)
    binge = [_scene(id=f"b{i}", o_history=[days_ago(1)], o_counter=1,
                    performer_ids=["p"]) for i in range(12)]
    out = alg.apply_satiation({"performers": {"p": 0.8, "q": 0.8}, "tags": {}},
                              binge, NOW, cfg)
    assert math.isclose(out["performers"]["p"], 0.8 * 0.3)   # damped to floor
    assert out["performers"]["q"] == 0.8                     # untouched

def test_satiation_needs_a_binge_not_a_single_watch():
    cfg = Settings()
    def damped(n):
        week = [_scene(id=f"b{i}", o_history=[days_ago(1)], o_counter=1,
                       performer_ids=["p"]) for i in range(n)]
        return alg.apply_satiation({"performers": {"p": 1.0}, "tags": {}}, week, NOW,
                                   cfg)["performers"]["p"]
    assert damped(1) == 1.0                               # one watch is not a binge
    assert 1.0 > damped(3) > damped(6) > damped(12)       # and it builds up gradually
    assert damped(12) == cfg.satiation_floor

def test_satiation_never_raises_a_disliked_category():
    week = [_scene(id=f"b{i}", o_history=[days_ago(1)], o_counter=1, tag_ids=["bad"])
            for i in range(12)]
    out = alg.apply_satiation({"performers": {}, "tags": {"bad": -0.6}}, week, NOW, Settings())
    assert out["tags"]["bad"] == -0.6

def test_duration_sweet_spot_keeps_a_usable_width_when_durations_match():
    # Three loved scenes of the same length: a 5%-longer one is still near the sweet spot.
    loved = [_scene(id=f"d{i}", o_counter=1, file_duration=1800.0) for i in range(3)]
    median, scale = alg.duration_sweet_spot(loved)
    assert median == 1800.0 and scale == pytest.approx(180.0)

def test_quality_prior_in_unit_range_and_rewards_resolution():
    cfg = Settings()
    hi = _scene(height=2160, organized=True, marker_count=10)
    lo = _scene(height=360, organized=False, marker_count=0)
    qa = alg.quality_prior(hi, dur_median=None, dur_scale=None, cfg=cfg)
    qb = alg.quality_prior(lo, dur_median=None, dur_scale=None, cfg=cfg)
    assert 0.0 <= qb <= qa <= 1.0
    assert qa > qb

def test_build_affinities_returns_three_classes_in_unit_range():
    cfg = Settings()
    scenes = [
        _scene(id="a", o_history=[days_ago(1)], o_counter=1,
               performer_ids=["p1"], tag_ids=["t1"], studio_id="st1"),
        _scene(id="b", play_history=[days_ago(1)], play_count=1, play_duration=90.0,
               performer_ids=["p2"], tag_ids=["t2"], studio_id="st2"),
    ]
    aff = alg.build_affinities(scenes, NOW, cfg, favorites=set(), ratings={})
    for cls in ("performers", "tags", "studios"):
        assert all(-1.0 <= v <= 1.0 for v in aff[cls].values())
    assert aff["performers"]["p1"] > aff["performers"]["p2"]  # o beats play

def test_scene_base_blends_by_confidence():
    cfg = Settings()
    aff = {"performers": {"p1": 0.8}, "tags": {}, "studios": {}}
    tagcounts = {}
    # scene with lots of direct o-history → confidence high → direct dominates
    hot = _scene(id="h", o_history=[days_ago(1)] * 6, o_counter=6, performer_ids=["p1"])
    comp = alg.scene_base(hot, aff, tagcounts, None, None, cfg, NOW)
    assert comp["confidence"] == 1.0
    assert comp["base"] > 0.5

def test_scene_base_uses_ingredients_when_no_history():
    cfg = Settings()
    aff = {"performers": {"p1": 0.9}, "tags": {}, "studios": {}}
    cold = _scene(id="c", performer_ids=["p1"])   # no events
    comp = alg.scene_base(cold, aff, {}, None, None, cfg, NOW)
    assert comp["confidence"] == 0.0
    assert math.isclose(comp["base"], comp["ingredients"])

def test_score_scenes_emits_one_score_each_and_ranks_1_to_100():
    cfg = Settings()
    scenes = [
        _scene(id="hot", o_history=[days_ago(2)] * 4, o_counter=4, performer_ids=["p1"]),
        _scene(id="cold", performer_ids=["p2"], created_at=days_ago(1000)),
        _scene(id="mid", play_history=[days_ago(40)], play_count=1,
               play_duration=80.0, performer_ids=["p1"]),
    ]
    scores = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    assert set(scores) == {"hot", "cold", "mid"}
    assert all(1 <= s.restash_score <= 100 for s in scores.values())
    assert max(s.restash_score for s in scores.values()) == 100

def test_just_watched_scene_is_buried():
    cfg = Settings()
    scenes = [
        _scene(id="just", o_history=[days_ago(0)], o_counter=1, performer_ids=["p1"]),
        _scene(id="old", o_history=[days_ago(200)], o_counter=1, performer_ids=["p1"]),
    ]
    scores = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    assert scores["just"].restash_score < scores["old"].restash_score

def test_score_scenes_is_deterministic_same_day():
    cfg = Settings()
    scenes = [_scene(id=f"s{i}", play_history=[days_ago(i + 3)], play_count=1,
                     play_duration=50.0, performer_ids=["p1"]) for i in range(10)]
    a = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    b = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    assert {k: v.restash_score for k, v in a.items()} == \
           {k: v.restash_score for k, v in b.items()}

def test_wildcards_promote_low_confidence_midpack():
    cfg = Settings()
    # 100 no-history scenes spread across the percentile range by created_at
    scenes = [_scene(id=f"w{i}", created_at=days_ago(i * 5 + 1)) for i in range(100)]
    scores = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    wild = [s for s in scores.values() if s.wildcard]
    assert len(wild) == int(100 * cfg.wildcard_percent / 100)   # 2
    assert all(85 <= s.restash_score <= 95 for s in wild)
    # deterministic: same day → same wildcard set
    again = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    assert {s.id for s in scores.values() if s.wildcard} == \
           {s.id for s in again.values() if s.wildcard}


def test_wildcards_never_promote_scenes_in_cooldown():
    # 20 scenes played once yesterday sit in the low-confidence, mid-pack pool, but
    # they are in cooldown, so no daily seed may lift them into the wildcard band.
    cfg = Settings(wildcard_percent=100.0)
    scenes = [_scene(id=f"r{i}", play_history=[days_ago(1)], play_count=1,
                     play_duration=100.0) for i in range(20)]
    scenes += [_scene(id=f"n{i}", created_at=days_ago(i * 5 + 1)) for i in range(20)]
    scenes += [_scene(id=f"lo{i}", play_history=[days_ago(1)], play_count=1,
                      play_duration=10.0, height=360) for i in range(20)]
    scores = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    wild = {s.id for s in scores.values() if s.wildcard}
    assert wild and all(sid.startswith("n") for sid in wild)

def test_wildcard_promotion_does_not_lift_performers():
    cfg = Settings()
    scenes = [_scene(id=f"s{i}", performer_ids=[f"p{i}"]) for i in range(3)]
    performers = [_perf(id=f"p{i}", scene_count=1) for i in range(3)]
    aff = {"performers": {}, "tags": {}, "studios": {}}
    def scored(wild):
        out = {f"s{i}": models.SceneScore(id=f"s{i}", raw=0.0, restash_score=50,
                                          percentile=0.5, n_events=0, wildcard=False,
                                          components={}) for i in range(3)}
        if wild:
            out["s1"].restash_score, out["s1"].wildcard = 93, True
        return alg.score_performers(performers, scenes, out, aff, cfg, NOW)
    assert ({k: p.restash_score for k, p in scored(True).items()}
            == {k: p.restash_score for k, p in scored(False).items()})


def test_last_engagement_uses_last_played_at_when_newer_than_play_history():
    cfg = Settings()
    # play_history is stale (40d) but last_played_at is recent (1d): anchor must be 1d.
    s = _scene(id="lp", play_history=[days_ago(40)], play_count=2,
               play_duration=50.0, last_played_at=days_ago(1), performer_ids=["p1"])
    scores = alg.score_scenes([s, _scene(id="other", performer_ids=["p2"])],
                              cfg, NOW, "2026-06-05")
    # fresh_d should reflect the 1-day anchor (just-watched), not 40 days.
    assert scores["lp"].components["fresh_d"] == pytest.approx(1.0, abs=0.01)


def _perf(**kw):
    base = dict(id="p", name="N", favorite=False, rating100=None, o_counter=0,
                scene_count=0, tag_ids=[], created_at=days_ago(400), custom_fields={})
    base.update(kw)
    return models.PerformerData(**base)

def test_score_performers_ranks_and_uses_best_scenes():
    cfg = Settings()
    scenes = [
        _scene(id="s1", o_history=[days_ago(40)] * 3, o_counter=3, performer_ids=["good"]),
        _scene(id="s2", performer_ids=["meh"], created_at=days_ago(900)),
    ]
    scene_scores = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    aff = alg.build_affinities(scenes, NOW, cfg, set(), {})
    performers = [_perf(id="good", scene_count=1), _perf(id="meh", scene_count=1)]
    ps = alg.score_performers(performers, scenes, scene_scores, aff, cfg, NOW)
    assert ps["good"].restash_score >= ps["meh"].restash_score
    assert all(1 <= p.restash_score <= 100 for p in ps.values())

def test_performer_fresh_and_novelty_terms_span_zero_to_one():
    # D1: every performer sub-term is on [0,1] before weighting.
    cfg = Settings()
    scenes = [_scene(id="new", performer_ids=["new"], created_at=NOW),
              _scene(id="old", performer_ids=["old"], created_at=days_ago(2000))]
    ss = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    aff = {"performers": {"new": 1.0, "old": 1.0}, "tags": {}, "studios": {}}
    ps = alg.score_performers([_perf(id="new"), _perf(id="old")], scenes, ss, aff, cfg, NOW)
    assert ps["old"].components["fresh"] == pytest.approx(1.0)      # full rediscovery
    assert ps["new"].components["novelty"] == pytest.approx(1.0)    # added today
    assert ps["old"].components["novelty"] == pytest.approx(0.0, abs=1e-6)

def test_favorite_floor_at_60th_percentile():
    cfg = Settings()
    scenes = [_scene(id=f"s{i}", performer_ids=[f"p{i}"]) for i in range(10)]
    ss = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    aff = alg.build_affinities(scenes, NOW, cfg, set(), {})
    performers = [_perf(id=f"p{i}", scene_count=1) for i in range(10)]
    performers[0].favorite = True   # p0 would otherwise rank low/mid
    ps = alg.score_performers(performers, scenes, ss, aff, cfg, NOW)
    assert ps["p0"].restash_score >= 60


def test_empty_library_does_not_crash():
    assert alg.score_scenes([], Settings(), NOW, "2026-06-05") == {}

def test_scene_with_no_file_duration_and_zero_history():
    cfg = Settings()
    s = _scene(id="x", file_duration=None, height=None, created_at=days_ago(5))
    scores = alg.score_scenes([s], cfg, NOW, "2026-06-05")
    assert scores["x"].restash_score >= 1   # novelty + quality, no crash

def test_fresh_library_all_zero_history_scores_by_prior_and_novelty():
    cfg = Settings()
    scenes = [_scene(id=f"n{i}", height=1080 + i, created_at=days_ago(i + 1))
              for i in range(5)]
    scores = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    assert len(scores) == 5
    assert all(s.n_events == 0 for s in scores.values())

def test_next_day_differs_only_by_jitter_drift():
    cfg = Settings()
    scenes = [_scene(id=f"s{i}", o_history=[days_ago(50)], o_counter=1,
                     performer_ids=["p"]) for i in range(20)]
    today = alg.score_scenes(scenes, cfg, NOW, "2026-06-05")
    tomorrow = alg.score_scenes(scenes, cfg, NOW, "2026-06-06")
    # different seed → at least some ranks move, but bounded set of ids unchanged
    assert set(today) == set(tomorrow)
    moved = sum(today[k].restash_score != tomorrow[k].restash_score for k in today)
    assert moved >= 1


def test_no_abandonment_penalty_when_completion_high():
    # D11: fully-watched scene with resume_time reset to 0 must NOT be penalized.
    s = _scene(play_history=[days_ago(1)], play_count=1, play_duration=95.0,
               resume_time=0.0, file_duration=100.0)  # completion 0.95, resume 0, no o
    ev = alg.extract_events(s, Settings())
    assert not any(e.kind == "penalty" for e in ev)

def test_abandonment_penalty_still_fires_on_low_completion():
    # genuinely sampled-and-bailed: low completion + early resume + no o → penalized.
    s = _scene(play_history=[days_ago(1)], play_count=1, play_duration=10.0,
               resume_time=5.0, file_duration=100.0)  # completion 0.10
    ev = alg.extract_events(s, Settings())
    assert any(e.kind == "penalty" and e.value == -0.5 for e in ev)

def test_abandonment_completion_gate_is_tunable():
    # raising the gate above the scene's completion re-enables the penalty.
    cfg = Settings(abandonment_completion_max=0.99)
    s = _scene(play_history=[days_ago(1)], play_count=1, play_duration=95.0,
               resume_time=0.0, file_duration=100.0)  # completion 0.95 < 0.99
    ev = alg.extract_events(s, cfg)
    assert any(e.kind == "penalty" for e in ev)


def test_performer_best_material_shrinks_toward_prior_by_evidence():
    # D12: two performers both have only top-scoring scenes (raw term 1.0); a third
    # 'low' performer drags the population prior below 1.0 so shrinkage is visible.
    cfg = Settings()
    solo_scene = _scene(id="ss", performer_ids=["solo"])
    pro_scenes = [_scene(id=f"ps{i}", performer_ids=["prolific"]) for i in range(5)]
    low_scene = _scene(id="ls", performer_ids=["low"])
    scenes = [solo_scene, *pro_scenes, low_scene]

    def _ss(sid, score):
        return models.SceneScore(id=sid, raw=0.0, restash_score=score,
                                 percentile=score / 100, n_events=0, wildcard=False,
                                 components={})
    scene_scores = {"ss": _ss("ss", 100), "ls": _ss("ls", 10)}
    for i in range(5):
        scene_scores[f"ps{i}"] = _ss(f"ps{i}", 100)
    aff = {"performers": {}, "tags": {}, "studios": {}}
    performers = [_perf(id="solo"), _perf(id="prolific"), _perf(id="low")]
    ps = alg.score_performers(performers, scenes, scene_scores, aff, cfg, NOW)

    solo_term = ps["solo"].components["scenes"]
    pro_term = ps["prolific"].components["scenes"]
    assert pro_term > solo_term        # more scenes → less shrinkage → higher term
    assert solo_term < 1.0             # single-scene performer pulled below the ceiling
    assert ps["prolific"].restash_score >= ps["solo"].restash_score

def test_performer_shrinkage_k_zero_is_noop():
    # k=0 → no shrinkage → single strong scene keeps the full term.
    cfg = Settings(perf_scenes_shrinkage_k=0.0)
    scenes = [_scene(id="x", performer_ids=["solo"]),
              _scene(id="y", performer_ids=["low"])]
    scene_scores = {
        "x": models.SceneScore(id="x", raw=0.0, restash_score=100, percentile=1.0,
                               n_events=0, wildcard=False, components={}),
        "y": models.SceneScore(id="y", raw=0.0, restash_score=10, percentile=0.1,
                               n_events=0, wildcard=False, components={})}
    aff = {"performers": {}, "tags": {}, "studios": {}}
    ps = alg.score_performers([_perf(id="solo"), _perf(id="low")], scenes,
                              scene_scores, aff, cfg, NOW)
    assert ps["solo"].components["scenes"] == 1.0   # unshrunk


def test_freshness_rediscovery_bonus_is_configurable():
    # D13: the rediscovery ceiling is the tunable bonus, not a hardcoded 0.25.
    assert alg.freshness(180, Settings(rediscovery_bonus=0.40)) == 0.40
    assert alg.freshness(180, Settings(rediscovery_bonus=0.25)) == 0.25

def test_direct_half_life_decoupled_from_taste():
    # D13: a year-old single-o scene keeps more direct evidence under the longer
    # direct half-life than under a 90-day one.
    aff = {"performers": {}, "tags": {}, "studios": {}}
    s = _scene(id="x", o_history=[days_ago(365)], o_counter=1)
    long_direct = alg.scene_base(s, aff, {}, None, None,
                                 Settings(direct_half_life_days=365.0), NOW)["direct"]
    short_direct = alg.scene_base(s, aff, {}, None, None,
                                  Settings(direct_half_life_days=90.0), NOW)["direct"]
    assert long_direct > short_direct

def test_confidence_fades_so_an_old_favorite_falls_back_to_its_ingredients():
    # Same cast, same love, years ago: the evidence has faded, so the scene should sit
    # near what its ingredients say, not below a never-watched scene with the same cast.
    cfg = Settings()
    aff = {"performers": {"p1": 0.95}, "tags": {}, "studios": {}}
    def base(years):
        ago = [days_ago(365 * years + i) for i in range(5)] if years is not None else []
        s = _scene(id="x", play_history=ago, play_count=len(ago), o_history=ago[:3],
                   o_counter=len(ago[:3]), play_duration=100.0 * len(ago), performer_ids=["p1"])
        return alg.scene_base(s, aff, {}, None, None, cfg, NOW)
    assert base(0.1)["confidence"] == 1.0
    assert base(4)["confidence"] < 0.2
    assert base(4)["base"] > 0.8 * base(None)["base"]
    assert base(4)["n_events"] == 8                       # still counts as watched

def test_rediscovery_resurfaces_old_favorite_above_post_cooldown_level():
    # D13: with the default tuning, a loved scene is buried right after watching,
    # recovers by the cooldown end, and climbs ABOVE that level months later.
    cfg = Settings()
    aff = {"performers": {"p1": 0.6}, "tags": {}, "studios": {}}

    def final_at(days):
        s = _scene(id="x", play_history=[days_ago(days)], o_history=[days_ago(days)],
                   play_count=1, o_counter=1, play_duration=1500.0, resume_time=1400.0,
                   file_duration=1500.0, performer_ids=["p1"])
        comp = alg.scene_base(s, aff, {}, None, None, cfg, NOW)
        return alg.finalize_from_base("x", comp["base"], 2, days_ago(days), NOW, NOW,
                                      "seed", cfg)[0]

    just, post_cooldown, rediscovery = final_at(0), final_at(21), final_at(150)
    assert just < post_cooldown          # buried right after watching
    assert rediscovery > post_cooldown   # genuinely resurfaces months later


def test_finalize_from_base_novelty_branch_for_unwatched():
    import algorithm
    from config import Settings
    from datetime import datetime, timezone
    now = datetime(2026, 6, 8, tzinfo=timezone.utc)
    created = datetime(2026, 6, 1, tzinfo=timezone.utc)   # 7 days old
    final, extra = algorithm.finalize_from_base(
        "s1", base=0.2, n_events=0, last_engagement=None, created_at=created,
        now=now, date_seed="2026-06-08", cfg=Settings())
    assert extra["novelty"] > 0.0          # young → novelty bonus
    assert extra["fresh"] == 0.0
    assert final == 0.2 + extra["novelty"] + extra["jitter"]


def test_finalize_from_base_freshness_branch_for_watched():
    import algorithm
    from config import Settings
    from datetime import datetime, timezone
    now = datetime(2026, 6, 8, tzinfo=timezone.utc)
    last = datetime(2026, 6, 7, tzinfo=timezone.utc)      # 1 day ago → buried
    final, extra = algorithm.finalize_from_base(
        "s1", base=0.5, n_events=4, last_engagement=last, created_at=last,
        now=now, date_seed="2026-06-08", cfg=Settings())
    assert extra["fresh"] == -0.9          # just-watched
    assert extra["novelty"] == 0.0


def test_cooldown_buries_a_loved_scene_below_disliked_unwatched_ones():
    # Cooldown must work wherever the rest of the library sits: with most unwatched
    # scenes below 0, shrinking a loved scene toward 0 would leave it near the top.
    cfg = Settings(jitter_amplitude=0.0)
    def final(base, days=None):
        last = None if days is None else days_ago(days)
        return alg.finalize_from_base("x", base, 0 if days is None else 4, last,
                                      days_ago(900), NOW, "seed", cfg)[0]
    assert final(0.9, days=1) < final(-0.6)               # buried
    assert final(0.9, days=1) < final(0.9, days=7) < final(0.9, days=14) < final(0.9, days=21)
    assert final(0.9, days=21) == pytest.approx(0.9)      # fully recovered
    assert final(0.9, days=180) == pytest.approx(0.9 * 1.4)   # rediscovery unchanged


def test_finalize_watched_since_overrides_zero_events():
    import algorithm
    from config import Settings
    from datetime import datetime, timezone
    now = datetime(2026, 6, 8, tzinfo=timezone.utc)
    last = datetime(2026, 6, 7, tzinfo=timezone.utc)
    # n_events cached as 0, but watched_since=True → must take the freshness branch
    final, extra = algorithm.finalize_from_base(
        "s1", base=0.5, n_events=0, last_engagement=last, created_at=last,
        now=now, date_seed="2026-06-08", cfg=Settings(), watched_since=True)
    assert extra["fresh"] == -0.9 and extra["novelty"] == 0.0


def _mk_scene(**kw):
    import models
    from datetime import datetime, timezone
    base = dict(id="1", title="", play_history=[], o_history=[], play_count=0,
                o_counter=0, play_duration=0.0, resume_time=None,
                last_played_at=None, file_duration=1000.0, height=1080,
                marker_count=0, organized=False, date=None,
                created_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                rating100=None, tag_ids=[], performer_ids=[], studio_id=None,
                custom_fields={}, has_file=True)
    base.update(kw)
    return models.SceneData(**base)


def test_refresh_matches_full_when_nothing_changed():
    """KEYSTONE: with identical frozen now and unchanged current data, the refresh
    replay reproduces the full run's restash_score for every scene."""
    import algorithm
    from config import Settings
    from datetime import datetime, timezone
    now = datetime(2026, 6, 8, tzinfo=timezone.utc)
    seed = "2026-06-08"
    cfg = Settings()
    scenes = [
        _mk_scene(id="1", performer_ids=["7"], created_at=datetime(2026, 6, 1, tzinfo=timezone.utc)),
        _mk_scene(id="2", performer_ids=["7"], play_history=[datetime(2026, 6, 6, tzinfo=timezone.utc)],
                  play_count=1, last_played_at=datetime(2026, 6, 6, tzinfo=timezone.utc)),
        _mk_scene(id="3", o_history=[datetime(2026, 2, 1, tzinfo=timezone.utc)],
                  o_counter=1, play_count=1,
                  last_played_at=datetime(2026, 2, 1, tzinfo=timezone.utc)),
    ]
    full = algorithm.score_scenes(scenes, cfg, now, seed)

    # Build the cache exactly as restash._build_scene_cache would, then replay.
    cached = {
        s.id: {"base": full[s.id].components["base"], "n_events": full[s.id].n_events,
               "created_at": s.created_at, "last_engagement": algorithm._last_engagement(s),
               "perf_ids": s.performer_ids}
        for s in scenes
    }
    current = {s.id: {"last_played_at": s.last_played_at, "play_count": s.play_count,
                      "o_counter": s.o_counter, "custom_fields": {}} for s in scenes}
    refreshed = algorithm.refresh_scene_scores(cached, current, cfg, now, seed)

    for sid in cached:
        assert refreshed[sid].restash_score == full[sid].restash_score, sid


def test_refresh_buries_scene_watched_since_full_run():
    import algorithm
    from config import Settings
    from datetime import datetime, timezone
    now = datetime(2026, 6, 8, tzinfo=timezone.utc)
    seed = "2026-06-08"
    cfg = Settings()
    created = datetime(2025, 1, 1, tzinfo=timezone.utc)
    # cached as never-watched (n_events 0), but current shows a play yesterday
    cached = {"1": {"base": 0.5, "n_events": 0, "created_at": created,
                    "last_engagement": None, "perf_ids": []}}
    current = {"1": {"last_played_at": datetime(2026, 6, 7, tzinfo=timezone.utc),
                     "play_count": 1, "o_counter": 0, "custom_fields": {}}}
    out = algorithm.refresh_scene_scores(cached, current, cfg, now, seed)
    assert out["1"].components["fresh"] == -0.9   # cooldown applied, not novelty
    assert out["1"].components["novelty"] == 0.0


def test_refresh_drops_scenes_absent_from_current():
    import algorithm
    from config import Settings
    from datetime import datetime, timezone
    now = datetime(2026, 6, 8, tzinfo=timezone.utc)
    cfg = Settings()
    created = datetime(2025, 1, 1, tzinfo=timezone.utc)
    cached = {"1": {"base": 0.2, "n_events": 0, "created_at": created,
                    "last_engagement": None, "perf_ids": []},
              "2": {"base": 0.3, "n_events": 0, "created_at": created,
                    "last_engagement": None, "perf_ids": []}}
    current = {"1": {"last_played_at": None, "play_count": 0, "o_counter": 0,
                     "custom_fields": {}}}   # scene 2 deleted from library
    out = algorithm.refresh_scene_scores(cached, current, cfg, now, "2026-06-08")
    assert set(out.keys()) == {"1"}


def _bare_scene(id="1", rating100=None):
    import models
    from datetime import datetime, timezone
    return models.SceneData(
        id=id, title="", play_history=[], o_history=[], play_count=0, o_counter=0,
        play_duration=0.0, resume_time=None, last_played_at=None, file_duration=None,
        height=None, marker_count=0, organized=False, date=None,
        created_at=datetime(2025, 1, 1, tzinfo=timezone.utc), rating100=rating100,
        tag_ids=[], performer_ids=[], studio_id=None, custom_fields={}, has_file=True)

def test_scene_base_adds_manual_rating_prior_when_respected():
    import algorithm
    from config import Settings
    from datetime import datetime, timezone
    now = datetime(2026, 6, 15, tzinfo=timezone.utc)
    aff = {"performers": {}, "tags": {}, "studios": {}}
    s = _bare_scene("1")
    off = algorithm.scene_base(s, aff, {}, None, None,
                               Settings(respect_manual_ratings=False), now,
                               scene_ratings={"1": 100})
    on = algorithm.scene_base(s, aff, {}, None, None,
                              Settings(respect_manual_ratings=True, scene_rating_weight=0.5),
                              now, scene_ratings={"1": 100})
    assert on["base"] == off["base"] + 0.5      # (100-50)/50 * 0.5
    assert on["rating_prior"] == 0.5
    assert off["rating_prior"] == 0.0

def test_scene_base_low_rating_gives_negative_prior():
    import algorithm
    from config import Settings
    from datetime import datetime, timezone
    now = datetime(2026, 6, 15, tzinfo=timezone.utc)
    aff = {"performers": {}, "tags": {}, "studios": {}}
    s = _bare_scene("1")
    off = algorithm.scene_base(s, aff, {}, None, None,
                               Settings(respect_manual_ratings=False), now,
                               scene_ratings={"1": 0})
    on = algorithm.scene_base(s, aff, {}, None, None,
                              Settings(respect_manual_ratings=True, scene_rating_weight=0.5),
                              now, scene_ratings={"1": 0})
    assert on["rating_prior"] == -0.5            # (0-50)/50 * 0.5
    assert on["base"] == off["base"] - 0.5

def test_scene_base_no_prior_when_rating_absent():
    import algorithm
    from config import Settings
    from datetime import datetime, timezone
    now = datetime(2026, 6, 15, tzinfo=timezone.utc)
    aff = {"performers": {}, "tags": {}, "studios": {}}
    comp = algorithm.scene_base(_bare_scene("1"), aff, {}, None, None,
                                Settings(respect_manual_ratings=True), now,
                                scene_ratings={})
    assert comp["rating_prior"] == 0.0

def test_score_scenes_threads_scene_ratings():
    import algorithm
    from config import Settings
    from datetime import datetime, timezone
    now = datetime(2026, 6, 15, tzinfo=timezone.utc)
    aff = {"performers": {}, "tags": {}, "studios": {}}
    cfg = Settings(respect_manual_ratings=True, scene_rating_weight=0.5)
    scores = algorithm.score_scenes([_bare_scene("hi", 100), _bare_scene("lo", 0)],
                                    cfg, now, "2026-06-15", aff=aff,
                                    scene_ratings={"hi": 100, "lo": 0})
    assert scores["hi"].restash_score > scores["lo"].restash_score
