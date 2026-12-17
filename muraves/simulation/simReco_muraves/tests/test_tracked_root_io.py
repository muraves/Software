"""TrackedData is written as a real TTree and read back unchanged (#34).

Before #34, write_tracked_root wrote the lists of lists of TrackedData
(strip energies per cluster, plane-4 candidates per 3-plane track) as
such: uproot < 5.7 cannot store them in a TTree and failed, uproot >= 5.7
wrote an RNTuple instead. The tests that ran the tracking stage replaced
write_tracked_root with a stub, so nothing caught it. Here the file is
really written, in the container's uproot, and read back with the
reader of the golden "tracked" route.
"""

from __future__ import annotations

import dataclasses

import awkward as ak
import pytest
import uproot

from muraves_lib.reco.reco_config import get_reco_config
from simReco_muraves.io.tracked_root_reader import _read_arrays, load_tracked_events
from simReco_muraves.io.tracking_root_writer import (
    TRACKED_NESTED_GROUPS,
    build_tracked_event_record,
    tracked_records_to_root_payload,
    write_tracked_root,
)
from simReco_muraves.io.ttree import flatten_nested, write_ttree
from simReco_muraves.models.cluster_record import ClusterRecord
from simReco_muraves.tracking import reconstruction_adapter as ra
from simReco_muraves.tracking.event_builder_adapter import build_tracking_events

X_POS = [-0.265, 0.0, 0.262, 1.475]
Z_ADD = [0.292, 0.251, 0.207, 0.0]
Y_ADD = [0.0, 0.0, 0.0, 0.0]
Z_STATIONS = (8, 9, 10, 11)
Y_STATIONS = (0, 1, 2, 3)


def cluster(event, station, position, n_strips, energy=30.0):
    return ClusterRecord(
        process_id=1,
        event=event,
        station=station,
        cluster_id=0,
        cluster_multiplicity=1,
        cluster_energy=energy,
        cluster_position=position,
        cluster_size=min(n_strips, 2),
        cluster_time=1.0,
        cluster_time_spread=0.0,
        strip_ids=list(range(10, 10 + n_strips)),
        strip_energies=[energy / n_strips + i for i in range(n_strips)],
    )


def view_clusters(event, intercept, slope, offsets, stations, extra):
    """A straight track on the four planes; strips per cluster 1..3; with
    *extra*, a second plane-4 cluster close to the track (two plane-4
    candidates) and a second plane-2 cluster (two 3-plane tracks)."""
    records = [
        cluster(event, station, intercept + slope * x - offset, 1 + (event + plane) % 3)
        for plane, (x, offset, station) in enumerate(zip(X_POS, offsets, stations))
    ]
    if extra:
        x4, x2 = X_POS[3], X_POS[1]
        records.append(cluster(event, stations[3], intercept + slope * x4 - offsets[3] + 0.012, 3, 20.0))
        records.append(cluster(event, stations[1], intercept + slope * x2 - offsets[1] + 0.003, 2, 15.0))
    return records


def make_records(n_events=6):
    clusters = []
    for event in range(n_events):
        extra = event % 2 == 0
        clusters += view_clusters(event, 0.02 + 0.01 * event, 0.12, Z_ADD, Z_STATIONS, extra)
        clusters += view_clusters(event, -0.03, 0.08 - 0.01 * event, Y_ADD, Y_STATIONS, extra)
    cfg = get_reco_config(chain="simulation")
    records = []
    for tracking_event in build_tracking_events(clusters):
        result = ra.reconstruct_event(
            tracking_event,
            x_pos=X_POS, z_add=Z_ADD, y_add=Y_ADD,
            sigma_z=0.004, sigma_y=0.0035,
            proximity_cut_xz=0.020, proximity_cut_xy=0.0175,
            tracking_cfg=cfg["tracking"], strips_cfg=cfg["strips"],
        )
        records.append(build_tracked_event_record(tracking_event, result))
    return records


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    records = make_records()
    path = tmp_path_factory.mktemp("tracked") / "tracked.root"
    write_tracked_root(str(path), records)
    return path, records, tracked_records_to_root_payload(records)


