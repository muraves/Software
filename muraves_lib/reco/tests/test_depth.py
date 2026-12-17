"""Tests of muraves_lib.reco.depth (method B: depth of 2-bar clusters).

Run inside the muraves container:
    python -m pytest muraves_lib/reco/tests
"""

from __future__ import annotations

import math
import random

import pytest

from muraves_lib.reco.depth import NOMINAL_H_OVER_P, cluster_depths, depth_correction_enabled, plane_depths
from muraves_lib.reco.reco_config import get_reco_config

C0 = -0.51975
PITCH = 0.0165
N_STRIPS = 64
H = NOMINAL_H_OVER_P * PITCH  # bar height


def reference_depth(position: float, size: int, h_over_p: float) -> float:
    """Copy of the residual-shape study's depth() (truth_size2_2dpoint_vs_posttrack.py), scalar
    form, with the Geant4 orientation (+1), now the only one (issue #36)."""
    k = math.floor((position - C0) / PITCH)
    boundary = C0 + (k + 0.5) * PITCH
    sign = 1.0 if k % 2 == 0 else -1.0
    return -sign * h_over_p * (position - boundary) if size == 2 else 0.0


def pair_positions(n: int, seed: int = 1) -> list[float]:
    """Random 2-strip cluster positions: between the centres of strips k and k+1."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        k = rng.randrange(N_STRIPS - 1)
        out.append(C0 + (k + rng.uniform(0.001, 0.999)) * PITCH)
    return out


def test_only_two_strip_clusters_get_a_depth():
    positions = [C0 + 3.4 * PITCH] * 5
    depths = cluster_depths(positions, [1, 2, 3, 4, 0], C0, PITCH)
    assert depths[0] == 0.0 and depths[2:] == [0.0, 0.0, 0.0]
    assert depths[1] != 0.0


def test_empty_plane():
    assert cluster_depths([], [], C0, PITCH) == []


def test_depth_stays_inside_the_plane():
    positions = pair_positions(5000)
    depths = cluster_depths(positions, [2] * len(positions), C0, PITCH)
    assert max(abs(d) for d in depths) <= H / 2 + 1e-12


def test_point_on_the_boundary_is_at_the_plane_centre():
    for k in (0, 1, 30, 31, 62):
        boundary = C0 + (k + 0.5) * PITCH
        assert cluster_depths([boundary], [2], C0, PITCH) == pytest.approx([0.0], abs=1e-15)


def test_sign_flips_with_parity():
    offset = 0.3 * PITCH  # same offset above the pair boundary, for an even and an odd lower strip
    even = C0 + (10 + 0.5) * PITCH + offset
    odd = C0 + (11 + 0.5) * PITCH + offset
    depths = cluster_depths([even, odd], [2, 2], C0, PITCH)
    assert depths[0] == pytest.approx(-depths[1])
    # even lower strip, "\" face: a point above the boundary is crossed at negative depth
    assert depths[0] == pytest.approx(-NOMINAL_H_OVER_P * offset)


def test_point_on_the_face_is_mapped_to_its_depth():
    """A point placed on the shared face (Geant4 geometry) comes back at its true depth."""
    for k in (4, 5):  # even lower strip: "\" face z = B - (p/h) x ; odd: "/" face z = B + (p/h) x
        boundary = C0 + (k + 0.5) * PITCH
        face_slope = (-1.0 if k % 2 == 0 else 1.0) / NOMINAL_H_OVER_P
        for x_true in (-0.4 * H, -0.1 * H, 0.2 * H, 0.45 * H):
            z_face = boundary + face_slope * x_true
            assert cluster_depths([z_face], [2], C0, PITCH) == pytest.approx([x_true], abs=1e-12)


def test_matches_the_study_implementation():
    positions = pair_positions(2000, seed=7)
    sizes = [random.Random(i).choice([1, 2, 2, 3]) for i in range(len(positions))]
    for h_over_p in (NOMINAL_H_OVER_P, 0.7):
        got = cluster_depths(positions, sizes, C0, PITCH, h_over_p)
        want = [reference_depth(p, s, h_over_p) for p, s in zip(positions, sizes)]
        assert got == pytest.approx(want, abs=1e-15)


def test_bad_inputs():
    with pytest.raises(ValueError):
        cluster_depths([0.0, 0.1], [2], C0, PITCH)


# --- configuration -------------------------------------------------------------------------


def _config(enabled, h_over_p=NOMINAL_H_OVER_P):
    return {
        "depth_correction": {"enabled": enabled, "h_over_p": h_over_p},
        "strips": {"first_strip_pos": C0, "adjacent_strips_distance": PITCH},
    }


def test_disabled_or_missing_switch_means_no_depth():
    assert not depth_correction_enabled(_config(False))
    assert not depth_correction_enabled({})
    assert depth_correction_enabled(_config(True))


def test_plane_depths():
    """plane_depths = cluster_depths with geometry and h/p from the configuration."""
    positions = [C0 + 10.3 * PITCH, C0 + 11.6 * PITCH, C0 + 20.0 * PITCH]
    sizes = [2, 2, 1]
    assert plane_depths(_config(True, h_over_p=0.7), positions, sizes) == cluster_depths(
        positions, sizes, C0, PITCH, h_over_p=0.7
    )
    assert plane_depths(_config(False), positions, sizes) == [0.0] * 3
    with pytest.raises(ValueError):
        plane_depths(_config(False), positions, [2])


@pytest.mark.parametrize("chain", ["data", "simulation"])
def test_chains_in_step(chain):
    """Both chains read the same switch and h_over_p (shared parameters) and have no
    per-chain orientation any more: data and simulation are reconstructed the same way."""
    cfg = get_reco_config(chain=chain)
    assert cfg["depth_correction"]["enabled"] is True
    assert cfg["depth_correction"]["h_over_p"] == pytest.approx(NOMINAL_H_OVER_P)
    assert "depth_face_orientation" not in cfg
    strips = cfg["strips"]
    assert strips["first_strip_pos"] == C0 and strips["adjacent_strips_distance"] == PITCH


def test_data_strip_direction():
    """The depth sign assumes k along +z / +y: in the data the Y strips are read in reverse
    (electronics.reverse_strips, issue #36)."""
    cfg = get_reco_config(chain="data")
    reverse = {k: v for k, v in cfg["electronics"]["reverse_strips"].items() if not k.startswith("_")}
    assert reverse == {"z": False, "y": True}
