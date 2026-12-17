"""first_strip_pos is a common offset of every plane (#40).

The value moved from -0.528 m (= -32 pitch, the C++ constant) to -0.51975 m (= -31.5 pitch, a
plane centred as in Geant4). The same offset is added to every strip of every plane and view,
so the change must be a rigid translation by DELTA = +8.25 mm: positions and intercepts move by
DELTA, and everything else (slopes, chi2, residues, cluster and track selection, depths of
2-bar clusters, time expansions) stays the same. These tests run the reconstruction from strip
deposits to tracks with both values and check exactly that.
"""

import math
import random
from dataclasses import asdict

import pytest

from muraves_lib.reco.cluster_lists import CreateClusterList, DeterministicSmearingRNG
from muraves_lib.reco.depth import cluster_depths
from muraves_lib.reco.reco_config import get_reco_config
from muraves_lib.reco.tracking import MakeTracks

OLD_C0 = -0.528
NEW_C0 = -0.51975
PITCH = 0.0165
N_STRIPS = 64
DELTA = NEW_C0 - OLD_C0

CFG = get_reco_config(chain="data")
CLUSTER_CFG = CFG["cluster_lists"]
TRACKING_CFG = CFG["tracking"]
S1, S2, S3 = (float(CFG["reconstruction"]["cluster_thresholds"][k]) for k in ("s1", "s2", "s3"))
SIGMA = float(CFG["reconstruction"]["sigma_z"])
PROXIMITY = float(CFG["reconstruction"]["proximity_sigma_multiplier"]) * SIGMA
X_POS = [float(v) for v in CFG["detector_geometry"]["NERO"]["x_pos"]]
Z_ADD = [float(v) for v in CFG["detector_geometry"]["NERO"]["z_add"]]
MASK_1, MASK_2 = list(range(32)), list(range(32))

# Fields that are absolute positions: they move by DELTA. All the others must not change.
SHIFTED_CLUSTER_FIELDS = {"ClustersPositions", "StripsPositions"}
SHIFTED_TRACK_FIELDS = {
    "intercepts_3p", "position_c1", "position_c2", "position_c3", "positions_c4",
    "intercept_4p", "ExpectedPosition_OnPlane4th",
}
# ScatteringAngles [deg] come from acos of a law-of-cosines ratio close to 1, which turns the
# rounding of the shifted positions (~1e-16 m) into ~1e-8 deg: compare them at 1e-6 deg.
LOOSE_TRACK_FIELDS = {"ScatteringAngles": 1e-6}


def strips_cfg(c0: float) -> dict:
    return {"first_strip_pos": c0, "adjacent_strips_distance": PITCH, "n_strips": N_STRIPS}


def test_configuration_is_centred():
    """Both chains use the centred value: strip 0 and strip 63 symmetric around 0."""
    for chain in ("data", "simulation"):
        strips = get_reco_config(chain=chain)["strips"]
        c0, pitch, n = strips["first_strip_pos"], strips["adjacent_strips_distance"], strips["n_strips"]
        assert c0 == pytest.approx(-(n - 1) / 2 * pitch, abs=1e-12)
        assert c0 == pytest.approx(NEW_C0, abs=1e-12)


def make_deposits(rng: random.Random, q: float, s: float, plane: int) -> list[float]:
    """Deposits of one view of one plane: the strips crossed by the line z = q + s*x (1 to 3
    strips) plus 0 to 2 noise clusters. Strip k is placed with the new (centred) value; the
    deposits are the same whichever value the reconstruction uses."""
    deposits = [0.0] * N_STRIPS
    z = q + s * X_POS[plane] - Z_ADD[plane]
    k = math.floor((z - NEW_C0) / PITCH + 0.5)
    for i in range(rng.choice([1, 2, 2, 3])):
        if 0 <= k + i < N_STRIPS:
            deposits[k + i] = rng.uniform(15.0, 200.0)
    for _ in range(rng.randint(0, 2)):
        start = rng.randrange(N_STRIPS)
        for i in range(rng.randint(1, 3)):
            if start + i < N_STRIPS:
                deposits[start + i] = max(deposits[start + i], rng.uniform(15.0, 200.0))
    return deposits


def reconstruct(all_deposits: list[list[float]], c0: float, seed: int):
    """Clusters, depths and tracks of one event, as MURAVES_reco does for one view."""
    strips = strips_cfg(c0)
    clusters = [
        CreateClusterList(
            deposits, S1, S2, S3, 1.0, 2.0, MASK_1, MASK_2,
            smearing_rng=DeterministicSmearingRNG(seed + plane),
            cluster_cfg=CLUSTER_CFG, strips_cfg=strips,
        )
        for plane, deposits in enumerate(all_deposits)
    ]
    positions = [c.ClustersPositions for c in clusters]
    depths = [cluster_depths(c.ClustersPositions, c.ClustersSize, c0, PITCH) for c in clusters]
    tracks = MakeTracks(
        *positions,
        *[c.ClustersEnergy for c in clusters],
        *[c.TimeExpansions for c in clusters],
        PROXIMITY, X_POS, Z_ADD, SIGMA,
        tracking_cfg=TRACKING_CFG, strips_cfg=strips,
        depth_1=depths[0], depth_2=depths[1], depth_3=depths[2], depth_4=depths[3],
    )
    return clusters, depths, tracks


def assert_same(a, b, shift: float, where: str, tol: float = 1e-9):
    """a == b + shift, element by element, for nested lists of numbers."""
    if isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b), where
        for i, (x, y) in enumerate(zip(a, b)):
            assert_same(x, y, shift, f"{where}[{i}]", tol)
    elif isinstance(a, int) and shift == 0.0:
        assert a == b, where
    else:
        assert a == pytest.approx(b + shift, abs=tol), where


def test_rigid_translation():
    rng = random.Random(40)
    n_tracks_3p = n_tracks_4p = n_two_bar = 0
    for event in range(300):
        q, s = rng.uniform(-0.3, 0.3), rng.uniform(-0.4, 0.4)
        all_deposits = [make_deposits(rng, q, s, plane) for plane in range(4)]
        old = reconstruct(all_deposits, OLD_C0, seed=1000 * event)
        new = reconstruct(all_deposits, NEW_C0, seed=1000 * event)

        for plane, (c_old, c_new) in enumerate(zip(old[0], new[0])):
            for name, value in asdict(c_new).items():
                shift = DELTA if name in SHIFTED_CLUSTER_FIELDS else 0.0
                assert_same(value, asdict(c_old)[name], shift, f"event {event} P{plane + 1} {name}")
        assert_same(new[1], old[1], 0.0, f"event {event} depths")
        for name, value in asdict(new[2]).items():
            shift = DELTA if name in SHIFTED_TRACK_FIELDS else 0.0
            tol = LOOSE_TRACK_FIELDS.get(name, 1e-9)
            assert_same(value, asdict(old[2])[name], shift, f"event {event} {name}", tol)

        n_tracks_3p += len(new[2].slopes_3p)
        n_tracks_4p += sum(len(t) for t in new[2].slope_4p)
        n_two_bar += sum(size == 2 for c in new[0] for size in c.ClustersSize)

    # the comparison is meaningful only if it covers tracks, 4p tracks and 2-bar clusters
    assert n_tracks_3p > 100 and n_tracks_4p > 50 and n_two_bar > 100
