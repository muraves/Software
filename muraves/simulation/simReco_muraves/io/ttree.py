# simReco_muraves/io/ttree.py

"""Write and read back the simulation's ROOT trees as TTrees (#34).

uproot writes ``file[name] = data`` as a TTree up to version 5.6 and as an
RNTuple from 5.7, and a TTree branch can hold only one variable-length
level per event. So the simulation writes every tree with ``mktree`` +
``extend`` (always a TTree, whatever the uproot version, as the data
chain), and stores a list of lists per event as the data chain does: the
values flattened into one list per event, with the same branch name. A
counts branch says how many values each inner list had, so the reader can
put the inner lists back exactly; the flat branches of a group can share
one counter, as in the data chain (``_SHARED_COUNTER_GROUPS`` of
MURAVES_reco.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

import awkward as ak
import numpy as np


@dataclass(frozen=True)
class NestedGroup:
    """Branches with a list of lists per event, stored flat with a counts branch.

    - ``counts``: the counts branch, per event one count per outer item;
    - ``members``: the branches it describes, all with the same inner lengths;
    - ``selector``: optional 0/1 branch with one value per count; only the
      counts whose selector is 1 have an inner list in the members. E.g.
      ``Ntracks_4p_xz`` has one count per 3-plane track (0 when the track
      misses plane 4), the 4-plane branches one list per track that
      ``Plane4th_isIntercepted_xz``;
    - ``shared_counter``: name of the group whose flat members share one
      ``n<name>`` counter in the file (as the data chain); None to leave
      uproot's own counter on each branch.
    """

    counts: str
    members: tuple[str, ...]
    selector: str | None = None
    shared_counter: str | None = None


def _as_array(values):
    if isinstance(values, (np.ndarray, ak.Array)):
        return values
    return ak.Array(values)


def _branch_type(array):
    if isinstance(array, np.ndarray):
        return array.dtype
    return array.type


def _with_shared_counters(arrays: dict, shared_counters: Mapping[str, Sequence[str]]) -> dict:
    """Zip the members of each group into one record column, in the place of
    its first member: uproot writes one TBranch per field, with the field's
    name, and one counter for the group."""
    group_of = {}
    for group, members in shared_counters.items():
        present = [m for m in members if m in arrays]
        if len(present) >= 2:
            group_of.update({m: (group, present) for m in present})

    merged = {}
    for key, array in arrays.items():
        if key not in group_of:
            merged[key] = array
            continue
        group, present = group_of[key]
        if group not in merged:
            merged[group] = ak.zip({m: arrays[m] for m in present})
    return merged


def write_ttree(
    root_file,
    name: str,
    columns: Mapping[str, object],
    shared_counters: Mapping[str, Sequence[str]] | None = None,
) -> None:
    """Write *columns* (one entry per row) as the TTree *name* of an open
    uproot file. A column with more than one variable-length level is
    refused: flatten it first with flatten_nested(). *shared_counters* maps
    a group name to jagged columns of the same lengths, written with the
    single counter ``n<group>`` instead of one each."""
    arrays = {key: _as_array(values) for key, values in columns.items()}

    for key, array in arrays.items():
        if isinstance(array, ak.Array) and array.ndim > 2:
            raise ValueError(
                f"branch {key!r} has {array.ndim - 1} variable-length levels "
                f"(type {array.type}); a TTree branch holds one: store it "
                "with flatten_nested()"
            )

    options = {}
    if shared_counters:
        arrays = _with_shared_counters(arrays, shared_counters)
        options["field_name"] = lambda outer, inner: inner

    tree = root_file.mktree(name, {key: _branch_type(array) for key, array in arrays.items()}, **options)
    if arrays and len(next(iter(arrays.values()))) > 0:
        tree.extend(arrays)


def _same_counts(a, b) -> bool:
    return bool(ak.all(ak.num(a) == ak.num(b))) and bool(ak.all(ak.flatten(a) == ak.flatten(b)))


def _inner_counts(arrays, group: NestedGroup):
    """Per event, the length of each inner list of the members: the counts,
    keeping only those whose selector is 1."""
    counts = arrays[group.counts]
    if group.selector is None:
        return counts
    selector = arrays[group.selector]
    if not bool(ak.all(ak.num(counts) == ak.num(selector))):
        raise ValueError(f"{group.counts} and {group.selector} do not have one value each per item")
    return counts[selector == 1]


def flatten_nested(
    payload: dict[str, object],
    groups: Sequence[NestedGroup],
) -> dict[str, object]:
    """Flatten the lists of lists of *payload*, for write_ttree().

    Each member of a group becomes, per event, the flat list of its values.
    If the counts branch is in *payload* it must describe the inner lists
    (checked); otherwise it is made from them (only for a group without
    selector). Returns a new payload; members absent from *payload* are
    skipped."""
    flat = dict(payload)

    for group in groups:
        present = [m for m in group.members if m in flat]
        if not present:
            continue

        lengths = None
        for member in present:
            array = _as_array(flat[member])
            member_lengths = ak.num(array, axis=2)
            if lengths is None:
                lengths = member_lengths
            elif not _same_counts(member_lengths, lengths):
                raise ValueError(
                    f"{member} does not have the inner lengths of {present[0]}: "
                    f"they cannot share the counts branch {group.counts}"
                )
            flat[member] = ak.flatten(array, axis=2)

        if group.counts in flat:
            if group.selector is not None and group.selector not in flat:
                raise ValueError(f"{group.counts} needs {group.selector}, which is not in the payload")
            described = {
                name: _as_array(flat[name]) for name in (group.counts, group.selector) if name is not None
            }
            if not _same_counts(_inner_counts(described, group), lengths):
                raise ValueError(f"{group.counts} does not give the inner lengths of {present[0]}")
        elif group.selector is not None:
            raise ValueError(f"{group.counts} is needed to store {present[0]} (its counts have a selector)")
        else:
            flat[group.counts] = lengths

    return flat


def unflatten_nested(
    arrays: ak.Array,
    groups: Sequence[NestedGroup],
) -> ak.Array:
    """Inverse of flatten_nested() on the arrays read from a TTree.

    For each event the counts must add up to the number of flat values of
    every member, otherwise the file is inconsistent and a ValueError names
    the first bad event: values are never moved from one event to another.
    Groups whose counts branch is absent are left as they are (files
    written before #34, e.g. RNTuples with nested lists)."""
    for group in groups:
        if group.counts not in arrays.fields:
            continue
        if group.selector is not None and group.selector not in arrays.fields:
            raise ValueError(f"{group.counts} needs {group.selector}, which is not in the file")

        inner = _inner_counts(arrays, group)
        per_event = ak.num(inner, axis=1)
        totals = ak.to_numpy(ak.sum(inner, axis=1))

        for member in group.members:
            if member not in arrays.fields or arrays[member].ndim > 2:
                continue  # absent, or still nested (written before #34)
            flat = arrays[member]
            n_values = ak.to_numpy(ak.num(flat, axis=1))
            bad = np.flatnonzero(n_values != totals)
            if len(bad):
                event = int(bad[0])
                raise ValueError(
                    f"{member}: entry {event} has {n_values[event]} values but {group.counts} "
                    f"counts {totals[event]}; the file is inconsistent ({len(bad)} entries)"
                )
            values = ak.unflatten(ak.flatten(flat), ak.flatten(inner))
            arrays = ak.with_field(arrays, ak.unflatten(values, per_event), member)

    return arrays
