MURAVES documentation
===

:blue_book: *This page describes the fundamental concepts needed to understand the data collected
by the MURAVES experiment: the detector, the trigger, the runs and the files they produce.*\
**Maintainer:** Alice Biolchini\
**Sources:** Mariaelena's and Samip's PhD theses, personal communications.

For how to process the data, see the
[tracks reconstruction README](../muraves/tracks_reconstruction/README.md).

## Data access

### Machines in Naples
Access is only possible from one of the MURAVES institutes (INFN Naples, Louvain-la-Neuve, Ghent,
VUB); from elsewhere, first connect through the VPN of your institute.
```bash
ssh -XY -l <username> 192.84.134.230 -p 65022 -o ServerAliveInterval=100
```
The DQM scripts are in `/media/muraves2/DataQualityMonitor`. Only a few MURAVES members have
write permission in the MURAVES directories, so copy the scripts to your home directory first.

### T2B (VUB)
- First access: https://t2bwiki.iihe.ac.be/First_access_to_t2b
- Cluster overview: https://t2bwiki.iihe.ac.be/Cluster_Overview

```bash
ssh -Y -i ~/.ssh/<id_rsa file> -o ServerAliveInterval=100 <username>@mshort.iihe.ac.be
```
To access a specific node of the cluster, replace `mshort` with `m1`, `m2`, `m3`, etc.

The raw data files copied from the muripper PC are in
`/pnfs/iihe/muraves/muraves_DATA/RAW_GZ/`.

## Coordinate system

*x*: direction crossing the volcano \
*yz*: detector front view \
*xy*: detector top view \
*zx*: detector side view

## Detector composition
The MURAVES experiment is made of 3 detectors (hodoscopes): ROSSO, BLU and NERO. They are placed in
the same container on the Vesuvius, but they look in different directions.\
Each hodoscope consists of four planes ($P_n$, with $n = 1,2,3,4$), each made of two subdetectors
(views), $P_{n,z}$ and $P_{n,y}$. The $P_{n,z}$ subdetector is made of 64 horizontal plastic
scintillator bars (along $y$), stacked along $z$: it measures the $z$ coordinate. Analogously,
$P_{n,y}$ consists of 64 vertical bars (along $z$), placed side by side along $y$: it measures the
$y$ coordinate. Each set of 32 scintillating bars is connected to one readout board, and
the remaining 32 bars to a second board, for a total of four boards per plane $P_n$.

### Physical layout
Confirmed on site (NERO):
- $P_1$ faces the volcano. $P_1$, $P_2$, $P_3$ form the front triplet; behind $P_3$ there is the
  lead wall, and $P_4$ is behind the lead (plane positions: `x_pos` in
  `muraves_lib/configuration/shared/reco_parameters.json`).
- The bars of the Y view are vertical and are read out by the boxes on top of each plane (two per
  plane, one per module). The bars of the Z view are horizontal and are read out on the sides.
- Facing the volcano (standing behind $P_4$), $+y$ is on the right, as in the Geant4 frame
  (right-handed, $x$ from $P_1$ to $P_4$, $z$ up).

