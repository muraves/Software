# simReco_muraves/io/ttree.py

"""Write and read back the simulation's ROOT trees as TTrees (#34).

uproot writes ``file[name] = data`` as a TTree up to version 5.6 and as an
RNTuple from 5.7, and a TTree branch can hold only one variable-length
level per event. So the simulation writes every tree with ``mktree`` +
``extend`` (always a TTree, whatever the uproot version, as the data
chain), and stores a list of lists per event as the data chain does:
the values flattened into one list per event, with the same branch name,
plus a counts branch with the length of each inner list. The reader puts
the inner lists back from the counts.
"""

from __future__ import annotations

from typing import Mapping, Sequence

import awkward as ak
import numpy as np


def _as_array(values):
    if isinstance(values, (np.ndarray, ak.Array)):
        return values
    return ak.Array(values)


def _branch_type(array):
    if isinstance(array, np.ndarray):
        return array.dtype
    return array.type


def write_ttree(root_file, name: str, columns: Mapping[str, object]) -> None:
    """Write *columns* (one entry per row) as the TTree *name* of an open
    uproot file. A column with more than one variable-length level is
    refused: flatten it first with flatten_nested()."""
    arrays = {key: _as_array(values) for key, values in columns.items()}

    for key, array in arrays.items():
        if isinstance(array, ak.Array) and array.ndim > 2:
            raise ValueError(
                f"branch {key!r} has {array.ndim - 1} variable-length levels "
                f"(type {array.type}); a TTree branch holds one: store it "
                "with flatten_nested()"
            )

    tree = root_file.mktree(name, {key: _branch_type(array) for key, array in arrays.items()})
    if arrays and len(next(iter(arrays.values()))) > 0:
        tree.extend(arrays)


def _same_counts(a, b) -> bool:
    return bool(ak.all(ak.num(a) == ak.num(b))) and bool(ak.all(ak.flatten(a) == ak.flatten(b)))


def flatten_nested(
    payload: dict[str, object],
    groups: Mapping[str, Sequence[str]],
) -> dict[str, object]:
    """Flatten the lists of lists of *payload*, for write_ttree().

    *groups* maps a counts branch to the branches it describes, which must
    have the same inner lengths: for each event the counts branch holds the
    length of every inner list, and each member becomes the flat list of
    its values. Returns a new payload; members absent from *payload* are
    skipped."""
    flat = dict(payload)

    for counts_name, members in groups.items():
        present = [m for m in members if m in flat]
        if not present:
            continue

        counts = None
        for member in present:
            array = _as_array(flat[member])
            member_counts = ak.num(array, axis=2)
            if counts is None:
                counts = member_counts
            elif not _same_counts(member_counts, counts):
                raise ValueError(
                    f"{member} does not have the inner lengths of {present[0]}: "
                    f"they cannot share the counts branch {counts_name}"
                )
            flat[member] = ak.flatten(array, axis=2)

        flat[counts_name] = counts

    return flat


def unflatten_nested(
    arrays: ak.Array,
    groups: Mapping[str, Sequence[str]],
) -> ak.Array:
    """Inverse of flatten_nested() on the arrays read from a TTree.

    Groups whose counts branch is absent are left as they are (files
    written before #34, e.g. RNTuples with nested lists)."""
    for counts_name, members in groups.items():
        if counts_name not in arrays.fields:
            continue

        counts = arrays[counts_name]
        inner = ak.flatten(counts)
        per_event = ak.num(counts)

        for member in members:
            if member not in arrays.fields:
                continue
            values = ak.unflatten(ak.flatten(arrays[member]), inner)
            arrays = ak.with_field(arrays, ak.unflatten(values, per_event), member)

    return arrays
