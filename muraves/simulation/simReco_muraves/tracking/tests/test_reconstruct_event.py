# simReco_muraves/tracking/tests/test_reconstruct_event.py

"""reconstruct_event: plane-4 selection, and whole tracks end to end.

The end-to-end tests push a synthetic straight track with known slopes
through the full per-event reconstruction and compare the reconstructed
angles with the ones the slopes imply. That makes them a regression
test for the Phase II geometry bug, where tracking ran on plane indices
instead of plane positions and the three-plane theta came out near
10.9 degrees instead of 32.4.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from muraves_lib.reco.reco_config import get_reco_config
from simReco_muraves.models.cluster_record import ClusterRecord
from simReco_muraves.models.tracking_event import TrackingEvent
from simReco_muraves.tracking import reconstruction_adapter as ra
from muraves_lib.reco.angular_coordinates import TrackAngularCoordinates
from simReco_muraves.tracking.event_builder_adapter import (
    build_tracking_events,
)


X_POS = [-0.265, 0.0, 0.262, 1.475]
Z_ADD = [0.292, 0.251, 0.207, 0.0]
Y_ADD = [0.0, 0.0, 0.0, 0.0]

SLOPE_XZ = 0.12
SLOPE_XY = 0.08


# ----------------------------------------------------------------------
# Plane-4 selection helpers
# ----------------------------------------------------------------------

def test_texp_flag_values():
    assert ra.TEXP_NULL_NOT_PROMOTED == -1
    assert ra.TEXP_NULL_TRUE == 1
    assert ra.TEXP_NULL_FALSE == 0


def test_best_3p_index_is_minus_one_without_tracks():
    tracks = SimpleNamespace(BestChi_index=3, BestEnergy_index=3)

    assert ra._select_best_3p_index(tracks, 0) == -1


@pytest.mark.parametrize("best_chi, best_energy", [(2, 2), (2, 5), (-1, 4)])
def test_best_3p_index_is_the_best_chi_square(best_chi, best_energy):
    """Ported verbatim; both branches currently give BestChi_index."""
    tracks = SimpleNamespace(BestChi_index=best_chi, BestEnergy_index=best_energy)

    assert ra._select_best_3p_index(tracks, 4) == best_chi


def test_texp_table_follows_the_candidate_layout():
    plane4_texp = [5.0, -1.0, 7.0]

    assert ra._build_plane4_texp_table([[2.0, 0.0], [1.0]], plane4_texp) == [
        [7.0, 5.0],
        [-1.0],
    ]


def test_texp_table_marks_out_of_range_candidates():
    assert ra._build_plane4_texp_table([[0.0, 3.0]], [5.0]) == [[5.0, -1.0]]


def test_candidate_is_the_first_with_a_positive_texp():
    assert ra._select_plane4_candidate([[-1.0, 0.0, 4.0, 6.0]], 0) == (
        2,
        ra.TEXP_NULL_FALSE,
    )


def test_candidate_falls_back_to_the_first_without_a_valid_texp():
    assert ra._select_plane4_candidate([[-1.0, 0.0]], 0) == (
        0,
        ra.TEXP_NULL_TRUE,
    )


@pytest.mark.parametrize("row", [-1, 1, 5])
def test_candidate_falls_back_for_an_unreachable_row(row):
    assert ra._select_plane4_candidate([[4.0]], row) == (0, ra.TEXP_NULL_TRUE)


# ----------------------------------------------------------------------
# Whole tracks
# ----------------------------------------------------------------------

def line(intercept, slope, offsets, stations, texps):
    return [
        ClusterRecord(
            process_id=1,
            event=10,
            station=station,
            cluster_id=0,
            cluster_multiplicity=1,
            cluster_energy=30.0,
            cluster_position=intercept + slope * x - offset,
            cluster_size=1,
            cluster_time=texp,
            cluster_time_spread=0.0,
            strip_ids=[10],
            strip_energies=[30.0],
        )
        for x, offset, station, texp in zip(X_POS, offsets, stations, texps)
    ]


def straight_event(texp_plane4=1.0):
    texps = (1.0, 1.0, 1.0, texp_plane4)
    clusters = (
        line(0.02, SLOPE_XZ, Z_ADD, (8, 9, 10, 11), texps)
        + line(-0.03, SLOPE_XY, Y_ADD, (0, 1, 2, 3), texps)
    )
    return build_tracking_events(clusters)[0]


def reconstruct(event, x_pos=X_POS):
    return ra.reconstruct_event(
        event,
        x_pos=x_pos,
        z_add=Z_ADD,
        y_add=Y_ADD,
        sigma_z=0.004,
        sigma_y=0.0035,
        proximity_cut_xz=0.020,
        proximity_cut_xy=0.0175,
        tracking_cfg=get_reco_config(chain="simulation")["tracking"],
        strips_cfg=get_reco_config(chain="simulation")["strips"],
    )


def expected_angles():
    return TrackAngularCoordinates(SLOPE_XY, SLOPE_XZ, X_POS[0], X_POS[3])


def test_identity_is_carried_through():
    result = reconstruct(straight_event())

    assert (result.process_id, result.event) == (1, 10)


def test_straight_track_is_promoted_to_four_planes():
    result = reconstruct(straight_event())

    assert result.best_track_xz_index == 0
    assert result.best_track_xy_index == 0
    assert result.track_3p_of_4p_index_xz == 0
    assert result.track_4p_index_xz == 0
    assert result.best_track_4p_is_texp_null_xz == ra.TEXP_NULL_FALSE
    assert result.best_track_4p_is_texp_null_xy == ra.TEXP_NULL_FALSE
    assert result.best_track_3p_chi_square_xz == pytest.approx(0.0, abs=1e-9)
    assert result.best_track_4p_chi_square_xz == pytest.approx(0.0, abs=1e-9)
    assert result.best_track_4p_chi_square_xy == pytest.approx(0.0, abs=1e-9)


def test_four_plane_angles_match_the_generating_slopes():
    """Regression test for the Phase II plane-index geometry bug."""
    result = reconstruct(straight_event())

    theta, phi = expected_angles()

    assert result.theta_4p == pytest.approx(theta)
    assert result.phi_4p == pytest.approx(phi)


def test_three_plane_angles_match_the_generating_slopes():
    result = reconstruct(straight_event())

    theta, phi = expected_angles()

    assert result.theta_3p == pytest.approx(theta)
    assert result.phi_3p == pytest.approx(phi)


def test_plane_indices_instead_of_positions_would_be_caught():
    """Shows the regression test above is sensitive to the old bug."""
    result = reconstruct(straight_event(), x_pos=[0.0, 1.0, 2.0, 3.0])

    assert result.theta_4p != pytest.approx(expected_angles()[0], abs=0.5)


@pytest.mark.parametrize("time", [0.0, -1.0])
def test_the_geant4_time_is_not_a_time_expansion(time):
    """B3: a cluster time of 0 or less changes nothing, on any plane."""
    reference = reconstruct(straight_event())

    clusters = (
        line(0.02, SLOPE_XZ, Z_ADD, (8, 9, 10, 11), (time,) * 4)
        + line(-0.03, SLOPE_XY, Y_ADD, (0, 1, 2, 3), (time,) * 4)
    )
    result = reconstruct(build_tracking_events(clusters)[0])

    assert result.best_track_xz_index == reference.best_track_xz_index >= 0
    assert result.best_track_3p_chi_square_xz == reference.best_track_3p_chi_square_xz
    assert result.track_4p_index_xz == reference.track_4p_index_xz
    assert result.best_track_4p_is_texp_null_xz == ra.TEXP_NULL_FALSE
    assert result.best_track_4p_is_texp_null_xy == ra.TEXP_NULL_FALSE
    assert result.theta_4p == reference.theta_4p


def test_the_nearest_plane_4_candidate_wins_whatever_its_time():
    event = straight_event()
    on_line = event.z4[0]
    nearest = ClusterRecord(**{
        **vars(on_line),
        "cluster_position": on_line.cluster_position + 0.001,
        "cluster_time": -1.0,
    })
    event.z4 = [nearest, ClusterRecord(**{
        **vars(on_line),
        "cluster_position": on_line.cluster_position + 0.01,
    })]

    result = reconstruct(event)

    parent = result.track_3p_of_4p_index_xz
    inner = result.track_4p_index_xz

    assert inner == 0
    assert result.best_track_4p_is_texp_null_xz == ra.TEXP_NULL_FALSE
    assert result.tracks_xz.cluster_indices_4[parent][inner] == 0.0


def test_missing_plane_4_in_one_view_blocks_promotion_in_both():
    event = straight_event()
    event.z4 = []

    result = reconstruct(event)

    assert result.track_3p_of_4p_index_xz == -1
    assert result.track_3p_of_4p_index_xy == -1
    assert result.best_track_4p_is_texp_null_xz == ra.TEXP_NULL_NOT_PROMOTED
    assert result.best_track_4p_is_texp_null_xy == ra.TEXP_NULL_NOT_PROMOTED
    assert result.best_track_4p_chi_square_xz == -1.0
    assert result.theta_4p == -1.0


def test_empty_event_reconstructs_to_nothing():
    result = reconstruct(TrackingEvent(process_id=1, event=10))

    assert result.best_track_xz_index == -1
    assert result.best_track_3p_chi_square_xz == -1.0
    assert result.theta_3p == -1.0
    assert result.best_track_4p_is_texp_null_xz == ra.TEXP_NULL_NOT_PROMOTED


def test_tracked_record_takes_the_track_clusters_from_the_event():
    """TrackPosition/Energy/Time_* in TrackedData: one value per 3p track,
    from that track's cluster on the plane (the shared MakeTracks stores
    only the indices and positions, so the writer looks the rest up)."""
    from simReco_muraves.io.tracking_root_writer import build_tracked_event_record

    event = straight_event()
    result = reconstruct(event)
    record = build_tracked_event_record(event, result)

    for view, planes, offsets in (("xz", ("z1", "z2", "z3"), Z_ADD), ("xy", ("y1", "y2", "y3"), Y_ADD)):
        tracks = getattr(result, f"tracks_{view}")
        assert tracks.cluster_index_1, f"no {view} track to check"
        for k, plane in enumerate(planes, start=1):
            indices = getattr(tracks, f"cluster_index_{k}")
            clusters = getattr(event, plane)
            assert getattr(record, f"TrackPosition_{plane}") == [
                clusters[i].cluster_position + offsets[k - 1] for i in indices
            ]
            assert getattr(record, f"TrackEnergy_{plane}") == [clusters[i].cluster_energy for i in indices]
            assert getattr(record, f"TrackTime_{plane}") == [clusters[i].cluster_time for i in indices]


# ----------------------------------------------------------------------
# Depth of 2-bar clusters (method B, #32)
# ----------------------------------------------------------------------

SIM_CFG = get_reco_config(chain="simulation")


def two_bar_position(intercept, slope, x, offset, orientation=1):
    """Position of the 2-bar cluster crossed by the line, where the line
    crosses the face shared by the two bars: the solution of
    position + offset = intercept + slope * (x + Xc(position)), with
    Xc = -orientation * sign_k * h_over_p * (position - B) (depth.py).
    None when the solution leaves the strip pair it was solved for."""
    strips = SIM_CFG["strips"]
    c0 = float(strips["first_strip_pos"])
    pitch = float(strips["adjacent_strips_distance"])
    h_over_p = float(SIM_CFG["depth_correction"]["h_over_p"])

    guess = intercept + slope * x - offset
    k = int((guess - c0) // pitch)
    boundary = c0 + (k + 0.5) * pitch
    a = orientation * (1 if k % 2 == 0 else -1) * h_over_p
    position = (guess + slope * a * boundary) / (1 + slope * a)
    if int((position - c0) // pitch) != k or abs(position - boundary) < 0.1 * pitch:
        return None
    return position


def two_bar_event():
    """A steep straight track whose Z clusters are all 2-bar clusters:
    collinear only when each one is placed at its depth."""
    slope = 0.3
    for step in range(200):
        intercept = 0.001 + 0.0005 * step
        positions = [two_bar_position(intercept, slope, x, add) for x, add in zip(X_POS, Z_ADD)]
        if None not in positions:
            break
    else:
        raise AssertionError("no line crossing every plane inside a strip pair")

    clusters = [
        ClusterRecord(
            process_id=1, event=10, station=station, cluster_id=0,
            cluster_multiplicity=1, cluster_energy=30.0,
            cluster_position=position, cluster_size=size,
            cluster_time=1.0, cluster_time_spread=0.0,
            strip_ids=[10, 11][:size], strip_energies=[15.0, 15.0][:size],
        )
        for station, position, size in (
            [(s, p, 2) for s, p in zip((8, 9, 10, 11), positions)]
            + [(s, -0.03 + SLOPE_XY * x, 1) for s, x in zip((0, 1, 2, 3), X_POS)]
        )
    ]
    return build_tracking_events(clusters)[0]


def reconstruct_with_depths(event):
    return ra.reconstruct_event(
        event,
        x_pos=X_POS,
        z_add=Z_ADD,
        y_add=Y_ADD,
        sigma_z=0.004,
        sigma_y=0.0035,
        proximity_cut_xz=0.020,
        proximity_cut_xy=0.0175,
        tracking_cfg=SIM_CFG["tracking"],
        strips_cfg=SIM_CFG["strips"],
        reco_cfg=SIM_CFG,
        detector="NERO",
    )


def test_two_bar_clusters_are_fitted_at_their_depth():
    """The simulation passes the depths to MakeTracks, as the data chain does."""
    assert SIM_CFG["depth_correction"]["enabled"], "test needs the correction enabled"
    event = two_bar_event()

    with_depths = reconstruct_with_depths(event)
    without = reconstruct(event)

    assert with_depths.best_track_3p_chi_square_xz == pytest.approx(0.0, abs=1e-9)
    assert with_depths.best_track_4p_chi_square_xz == pytest.approx(0.0, abs=1e-9)
    assert with_depths.tracks_xz.slopes_3p[with_depths.best_track_xz_index] == pytest.approx(0.3)
    assert without.best_track_3p_chi_square_xz > 1e-3

    # 1-strip clusters (here the whole Y view) stay at the plane centre.
    assert with_depths.cluster_depths_y == [[0.0]] * 4
    assert all(d[0] != 0.0 for d in with_depths.cluster_depths_z)
    assert without.cluster_depths_z is None


def test_depths_are_those_of_plane_depths():
    from muraves_lib.reco.depth import plane_depths

    event = two_bar_event()
    result = reconstruct_with_depths(event)
    for k, plane in enumerate(("z1", "z2", "z3", "z4")):
        clusters = getattr(event, plane)
        assert result.cluster_depths_z[k] == plane_depths(
            SIM_CFG, "NERO", "z",
            [c.cluster_position for c in clusters], [c.cluster_size for c in clusters],
        )


def test_config_and_detector_go_together():
    with pytest.raises(ValueError, match="both or neither"):
        ra.reconstruct_event(
            straight_event(), x_pos=X_POS, z_add=Z_ADD, y_add=Y_ADD,
            sigma_z=0.004, sigma_y=0.0035, proximity_cut_xz=0.020, proximity_cut_xy=0.0175,
            tracking_cfg=SIM_CFG["tracking"], reco_cfg=SIM_CFG,
        )


def test_depth_parameters_record_the_correction():
    assert ra.depth_parameters(SIM_CFG, "NERO") == {
        "depth_correction_applied": True,
        "depth_face_orientation": {"z": 1, "y": 1},
        "depth_h_over_p": pytest.approx(SIM_CFG["depth_correction"]["h_over_p"]),
    }


def test_tracked_record_writes_the_cluster_depths():
    """ClusterDepth_{z,y}{1..4}: the depths of the fit, zeros without them."""
    from simReco_muraves.io.tracking_root_writer import (
        build_tracked_event_record,
        tracked_records_to_root_payload,
    )

    event = two_bar_event()
    result = reconstruct_with_depths(event)
    record = build_tracked_event_record(event, result)
    for k in range(4):
        assert getattr(record, f"ClusterDepth_z{k + 1}") == result.cluster_depths_z[k]
        assert getattr(record, f"ClusterDepth_y{k + 1}") == [0.0]

    payload = tracked_records_to_root_payload([record])
    for view in ("z", "y"):
        for plane in range(1, 5):
            assert f"ClusterDepth_{view}{plane}" in payload

    plain = build_tracked_event_record(event, reconstruct(event))
    assert plain.ClusterDepth_z2 == [0.0]