### From the bars to the strip index
In the reconstruction each view of a plane is one row of 64 strips, numbered by the plane strip
index $k = 32 \cdot \text{slot} + s$: $s = 0..31$ is the strip of the board, and the slot (0 or 1)
says which of the two boards of the view it comes from. The position of strip $k$ is
$-519.75~\text{mm} + k \cdot 16.5~\text{mm}$ (the plane is centred, as in Geant4:
[#40](https://github.com/muraves/Software/issues/40)), so $k$ must grow along $+z$ (Z view) and $+y$ (Y view).

- **Wiring:** identical on every module, Z and Y: hybrid STRIP $n$ ↔ the same SPiROC channel
  (the one `spiroc-hybrid-map.cfg`, in `muraves_lib/configuration/data/electronics_mapping/`).
- **Z:** with that wiring and the way the Z modules are mounted, STRIP 1 → 32 runs along $+z$. The
  map order already matches the Geant4 direction, so nothing needs correcting.
- **Y:** same wiring, but each Y module is mounted the other way round with respect to the
  *Z-like orientation*, i.e. the one that would give the same numbering as Z and Geant4: module of
  the first board of the view at $-y$, module of the second board at $+y$, STRIP 1 at the $-y$ end
  of each module. In the detector (issue [#36](https://github.com/muraves/Software/issues/36)):
  - the modules are in the Z-like positions: first board ($4(n-1)+2$) at $-y$, second board
    ($4(n-1)+3$) at $+y$;
  - but inside each module STRIP 1 → 32 runs along $-y$, opposite to Z and to Geant4.

  This is what the data show. It is what you get by turning each Y module by 180° about its own
  vertical axis ($z$), in its place: the strips of the module are reversed, the modules stay where
  they are, and the readout stays on top, as observed. Turning the whole Y plane instead would
  also swap the two modules, and a rotation within the plane of the modules (about $x$) would bring
  the Y readout to the bottom. How the modules were physically installed has not been checked,
  though: only the resulting numbering is known.

  Before the correction, the reconstruction put the second board in the first slot (Y plane
  assembled as [second board, first board]): this kept the plane continuous across the two
  modules, but numbered it along $-y$.

The reconstruction only compensates in software for the Y mounting: it reads the Y strips in
reverse order (`electronics.reverse_strips` in `muraves_lib/configuration/data/data_parameters.json`)
and assembles the Y plane like the Z plane. Then $k$ grows along $+y$, the data match Geant4, and
$\phi$ comes out right without the flip. In short: **the same wiring and a different mounting**,
which the reconstruction takes into account; the wiring map is not changed.

:warning: Data reconstructed before this correction (issue
[#36](https://github.com/muraves/Software/issues/36)) have the Y strip index running along $-y$:
for them use `Phi_3p_Flipped` / `Phi_4p_Flipped` instead of `Phi_3p` / `Phi_4p`. These two
branches no longer exist in data reconstructed after the correction: `Phi_3p` / `Phi_4p` are
already the right azimuth. To tell the two apart, the `METADATA` of every ROOT output made after
the correction has `strip_direction: {"z": "+z", "y": "+y"}`; older files have no
`strip_direction` (print it with `muraves/tracks_reconstruction/3_MainRecSof/print_metadata.py`).

Which boards form a view is set by `telescope{color}.cfg` (same folder as the map): row $b$ of the
file describes board $b$, and the `type` column gives its view and module (`x1`/`x2` for Z,
`y1`/`y2` for Y; the Z view is labelled `x` there). The `n_scheda` column is not used by the code.
For plane $P_n$ the two Z boards are $4(n-1)$ and $4(n-1)+1$, the two Y boards $4(n-1)+2$ and
$4(n-1)+3$, in this order in both views.

## Trigger
The trigger requires a coincidence of the three planes of a hodoscope, with a signal above
6 photoelectrons ([FAQ](#why-is-the-trigger-threshold-6-photoelectrons)):

$$ P1 \land P2 \land P3 \land signal > 6~phe$$

A plane $P1(2,3)$ is considered fired when both its views are fired, where each view is the
logical OR of its 64 scintillating bars:

$$ (P1z~ \cap ~P1y) \cap~ (P2z~ \cap ~P2y) \cap~ (P3z~ \cap ~P3y)$$

## Runs
The definition of a run depends on its type:
- **Pedestal**: $50\,000$ random trigger events.
No coincidences are required among the planes. This run gives a picture of the front-end
electronics: everything that arrives from the data acquisition system is recorded.
    - *Objective:* calibration from ADC counts to photoelectrons.
- **Cosmic**: $40\,000$ trigger events, with the trigger described above ([Trigger](#trigger)).

:warning: **The runs of each hodoscope are independent: there is no temporal relationship between
runs of different hodoscopes.**

## Data taking
During data taking the orientation of the hodoscopes changed. Their position as a function of the
run (time) was not recorded online, but communicated separately. The orientation as a function of
the run is now hardcoded in `muraves_lib/run_manager.py`.

Besides the raw data, a few more files are produced for each run:
- `SLOWCONTROL_run#.gz`
- `CONTEGGI_run#.gz`
- `LOG_run#.gz`

**SLOWCONTROL**: this file contains numbers separated by a space. They represent:\
[0] $N_{run} - 1$, [1] timestamp, [2] not important, [3] measured temperature, [4] humidity (%),
[5] set temperature (working point, WP), [6-21] (16 numbers) DAC10, [22-37] HV, [38-42] MUX,
[43] trigger rate, [44] accidental rate, [45-61] OR32.\
Some of this information is important for run monitoring and is extracted with the
`parse_slow_control` function of `muraves_lib/file_handler.py`.\
:warning: The run number inside the file is shifted by 1; this can be ignored, the reference run
number is the one in the filename.

**CONTEGGI**: Italian for "counts". The file has 16 lines (one per board). Each line has 36 values
separated by a space:

line 1: [0] $N_{board}$, [1-32] counts of each channel of the board, [33] OR32, [34] DAC10,
[35] timestamp\
line 2: ...\
line 16: ...

**LOG**: a verbose file; its information is already in the files described above.

### Timestamps
The raw data files contain timestamps at the beginning of the run, at its end, and for each event.
The start/end of run timestamps are reliable, but because of a bug the event-level timestamps
have an offset. Time differences between events are reliable, though. (Source: Gigi)

## Raw data
- **Extension:** raw data are compressed files (`*.gz`). Each `.gz` file contains a single file.
- **Format:** raw data are in hexadecimal format, and one event is spread over 16 rows (one per
  readout board). An example of raw data:
![image](raw_data.png)

- **Path**: the path contains the name of the hodoscope (NERO, BLU, ROSSO).
- **Filename**: ``<ped/slave>Data_evts#_run#_sr#``
  - ``pedData`` stands for pedestal dataset ([pedestal run](#runs)).
  - ``slaveData`` stands for cosmic dataset ([cosmic run](#runs)). The name comes from the fact
    that the SiPMs are connected to 16 slave readout boards.
  - `evts`: total number of events, either $40\,000$ (slave) or $50\,000$ (pedestal).
  - `run`: run number.
  - `sr`: subrun. Each subrun contains $10\,000$ events.

- :warning: Each run is split into several subruns, so the events of a run are divided among
  several files (4 for slave data and 5 for pedestal data).

## Parsed data
The parser converts the raw data into a human-readable format: the hexadecimal numbers are
converted to decimal, and all the information of one event is collected on a single row. After
parsing, a ``slaveData`` (``pedData``) run has $40\,000$ ($50\,000$) rows, each fully describing
one event: for each of the 16 boards, the board number, the timestamp and the ADC values of its
channels. The exact column layout is defined by `parse_board_row` in
`muraves/tracks_reconstruction/1_Parser/parserer.py`.

An example of parsed data:
![image](parsed_data.png)

## FAQ

### Why is the trigger threshold 6 photoelectrons?
Studies showed that this is a good trade-off between dark counts (noise) and signal.
:warning: *Documentation of these studies is unavailable.*
