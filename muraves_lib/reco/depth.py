"""Depth of 2-bar clusters inside a plane (method B of the residual-shape study).

The bars of a plane are triangles with alternating orientation (△ ▽ △ ▽ ...). A cluster of
two adjacent strips {k, k+1} means the muon crossed the face shared by the two bars, so
the cluster position measures where the track crosses that face. That is a 2D point:
position ``z_c`` at depth ``Xc`` with respect to the plane centre::

    k      = floor((z_c - first_strip_pos) / pitch)     # lower strip of the pair
    B      = first_strip_pos + (k + 1/2) * pitch        # shared face at the plane centre
    sign_k = +1 if k is even else -1
    Xc     = -sign_k * (h/p) * (z_c - B)

``|Xc| <= h/2`` by construction. Clusters of any other size get ``Xc = 0``, i.e. they stay
at the plane centre as before. The track fit then uses the point
``(x_pos + Xc, z_c + z_add)``.

The sign assumes that an (even, odd) strip pair shares a "\\" face (dz/dx < 0), as in the
Geant4 geometry. This holds in both chains and both views because the strip index k grows
along +z / +y everywhere: in the data the Y strips are read in reverse order for that
(``electronics.reverse_strips``, issue #36). Before #36 the data Y view needed the opposite
sign, which was set by a per-chain ``depth_face_orientation`` parameter, now removed.

The switch (``enabled``) and ``h_over_p`` are in the ``depth_correction`` section of the
shared parameters, the same for both chains. ``plane_depths`` reads them: it is the entry
point for both chains.

Configuration and validation: ``muraves_lib/configuration/README.md`` (``depth_correction``).
"""

from __future__ import annotations

import math
from typing import Any, Sequence

# Bar height / strip pitch of the nominal geometry: the triangle faces have
# |dz/dx| = 0.97 = pitch / height (checked on the Geant4 geometry of the simulation).
# The reconstruction takes the value from ``depth_correction.h_over_p`` in the configuration.
NOMINAL_H_OVER_P = 1.0 / 0.97

def cluster_depths(
    positions: Sequence[float],
    sizes: Sequence[int],
    first_strip_pos: float,
    pitch: float,
    h_over_p: float = NOMINAL_H_OVER_P,
) -> list[float]:
    """Depth Xc [m] of each cluster of one plane: non-zero only for 2-strip clusters.

    ``positions`` are the cluster positions in the cluster frame (``ClustersPositions``,
    without ``z_add``/``y_add``) and ``sizes`` the matching ``ClustersSize``.
    """
    if len(positions) != len(sizes):
        raise ValueError(f"{len(positions)} cluster positions but {len(sizes)} cluster sizes")

    depths: list[float] = []
    for position, size in zip(positions, sizes):
        if size != 2:
            depths.append(0.0)
            continue
        k = math.floor((position - first_strip_pos) / pitch)
        boundary = first_strip_pos + (k + 0.5) * pitch
        sign_k = 1.0 if k % 2 == 0 else -1.0
        depths.append(-sign_k * h_over_p * (position - boundary))
    return depths


def depth_correction_enabled(config: dict[str, Any]) -> bool:
    """True when the ``depth_correction`` section exists and is enabled."""
    return bool(config.get("depth_correction", {}).get("enabled", False))


def plane_depths(
    config: dict[str, Any],
    positions: Sequence[float],
    sizes: Sequence[int],
) -> list[float]:
    """Depth Xc [m] of the clusters of one plane, from the reconstruction configuration.

    Reads the strip geometry (``strips``) and the switch and ``h_over_p``
    (``depth_correction``) and calls ``cluster_depths``; all zeros when the correction is
    disabled. The same for every hodoscope and both views. Use it in every chain, so that
    the depths are computed in one place.
    """
    if not depth_correction_enabled(config):
        if len(positions) != len(sizes):
            raise ValueError(f"{len(positions)} cluster positions but {len(sizes)} cluster sizes")
        return [0.0] * len(positions)
    strips = config["strips"]
    return cluster_depths(
        positions,
        sizes,
        float(strips["first_strip_pos"]),
        float(strips["adjacent_strips_distance"]),
        h_over_p=float(config["depth_correction"]["h_over_p"]),
    )
