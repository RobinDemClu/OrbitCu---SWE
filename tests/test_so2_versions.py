import pandas as pd
import pytest

from orbitcu import so2_versions as sv


def test_version_of_orbit_and_stream():
    assert sv.version_of(22000, "OFFL") == "020201"
    assert sv.version_of(42023, "OFFL") == "020800"
    # NRTI switches a few days after OFFL: the same orbit is still old there
    assert sv.version_of(42050, "NRTI") == "020701"
    assert sv.version_of(42050, "OFFL") == "020800"


def test_factors_chain_and_rule():
    # gains whose interval contains 1 are not applied
    assert sv.applied_gain("020701") == 1.0 and sv.applied_gain("020700") == 1.0
    assert sv.factor_to_reference("020800") == 1.0
    assert sv.factor_to_reference("020701") == pytest.approx(1.185)
    f = sv.factor_to_reference("020201")
    assert f == pytest.approx(1.039 * 0.932 * 1.087 * 1.185)
    assert sv.factor_to_reference("030001", "020800") == 1.0  # 3.0 gain not significant


def test_correct_pixels_keeps_raw():
    px = pd.DataFrame({"orbit": [42000, 42100], "mode": ["OFFL", "OFFL"], "so2_1km": [1.0, 1.0]})
    c = sv.correct_pixels(px)
    assert list(c["version"]) == ["020701", "020800"]
    assert c["so2_1km"].round(3).tolist() == [1.185, 1.0] and c["so2_1km_raw"].tolist() == [1.0, 1.0]


def test_missing_orbit_left_uncorrected():
    assert sv.version_of(float("nan"), "OFFL") is None and sv.version_of(None, "NRTI") is None
    px = pd.DataFrame({"orbit": [float("nan"), 42000], "mode": ["OFFL", "OFFL"], "so2_1km": [1.0, 1.0]})
    c = sv.correct_pixels(px)
    assert c["version_factor"].tolist()[0] == 1.0 and c["so2_1km"].round(3).tolist() == [1.0, 1.185]


def test_straddles_december_2024_break():
    import pandas as pd
    from orbitcu.so2_versions import straddles_break
    P = lambda s: pd.Period(s, "M")
    assert straddles_break(P("2025-01"), P("2024-01"))
    assert straddles_break(P("2024-12"), P("2023-12"))
    assert not straddles_break(P("2026-03"), P("2025-03"))
    assert not straddles_break(P("2024-06"), P("2023-06"))


def test_so2_ratio_skips_break_for_weak_sources_only():
    import numpy as np
    import pandas as pd
    from orbitcu.production import so2_ratio
    months = pd.period_range("2023-10", "2025-03", freq="M")
    def frame(level):
        return pd.DataFrame({"site_id": "S", "period": months.astype(str),
                             "E_kt_yr": np.full(len(months), level), "t_stat": 10.0,
                             "available_at": "2025-06-01T00:00:00Z"})
    dec = pd.Timestamp("2025-06-01", tz="UTC")
    # weak source: Jan-Mar 2025 vs Jan-Mar 2024 straddles the break -> no ratio
    assert np.isnan(so2_ratio(frame(10.0), "S", pd.Period("2025-01", "M"), pd.Period("2025-03", "M"), dec))
    # strong source: compared as usual
    assert so2_ratio(frame(200.0), "S", pd.Period("2025-01", "M"), pd.Period("2025-03", "M"), dec) == 1.0