def test_the_sample_has_lists_of_lists(written):
    """Otherwise the round trip below would prove nothing."""
    _, _, payload = written
    assert any(len(row) >= 2 for event in payload["Slope_4p_xz"] for row in event)
    assert any(len(row) >= 2 for event in payload["Slope_4p_xy"] for row in event)
    assert any(len(event) >= 2 for event in payload["Slope_4p_xz"])
    assert any(len(strips) >= 2 for event in payload["ClusterStripEnergies_z4"] for strips in event)


def test_it_is_a_ttree_with_one_variable_level_per_branch(written):
    path, records, _ = written
    with uproot.open(path) as root_file:
        tree = root_file["TrackedData"]
        assert tree.classname.startswith("TTree")
        assert tree.num_entries == len(records)
        arrays = tree.arrays(library="ak")
    assert all(arrays[name].ndim <= 2 for name in arrays.fields)
    assert set(TRACKED_NESTED_GROUPS) <= set(arrays.fields)


def test_flat_branches_are_the_values_of_the_inner_lists_in_a_row(written):
    """As the data chain stores them: Slope_4p_xz of an event is the
    candidates of all its 3-plane tracks, one after the other."""
    path, _, payload = written
    with uproot.open(path) as root_file:
        arrays = root_file["TrackedData"].arrays(library="ak")
    for counts_name, members in TRACKED_NESTED_GROUPS.items():
        for member in members:
            expected = [[value for inner in event for value in inner] for event in payload[member]]
            assert ak.to_list(arrays[member]) == expected, member
        assert ak.to_list(arrays[counts_name]) == [
            [len(inner) for inner in event] for event in payload[members[0]]
        ], counts_name


def test_every_branch_reads_back_unchanged(written):
    from simReco_muraves.io.tracked_root_reader import _read_arrays

    path, _, payload = written
    arrays = _read_arrays(str(path))
    for name, values in payload.items():
        assert ak.to_list(arrays[name]) == list(values), name


def test_the_tracked_route_reads_the_records(written):
    path, records, _ = written
    loaded = load_tracked_events(str(path))
    assert len(loaded) == len(records)
    for (planes, result), record in zip(loaded, records):
        assert (result.process_id, result.event) == (record.process_id, record.event)
        assert planes["z4"].strip_energies == record.ClusterStripEnergies_z4
        assert planes["y1"].strip_energies == record.ClusterStripEnergies_y1
        assert result.tracks_xz.cluster_indices_4 == record.cluster_c4_index_xz
        assert result.tracks_xy.ScatteringAngles == record.ScatteringAngle_xy
        assert result.tracks_xz.chiSquares_4p == record.chiSquare_4p_xz


def _branch_types(path):
    with uproot.open(path) as root_file:
        tree = root_file["TrackedData"]
        return tree.num_entries, {name: tree[name].typename for name in tree.keys()}


def test_a_chunk_without_tracks_has_the_branches_of_a_full_chunk(written, tmp_path):
    """A chunk where no event has a 3-plane track (all the 4-plane lists
    empty) or no record at all: the columns have no element type of their
    own, the declared ones are used, so every chunk has the same branches."""
    path, records, _ = written
    _, full_types = _branch_types(path)

    no_tracks = [
        dataclasses.replace(
            record,
            **{
                member: []
                for counts_name, members in TRACKED_NESTED_GROUPS.items()
                if counts_name.startswith("N4pCandidates_")
                for member in members
            },
        )
        for record in records
    ]
    for name, chunk in (("no_tracks", no_tracks), ("no_records", [])):
        out = tmp_path / f"{name}.root"
        write_tracked_root(str(out), chunk)
        n_entries, types = _branch_types(out)
        assert n_entries == len(chunk), name
        assert types == full_types, name
        if chunk:
            arrays = _read_arrays(str(out))
            assert ak.to_list(arrays["Slope_4p_xz"]) == [[] for _ in chunk]


def test_a_list_of_lists_is_refused(tmp_path):
    with uproot.recreate(tmp_path / "f.root") as root_file:
        with pytest.raises(ValueError, match="flatten_nested"):
            write_ttree(root_file, "T", {"x": [[[1.0], [2.0, 3.0]], []]})


def test_a_group_needs_the_same_inner_lengths():
    payload = {"a": [[[1.0], [2.0, 3.0]]], "b": [[[1.0, 2.0], [3.0]]]}
    with pytest.raises(ValueError, match="cannot share"):
        flatten_nested(payload, {"n": ["a", "b"]})
