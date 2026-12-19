"""Config overlays (#283): the collapsed directories parse exactly as the old full copies did.

The expected digests were computed on ``main`` before the seven duplicated directories were
reduced to overlays, so a drift in risk limits, costs, earnings or strategy parameters (or in any
universe other than ``forward``, which was deliberately cleaned) fails here.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from semiedge.config.loader import (
    ConfigError,
    config_fingerprint,
    load_app_config,
    load_backtest_settings,
    load_earnings_settings,
    load_risk_profile,
    resolve_config_file,
)

CONFIG = Path(__file__).resolve().parents[2] / "config"
OVERLAYS = ("forward", "h6", "u80", "x60", "xtrend", "xtrend-split", "y60")

# Shared by every directory: risk_5k, backtest and earnings parsed from the base files.
RISK_5K = "bc0bd581080a5c337d36ac4f2da557afea31cb28e7c7d4f0ebd1fc0729133a46"
BACKTEST = "1a6a4b1bfca147090acd5250c01f86463589f1d933fd8ecdf602b651658742e3"
EARNINGS = "6bd3ad8426f05b782eaec09d48e0d68834c0522fa809bffcd561f8b5cc7b8539"
# AppConfig fingerprint (universe, strategy, default risk, data, scanner) per directory.
APP = {
    ".": "73ba2f0995944a58078f6001fed884b8149c1d4acf1a203817d45661ed8703ce",
    # forward: QRVO, CFLT, EA, ROKU removed and PSTG renamed P (#283); the old value was
    # 27bb771bf63ddd0137875cf0edde6d1f0c9a99d5c1846ef3fcbc2a1240ee9a95.
    "forward": "79662aeae672c2be4f8693a670d362335dccfeb6f6a630e982127031acebf457",
    "h6": "9b5ee1e299a33820078ad1aa7e49439b45d89d0ad927a0bd812cab0a4b3ef1ca",
    "u80": "e99aeab23a590c3d2b6045f356c04b6afff9db6bc116d46af225cf17aa67ea0c",
    "x60": "f38ea6dd6604b11d2ff9495d56449bfa62746318f7e49817e9e1f61372cf6fd1",
    "xtrend": "3c40bc1a9441aa3dfadb136e49f214b721c1da0f23c52a661187223e4108ebd2",
    "xtrend-split": "292263597a68959aeb2e6e8faf00abf0c6e090cfeb4de98303bd6d8f3db878af",
    "y60": "a99759ea97209df33558a2c067651a9ab8d69bd66b2d4856a5fb639f96861e24",
}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.parametrize("name", [".", *OVERLAYS])
def test_every_directory_parses_to_the_pinned_configuration(name: str) -> None:
    directory = CONFIG / name
    assert config_fingerprint(load_app_config(directory)) == APP[name]
    assert _sha(load_risk_profile(directory, "5k").model_dump_json()) == RISK_5K
    assert _sha(load_backtest_settings(directory).model_dump_json()) == BACKTEST
    assert _sha(load_earnings_settings(directory).model_dump_json()) == EARNINGS


@pytest.mark.parametrize("name", OVERLAYS)
def test_overlays_hold_only_what_differs(name: str) -> None:
    files = {p.relative_to(CONFIG / name).as_posix() for p in (CONFIG / name).rglob("*")}
    allowed = {"overlay.yaml", "universe.yaml", "app.yaml"}
    assert files <= allowed, files - allowed
    assert {"overlay.yaml", "universe.yaml"} <= files
    assert ("app.yaml" in files) == name.startswith("xtrend")
    for risk in ("risk.yaml", "risk_5k.yaml", "backtest.yaml", "earnings.yaml"):
        assert resolve_config_file(CONFIG / name, risk) == CONFIG / risk


def test_forward_universe_drops_delisted_names_and_renames_pstg() -> None:
    forward = set(load_app_config(CONFIG / "forward").universe.tradable_symbols)
    assert not forward & {"QRVO", "CFLT", "EA", "ROKU", "PSTG"}
    assert "P" in forward
    assert len(forward) == 140 - 4  # PSTG replaced one-for-one


@pytest.mark.parametrize(
    ("directory", "removed"),
    [("u80", {"QRVO", "PSTG"}), ("y60", {"ROKU", "CFLT", "EA"})],
)
def test_frozen_universes_keep_their_recorded_symbols(directory: str, removed: set[str]) -> None:
    symbols = set(load_app_config(CONFIG / directory).universe.tradable_symbols)
    assert removed <= symbols  # recorded results are reproduced against these lists


def test_yaml_files_are_lf_only() -> None:
    offenders = [
        p.relative_to(CONFIG).as_posix() for p in CONFIG.rglob("*.yaml") if b"\r" in p.read_bytes()
    ]
    assert offenders == []


def _copy_base(tmp_path: Path) -> Path:
    base = tmp_path / "config"
    base.mkdir()
    (base / "risk.yaml").write_text("base: true\n", encoding="utf-8")
    return base


def test_directory_without_marker_never_falls_back(tmp_path: Path) -> None:
    base = _copy_base(tmp_path)
    child = base / "child"
    child.mkdir()
    assert resolve_config_file(child, "risk.yaml") == child / "risk.yaml"
    with pytest.raises(ConfigError):
        load_risk_profile(child, None)


def test_overlay_prefers_its_own_file(tmp_path: Path) -> None:
    base = _copy_base(tmp_path)
    child = base / "child"
    child.mkdir()
    (child / "overlay.yaml").write_text("base: ..\n", encoding="utf-8")
    assert resolve_config_file(child, "risk.yaml") == base / "risk.yaml"
    (child / "risk.yaml").write_text("x: 1\n", encoding="utf-8")
    assert resolve_config_file(child, "risk.yaml") == child / "risk.yaml"


@pytest.mark.parametrize(
    "marker",
    [
        "{}\n",
        "base: ..\nextra: 1\n",
        "base: 5\n",
        "base: ''\n",
        "base: .\n",
        "base: nope\n",
        "- x\n",
    ],
)
def test_malformed_overlay_marker_is_refused(tmp_path: Path, marker: str) -> None:
    base = _copy_base(tmp_path)
    child = base / "child"
    child.mkdir()
    (child / "overlay.yaml").write_text(marker, encoding="utf-8")
    with pytest.raises(ConfigError):
        resolve_config_file(child, "risk.yaml")


def test_overlay_chains_are_refused(tmp_path: Path) -> None:
    base = _copy_base(tmp_path)
    (base / "overlay.yaml").write_text("base: ..\n", encoding="utf-8")
    child = base / "child"
    child.mkdir()
    (child / "overlay.yaml").write_text("base: ..\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        resolve_config_file(child, "risk.yaml")
