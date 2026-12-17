__all__ = ["save_root_with_metadata", "load_root_metadata", "add_metadata_to_root"]

# ROOT is imported in the functions that use it, so that get_git_metadata and
# the configuration-file records can be used without ROOT (the simulation
# chain writes METADATA with uproot).
import hashlib
import json
import logging
import os
import subprocess
from datetime import datetime, timezone
import re


def git(cmd, cwd=None):
    return subprocess.check_output(cmd, cwd=cwd).decode().strip()


# The checkout that contains muraves_lib: both chains run git here, not in the folder the
# job runs from (#43).
REPOSITORY_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
# Workflow release tags (vX.n.k, tag/tag.notes). Other tags (e.g. muraves_lib-v0.1.0) are
# algorithm tags.
RELEASE_TAG_PATTERN = "v[0-9]*"

_log = logging.getLogger(__name__)


def _git_output(args, cwd):
    """Output of ``git <args>`` in *cwd*, or None if git fails (no checkout, no tag, ...)."""
    try:
        return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL, cwd=cwd).decode().strip()
    except (subprocess.CalledProcessError, OSError):
        return None


def get_git_metadata(repo_dir=None):
    """Version of the code that is running, for the METADATA record (#43).

    git runs in *repo_dir* if given, else in the checkout that contains muraves_lib
    (``REPOSITORY_ROOT``), whatever the current directory. Keys:

    - ``commit``: full hash of HEAD;
    - ``describe``: ``git describe --tags --dirty --always`` on the release tags, e.g.
      ``v2.2.0``, or ``v2.2.0-3-gabc1234-dirty`` three commits after v2.2.0 with modified files;
    - ``release``: the release tag of HEAD itself, None if HEAD is not a tagged release;
    - ``dirty``: tracked files differ from HEAD (untracked files are ignored, as in describe);
    - ``latest_release``: the newest release tag contained in HEAD (before #43: the newest tag
      of the repository, whatever the code that ran);
    - ``algorithms``: for each algorithm tag ``<algo>-...``, the newest one contained in HEAD;
    - ``generated_at``: UTC time, naive ISO format.

    Outside a git checkout every git key is None (``algorithms`` empty) and a warning is logged.
    """
    cwd = REPOSITORY_ROOT if repo_dir is None else repo_dir

    commit = _git_output(["rev-parse", "HEAD"], cwd)
    if commit is None:
        _log.warning("METADATA: %s is not a git checkout, the code version is not recorded", cwd)
        describe = release = dirty = latest_release = None
        merged_tags = []
    else:
        describe = _git_output(["describe", "--tags", "--dirty", "--always", "--match", RELEASE_TAG_PATTERN], cwd)
        release = _git_output(["describe", "--tags", "--exact-match", "--match", RELEASE_TAG_PATTERN, "HEAD"], cwd)
        status = _git_output(["status", "--porcelain", "--untracked-files=no"], cwd)
        dirty = None if status is None else bool(status)
        latest_release = _git_output(["describe", "--tags", "--abbrev=0", "--match", RELEASE_TAG_PATTERN, "HEAD"], cwd)
        merged = _git_output(["tag", "--list", "--merged", "HEAD", "--sort=-version:refname"], cwd)
        merged_tags = [t.strip() for t in (merged or "").splitlines() if t.strip()]
        if latest_release is None:
            _log.warning("METADATA: no release tag in the history of %s (clone without tags?)", commit)

    # Algorithm tags contain "-"; the list is sorted newest first.
    algorithms: dict = {}
    for tag in merged_tags:
        if "-" in tag:
            algorithms.setdefault(tag.split("-")[0], tag)

    return {
        "commit": commit,
        "describe": describe,
        "release": release,
        "dirty": dirty,
        "latest_release": latest_release,
        "algorithms": algorithms,
        "generated_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
    }


def _sha256sum(path, chunk_size=1024 * 1024):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _parse_cfg_table(path):
    """Parse a whitespace-separated table with a header row into a list of dicts."""
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        lines = [l.rstrip("\n") for l in handle]
    if not lines:
        return []
    headers = lines[0].split()
    rows = []
    for line in lines[1:]:
        fields = line.split()
        if not fields:
            continue
        rows.append(dict(zip(headers, fields)))
    return rows


