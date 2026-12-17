# MURAVES configuration

All detector and reconstruction configuration files, shipped with `muraves_lib` so that
every workflow (data and simulation) reads the same values. Files are split by the
chain that uses them:

```
configuration/
├── shared/       used by both the data and the simulation chains
├── data/         used only by the data chain (muraves/tracks_reconstruction)
└── simulation/   used only by the simulation chain (digitization settings, NPE/cm calibration)
```

Workflow *run* settings (input/output paths, batch size, threads, cluster profile) are
not here: they stay next to each workflow, e.g. `muraves/tracks_reconstruction/config.yaml`.

## Reconstruction parameters (JSON)

| File | Sections |
|---|---|
| `shared/reco_parameters.json` | `detector_geometry`, `reconstruction`, `strips`, `cluster_lists`, `tracking`, `depth_correction` |
| `data/data_parameters.json` | `electronics` (incl. `reverse_strips`), `raw_files`, `read_event`, `pedestals`, `slow_control`, `data_runtime` |
| `simulation/simulation_parameters.json` | `digitization` |

They are loaded with `muraves_lib.reco.reco_config.get_reco_config(chain=...)`, which
merges, in order:

1. `shared/reco_parameters.json`;
2. the file of the chain (`chain="data"` → `data/data_parameters.json`;
   `chain="simulation"` → `simulation/simulation_parameters.json`);
3. an optional base file (`--base-config`);
4. an optional override file (`--config`, or `reco_override_file` in the workflow's `config.yaml`).

Every parameter is defined in exactly one file: a chain file that redefines a section of
the shared file is refused. Base and override files may only contain keys that already
exist in 1 + 2, so a misspelled or misplaced key stops the job instead of being ignored.
JSON has no comments: keys starting with `_` (`_about`, `_note`) are documentation and
are ignored by the code.

## `depth_correction` (shared)

Method B for 2-bar clusters ("depth correction"). The bars are triangles with alternating
orientation, so a cluster of two adjacent strips measures where the muon crosses the face
shared by the two bars: a 2D point at the depth `Xc` inside the plane, not a point at the
plane centre. With this correction the track fit places each 2-bar cluster at
`x_pos + Xc`; clusters of any other size stay at the plane centre. `Xc` comes from the
cluster position and the bar geometry only (`muraves_lib/reco/depth.py`):

```
k      = floor((z_c - first_strip_pos) / pitch)     # lower strip of the pair
B      = first_strip_pos + (k + 1/2) * pitch        # shared face at the plane centre
sign_k = +1 if k is even else -1
Xc     = -sign_k * h_over_p * (z_c - B)      # |Xc| <= h/2
```

Both chains compute the depths with `muraves_lib.reco.depth.plane_depths(cfg, positions,
sizes)`, which reads the parameters below. The sign assumes that an (even, odd) strip pair
shares a "\" face (dz/dx ≈ −0.97), as in the Geant4 geometry. This holds for every
hodoscope, both views and both chains, because the strip index grows along +z / +y
everywhere: in the data the Y strips are read in reverse order (`electronics.reverse_strips`,
issue [#36](https://github.com/muraves/Software/issues/36); see
`documentation/README.md`).

`depth_correction` is in `shared/reco_parameters.json`, so data and simulation always have
the same switch and the same h/p:

- `enabled`: `true` (since 2026-11-26). `false` gives exactly the reconstruction without
  depths. When `true`, every track quantity (P2 candidate cut, 3p/4p fits, residues, P4
  displacement, scattering angle) uses the depths, and the depth used for each cluster is
  written in the `ClusterDepth_{Z,Y}{1..4}` branches [m] (always written, 0 when not applied).
  Both chains pass the depths (the simulation since
  [#32](https://github.com/muraves/Software/issues/32)). If the correction is enabled and
  `MakeTracks` is called without depths, the tracks are fitted at the plane centre and a
  warning is logged once per process.
- `h_over_p`: bar height / strip pitch, the nominal geometric value 1/0.97. The data prefer a
  smaller value (about 0.7, MC about 0.85), to be studied before changing it.

Before #36 the data Y strip index ran along −y, and the data Y view needed the opposite sign.
That was set by a per-chain `depth_face_orientation` parameter (data: Z +1, Y −1, measured
from the parity of the lower strip of 2-bar clusters on steep tracks; simulation: +1), now
removed: with the Y strips read along +y the data parity is the Geant4 one. The simulation
writes the depths in `ClusterDepth_{z,y}{1..4}` (lower-case view, as its other TrackedData
branches).

**Residuals in v2 are taken at the cluster depth.** The `Residue_Track{3p,4p}_*` branches
are computed at `x_pos + ClusterDepth_*`, while the cluster positions (`ClusterPosition_*`,
`position_c*` of `MakeTracks`) still store only the coordinate along the plane (z or y). To
recompute a residual offline as `pos − (q + m·x)`, use `x = x_pos + ClusterDepth_*` of that
cluster, not the plane centre `x_pos`.

Validation (2026-11, h/p = 1/0.97): on 99 NERO good runs the P2 residual σ68 of the best 3p
track at |slope| 0.8–1.2 goes from 5.07 to 4.60 mm (Z) and from 5.33 to 4.54 mm (Y), and the
χ² < 2 fraction from 0.632 to 0.675 (Z) and from 0.554 to 0.625 (Y); in MC the slope error
vs truth goes from 14.0 to 12.7 mrad. In data the Y view gets slightly worse at |slope_xy|
0.6–0.8 and above 1.5. The number of 3p tracks changes by about −0.15 %.

## Data-only files

### `data/electronics_mapping/`

How the readout electronics are wired. Used by the reconstruction to turn raw ADC
values into strips on planes.

- `spiroc-hybrid-map.cfg`: for each strip (`STRIP`, 1–32), the SPIROC channel
  (`CANALI`) that reads it. The raw files store channels in electronics order; the
  reconstruction reorders them into strip order with this map.
- `telescope{ROSSO,NERO,BLU}.cfg`: one row per board. `n_scheda` is the board number in
  the raw file, `n_station` the station (1–4) and `type` the view (`x1`, `x2`, `y1`, `y2`).
  The reconstruction reads `n_station` and `type`, by column position; `n_mod` and
  `n_plane` are kept as readable identifiers. The plane positions are not here but in
  `detector_geometry` of `shared/reco_parameters.json`.

### `data/pedestal_1phe_values/`

Reference pedestal and 1-phe values per telescope and board (`ped_onephe_sk*.txt`),
from which the `2_PedAna` step builds the calibration files. See the README in that
folder for their origin.
