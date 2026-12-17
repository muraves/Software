"""Strip order of the data chain (issue #36).

The Y boards are read in the reverse SPiROC-map order (electronics.reverse_strips) and the
Y planes are assembled like the Z planes. The plane strip index then grows along +y: for Y,
new k = 63 - old k, where "old" is the former reading (map order, boards in reversed order).
Z is unchanged.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from MURAVES_reco import _board_channel_order, _load_spiroc_mapping, _load_telescope_config, _strip_direction
from ReadEvent import ReadEvent
from muraves_lib.reco.cluster_lists import CreateClusterList
from muraves_lib.reco.reco_config import get_reco_config

MAPPING_DIR = Path(__file__).resolve().parents[4] / "muraves_lib" / "configuration" / "data" / "electronics_mapping"
SPIROC_CFG = MAPPING_DIR / "spiroc-hybrid-map.cfg"
HODOSCOPES = ("NERO", "BLU", "ROSSO")

CFG = get_reco_config(chain="data")
ELECTRONICS = CFG["electronics"]
READ_EVENT = CFG["read_event"]
N_BOARDS = int(ELECTRONICS["n_boards"])
N_CHANNELS = int(ELECTRONICS["n_channels"])

# Y plane n: boards (first, second) in telescope*.cfg row order.
Y_PLANE_BOARDS = {1: (2, 3), 2: (6, 7), 3: (10, 11), 4: (14, 15)}


def _orders(color: str = "NERO"):
    sorted_channels = _load_spiroc_mapping(SPIROC_CFG)
    _, views = _load_telescope_config(MAPPING_DIR / f"telescope{color}.cfg")
    return sorted_channels, views, _board_channel_order(sorted_channels, views[:N_BOARDS], ELECTRONICS["reverse_strips"])


@pytest.mark.parametrize("color", HODOSCOPES)
def test_board_channel_order(color):
    sorted_channels, views, order = _orders(color)
    assert len(order) == N_BOARDS
    for board, label in enumerate(views[:N_BOARDS]):
        if label.startswith("y"):
            assert order[board] == sorted_channels[::-1], board
        else:
            assert order[board] == sorted_channels, board
    # every Y plane is made of two Y boards, in the same slots as the Z planes (+2)
    for first, second in Y_PLANE_BOARDS.values():
        assert views[first].startswith("y") and views[second].startswith("y")
        assert views[first - 2].startswith("x") and views[second - 2].startswith("x")


def test_board_channel_order_rejects_bad_input():
    sorted_channels = _load_spiroc_mapping(SPIROC_CFG)
    with pytest.raises(ValueError, match="unknown view label"):
        _board_channel_order(sorted_channels, ["x1", "w1"], {"z": False, "y": True})
    with pytest.raises(ValueError, match="no entry for the y view"):
        _board_channel_order(sorted_channels, ["y1"], {"z": False})
    with pytest.raises(ValueError, match="true or false"):
        _board_channel_order(sorted_channels, ["y1"], {"z": False, "y": 1})


def _adc_line(adc, trigger_channels, time_exp):
    """A raw ADC line in the read_event column layout."""
    n_info = int(READ_EVENT["n_info_board"])
    fields = ["0"] * (N_BOARDS * n_info + int(READ_EVENT["trigger_mask_offset"]) + 1)
    fields[int(READ_EVENT["time_stamp_index"])] = "1234.5"
    sep = READ_EVENT["trigger_mask_separator"]
    for b in range(N_BOARDS):
        base = b * n_info
        fields[base + int(READ_EVENT["time_exp_offset"])] = str(time_exp[b])
        fields[base + int(READ_EVENT["trigger_mask_offset"])] = sep.join(str(c) for c in trigger_channels[b]) + sep
        for ch in range(N_CHANNELS):
            fields[int(READ_EVENT["adc_offset"]) + base + ch] = str(adc[b][ch])
    return "\t".join(fields) + "\n"


def _read(line, strip_indices):
    return ReadEvent(line, strip_indices, events_cfg=READ_EVENT, electronics_cfg=ELECTRONICS)


def test_read_event_per_board_order():
    sorted_channels, _, order = _orders()
    adc = [[1000 * b + ch for ch in range(N_CHANNELS)] for b in range(N_BOARDS)]
    trigger = [[31, 0, 5] for _ in range(N_BOARDS)]
    line = _adc_line(adc, trigger, [b + 0.5 for b in range(N_BOARDS)])

    # every board in map order: the reading of the C++ code, before #36
    old = _read(line, [sorted_channels] * N_BOARDS)
    new = _read(line, order)

    assert new.timeExp == old.timeExp and new.timeStamp == old.timeStamp == 1234.5
    for b in range(N_BOARDS):
        if b in {x for pair in Y_PLANE_BOARDS.values() for x in pair}:
            assert new.boards[b] == old.boards[b][::-1]
            assert new.TrMask_strips[b] == [31.0 - s for s in old.TrMask_strips[b]]
        else:
            assert new.boards[b] == old.boards[b]
            assert new.TrMask_strips[b] == old.TrMask_strips[b]
    # hybrid STRIP 1 is channel 31: board strip 0 in map order, 31 when reversed
    assert old.TrMask_strips[2][0] == 0.0 and new.TrMask_strips[2][0] == 31.0


def test_read_event_needs_one_list_per_board():
    sorted_channels, _, order = _orders()
    line = _adc_line([[0] * N_CHANNELS] * N_BOARDS, [[0]] * N_BOARDS, [0.0] * N_BOARDS)
    with pytest.raises(ValueError, match="one channel list per board"):
        _read(line, sorted_channels)  # a single list for all boards
    with pytest.raises(ValueError, match="one channel list per board"):
        _read(line, order[:-1])


def _no_smearing_cluster_cfg():
    cfg = dict(CFG["cluster_lists"])
    cfg["single_strip_smearing_scale"] = 1  # int(+-0.00825) = 0: no single-strip smearing
    return cfg


def _clusters(event, first, second, cluster_cfg):
    deposits = event.boards[first] + event.boards[second]
    th = CFG["reconstruction"]["cluster_thresholds"]
    return CreateClusterList(
        deposits, float(th["s1"]), float(th["s2"]), float(th["s3"]),
        event.timeExp[first], event.timeExp[second],
        event.TrMask_strips[first], event.TrMask_strips[second],
        cluster_cfg=cluster_cfg, strips_cfg=CFG["strips"],
    )


@pytest.mark.parametrize("plane", sorted(Y_PLANE_BOARDS))
def test_y_plane_is_mirrored(plane):
    """Old Y plane [second, first] in map order vs new [first, second] reversed: same clusters
    with k -> 63 - k, so position -> 2 c0 + 63 pitch - position (= -position with the centred
    first_strip_pos c0 = -31.5 pitch, #40), and the same Texp."""
    sorted_channels, _, order = _orders()
    first, second = Y_PLANE_BOARDS[plane]
    pitch = float(CFG["strips"]["adjacent_strips_distance"])
    c0 = float(CFG["strips"]["first_strip_pos"])
    mirror = 2 * c0 + (int(CFG["strips"]["n_strips"]) - 1) * pitch  # 0 for a centred plane
    ped = 0.0
    adc = [[ped] * N_CHANNELS for _ in range(N_BOARDS)]
    # channel -> board strip in map order
    strip_of = {ch: s for s, ch in enumerate(sorted_channels)}
    channel_of = {s: ch for ch, s in strip_of.items()}
    # map-order strips: a 2-strip cluster on `first` (old k = 32 + 10, 11), a 1-strip cluster
    # on `second` (old k = 5), a 3-strip cluster across the board boundary (old k = 31 | 32, 33)
    hits = {first: {10: 40.0, 11: 25.0, 0: 30.0, 1: 12.0}, second: {5: 50.0, 31: 20.0}}
    for b, strips in hits.items():
        for s, e in strips.items():
            adc[b][channel_of[s]] = e
    trigger = [[] for _ in range(N_BOARDS)]
    for b, strips in hits.items():
        trigger[b] = [channel_of[s] for s in strips]
    line = _adc_line(adc, trigger, [100.0 + b for b in range(N_BOARDS)])

    cfg = _no_smearing_cluster_cfg()
    old = _clusters(_read(line, [sorted_channels] * N_BOARDS), second, first, cfg)
    new = _clusters(_read(line, order), first, second, cfg)

    assert len(old.ClustersEnergy) == 3
    assert new.ClustersEnergy == pytest.approx(old.ClustersEnergy)
    assert new.ClustersSize == old.ClustersSize
    assert new.ClustersPositions == pytest.approx([mirror - p for p in old.ClustersPositions], abs=1e-12)
    assert new.TimeExpansions == old.TimeExpansions
    for new_ids, old_ids in zip(new.StripsID, old.StripsID):
        assert sorted(new_ids) == sorted(63.0 - k for k in old_ids)


def test_strip_direction_in_metadata():
    """The convention written in the METADATA follows electronics.reverse_strips."""
    assert _strip_direction(ELECTRONICS["reverse_strips"]) == {"z": "+z", "y": "+y"}
    # the reading before #36 (map order everywhere) numbered Y along -y
    assert _strip_direction({"z": False, "y": False}) == {"z": "+z", "y": "-y"}