def _build_config_file_metadata(
    config_files,
    include_contents=False,
    max_inline_bytes=100_000,
):
    config_metadata = []
    for cfg_file in config_files:
        abs_path = os.path.abspath(cfg_file)
        entry = {
            "path": abs_path,
            "exists": os.path.isfile(abs_path),
        }

        if not entry["exists"]:
            config_metadata.append(entry)
            continue

        size_bytes = os.path.getsize(abs_path)
        mtime = datetime.fromtimestamp(os.path.getmtime(abs_path), timezone.utc).replace(tzinfo=None).isoformat()
        entry.update(
            {
                "size_bytes": size_bytes,
                "modified_at": mtime,
                "sha256": _sha256sum(abs_path),
            }
        )

        ext = os.path.splitext(abs_path)[1].lower()
        if ext == ".json":
            try:
                with open(abs_path, "r", encoding="utf-8") as handle:
                    entry["parsed_content"] = json.load(handle)
            except Exception as exc:
                entry["parse_error"] = str(exc)
        elif ext == ".cfg":
            try:
                entry["parsed_content"] = _parse_cfg_table(abs_path)
            except Exception as exc:
                entry["parse_error"] = str(exc)

        config_metadata.append(entry)

    return config_metadata


def save_root_with_metadata(
    path,
    *root_objects,
    config_files=None,
    include_config_contents=False,
    max_inline_config_bytes=100_000,
):
    metadata = get_git_metadata()

    if not config_files:
        raise ValueError("config_files is required and must contain at least one file path")

    metadata["detector_config_files"] = _build_config_file_metadata(
        config_files,
        include_contents=include_config_contents,
        max_inline_bytes=max_inline_config_bytes,
    )

    import ROOT

    f = ROOT.TFile(path, "RECREATE")

    # salva gli oggetti ROOT (istogrammi, tree, ecc.)
    for obj in root_objects:
        obj.Write()

    # salva i metadati come TObjString
    meta_str = ROOT.TObjString(json.dumps(metadata))
    meta_str.Write("METADATA")

    f.Close()
    return metadata

def add_metadata_to_root(
    path,
    config_files,
    include_config_contents=False,
    max_inline_config_bytes=100_000,
    prebuilt_metadata=None,
    extra_metadata=None,
):
    """Append METADATA to an existing ROOT file without overwriting its contents.

    If *prebuilt_metadata* is provided it is written as-is (no git/config
    queries), which avoids redundant work when writing multiple ROOT files
    in the same run. *extra_metadata* (a dict) is added at the top level of
    newly built metadata, e.g. the strip direction of the data reconstruction.
    """
    if prebuilt_metadata is not None:
        metadata = prebuilt_metadata
    else:
        if not config_files:
            raise ValueError("config_files is required and must contain at least one file path")
        metadata = get_git_metadata()
        metadata["detector_config_files"] = _build_config_file_metadata(
            config_files,
            include_contents=include_config_contents,
            max_inline_bytes=max_inline_config_bytes,
        )
        if extra_metadata:
            metadata.update(extra_metadata)

    import ROOT

    f = ROOT.TFile(str(path), "UPDATE")
    meta_str = ROOT.TObjString(json.dumps(metadata))
    meta_str.Write("METADATA")
    f.Close()
    return metadata


def load_root_metadata(path):
    import ROOT

    f = ROOT.TFile(str(path))
    meta_obj = f.Get("METADATA")
    if not meta_obj:
        f.Close()
        return None
    metadata = json.loads(meta_obj.GetString().Data())
    f.Close()
    return metadata


"""
# EXAMPLE: Save ROOT with metadata
import ROOT
from root_wrapper import save_root_with_metadata

# creo un istogramma dummy
h = ROOT.TH1F("h", "Example", 100, 0, 1)
h.FillRandom("gaus", 1000)

# genero sample con metadati
meta = save_root_with_metadata("sample.root", "algoCLUSRECO", h)
print("Metadati salvati:", meta)
"""

"""
# EXEMPLE: Read ROOT metadata
f = ROOT.TFile("sample.root")
meta_obj = f.Get("METADATA")
metadata = json.loads(meta_obj.GetString().Data())
print(metadata["algorithms"])
"""