"""The entry template: image headers, ``entry.json``, the text files, the profile and dataset files
(Spec 41 section 17)."""

from __future__ import annotations

import contextlib
import hashlib
import json
import struct
from typing import Any

import pytest
import yaml
from fake_vendor import FUTURES_HOST, HOST, VIETNAM_HOST, serve

from vector_trading.errors import ConfigError
from vector_trading.extensions import contracts, entry, ids, images
from vector_trading.extensions import readme as readme_module
from vector_trading.extensions.entry import check_entry, check_image, image_header
from vector_trading.services.plugin_sources import readme as catalog_readme

# ----------------------------------------------------------------------- image fixtures
# Only headers are real: nothing is decoded, so the rest of a file is padding.


def webp(width: int = 1280, height: int = 720, *, form: str = "lossless", size: int = 0) -> bytes:
    if form == "lossless":
        bits = (width - 1) | ((height - 1) << 14)
        chunk = b"VP8L" + struct.pack("<I", 5) + b"\x2f" + struct.pack("<I", bits) + b"\x00"
    elif form == "lossy":
        body = b"\x00\x00\x00\x9d\x01\x2a" + struct.pack("<HH", width, height)
        chunk = b"VP8 " + struct.pack("<I", len(body)) + body
    else:  # an extended file: VP8X first, then the form asked for
        flags = 0x02 if form == "animated" else 0x00
        canvas = (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
        chunk = b"VP8X" + struct.pack("<I", 10) + bytes([flags, 0, 0, 0]) + canvas
        if form == "animated":
            chunk += b"ANIM" + struct.pack("<I", 6) + b"\x00" * 6
            chunk += b"ANMF" + struct.pack("<I", 16) + b"\x00" * 16
    body = b"WEBP" + chunk
    data = b"RIFF" + struct.pack("<I", len(body)) + body
    return data + b"\x00" * max(0, size - len(data))


def png(width: int = 1280, height: int = 720, *, animated: bool = False, size: int = 0) -> bytes:
    def chunk(name: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + name + body + b"\x00\x00\x00\x00"

    data = b"\x89PNG\r\n\x1a\n" + chunk(
        b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    )
    if animated:
        data += chunk(b"acTL", struct.pack(">II", 2, 0))
    data += chunk(b"IDAT", b"\x00" * 8) + chunk(b"IEND", b"")
    return data + b"\x00" * max(0, size - len(data))


def jpeg(width: int = 1280, height: int = 720, *, size: int = 0) -> bytes:
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    data = b"\xff\xd8\xff\xe0" + struct.pack(">H", 4) + b"\x00\x00" + sof + b"\xff\xd9"
    return data + b"\x00" * max(0, size - len(data))


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"></svg>'


# ------------------------------------------------------------------------ image headers


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (webp(), ("webp", 1280, 720)),
        (webp(form="lossy"), ("webp", 1280, 720)),
        (webp(form="extended"), ("webp", 1280, 720)),
        (webp(640, 360), ("webp", 640, 360)),
        (png(), ("png", 1280, 720)),
        (jpeg(), ("jpg", 1280, 720)),
        (jpeg(321, 123), ("jpg", 321, 123)),
    ],
)
def test_the_header_gives_type_and_size(data: bytes, expected: tuple[str, int, int]) -> None:
    assert image_header(data) == expected


@pytest.mark.parametrize(
    ("data", "match"),
    [
        (SVG, "SVG"),
        (b"  \n" + SVG, "SVG"),
        (webp(form="animated"), "animated WebP"),
        (png(animated=True), "animated PNG"),
        (b"GIF89a" + b"\x00" * 20, "not a WebP, PNG or JPEG"),
        (b"", "not a WebP, PNG or JPEG"),
        (b"RIFF\x00\x00\x00\x00WEBP", "no readable size"),
        (webp()[:-3], "cut short"),
        (b"\xff\xd8\xff\xd9", "no readable size"),
    ],
)
def test_a_file_that_is_not_a_still_image_is_refused(data: bytes, match: str) -> None:
    with pytest.raises(ConfigError, match=match):
        image_header(data)


def test_a_truncated_header_never_raises_anything_but_a_config_error() -> None:
    for data in (webp(), png(), jpeg()):
        for cut in range(len(data)):
            with contextlib.suppress(ConfigError):
                image_header(data[:cut])


# ------------------------------------------------------------------ the checks of the card


def test_a_1280x720_webp_passes() -> None:
    data = webp(size=2000)
    image = check_image("assets/cover.webp", data, cap=contracts.COVER_MAX_BYTES)
    assert (image.path, image.bytes) == ("assets/cover.webp", 2000)
    assert image.sha256 == hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    ("name", "data"),
    [("assets/shot-1.png", png()), ("assets/shot-1.jpg", jpeg())],
)
def test_a_png_and_a_jpeg_of_the_right_size_pass_too(name: str, data: bytes) -> None:
    assert check_image(name, data, cap=contracts.SHOT_MAX_BYTES).path == name


@pytest.mark.parametrize(
    ("name", "data", "match"),
    [
        ("assets/cover.svg", SVG, "an SVG is not allowed"),
        ("assets/cover.webp", SVG, "an SVG"),
        ("assets/cover.webp", webp(form="animated"), "animated WebP"),
        ("assets/cover.png", png(animated=True), "animated PNG"),
        ("assets/cover.webp", png(), "the content is png, not webp"),
        ("assets/cover.png", webp(), "the content is webp, not png"),
        ("assets/cover.jpg", png(), "the content is png, not jpg"),
        ("assets/cover.webp", webp(1281, 720), "exactly 1280x720; found 1281x720"),
        ("assets/cover.webp", webp(1280, 719), "exactly 1280x720; found 1280x719"),
        ("assets/cover.webp", webp(size=301_000), "over the limit"),
        ("assets/cover.webp", webp(size=301 * 1024), "over the limit"),
        ("assets/cover.gif", webp(), "extension must be"),
        ("assets/cover", webp(), "extension must be"),
        ("assets/cover.WEBP", webp(), "extension must be"),
        ("assets/cover.jpeg", jpeg(), "extension must be"),
    ],
)
def test_a_bad_cover_is_refused(name: str, data: bytes, match: str) -> None:
    with pytest.raises(ConfigError, match=match):
        check_image(name, data, cap=contracts.COVER_MAX_BYTES)


def test_the_limits_are_300_kb_for_a_cover_and_400_kb_for_a_screenshot() -> None:
    assert check_image("assets/c.webp", webp(size=300_000), cap=contracts.COVER_MAX_BYTES)
    with pytest.raises(ConfigError, match="over the limit"):
        check_image("assets/c.webp", webp(size=300_001), cap=contracts.COVER_MAX_BYTES)
    assert check_image("assets/s.webp", webp(size=400_000), cap=contracts.SHOT_MAX_BYTES)
    with pytest.raises(ConfigError, match="over the limit"):
        check_image("assets/s.webp", webp(size=400_001), cap=contracts.SHOT_MAX_BYTES)


def test_no_imaging_library_is_imported() -> None:
    for module in (entry, images):
        source = module.__loader__.get_source(module.__name__)  # type: ignore[union-attr]
        assert source is not None
        for name in ("PIL", "Pillow", "imghdr", "cv2", "numpy", "pandas"):
            assert f"import {name}" not in source and f"from {name}" not in source


# ----------------------------------------------------------------------------- entry.json


def entry_doc(kind: str = "js", **change: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema": "vth.entry.v1",
        "kind": kind,
        "title": "DNSE data",
        "summary": "OHLCV explorer for DNSE datasets.",
        "tags": ["dnse", "vietnam", "ohlcv"],
        "license": "MIT",
        "support_url": "https://github.com/EquitySI/vth-community/issues",
        "cover": {"file": "assets/cover.webp", "alt": "DNSE data plugin showing candles"},
        "screenshots": [
            {"file": "assets/shot-1.webp", "alt": "Candle chart of VN30F1M with volume"},
            {"file": "assets/shot-2.webp", "alt": "Dataset list with last bar and feed"},
        ],
    }
    doc.update(change)
    return doc


def test_a_good_entry_is_read() -> None:
    parsed = entry.parse_entry(json.dumps(entry_doc()), kind="js")
    assert (parsed.kind, parsed.title, parsed.license) == ("js", "DNSE data", "MIT")
    assert parsed.cover.file == "assets/cover.webp"
    assert [s.file for s in parsed.screenshots] == ["assets/shot-1.webp", "assets/shot-2.webp"]


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"schema": "vth.entry.v2"}, "schema must be"),
        ({"kind": "profile"}, "kind must be js"),
        ({"title": ""}, "title must be plain text of 1 to 60"),
        ({"title": "x" * 61}, "title must be plain text of 1 to 60"),
        ({"title": "<b>bold</b>"}, "no HTML tag"),
        ({"summary": ""}, "summary must be plain text of 1 to 140"),
        ({"summary": "x" * 141}, "summary must be plain text of 1 to 140"),
        ({"summary": "two\nlines"}, "no control character"),
        ({"summary": "<script>alert(1)</script>"}, "no HTML tag"),
        ({"tags": []}, "tags must be 1 to 8"),
        ({"tags": ["a"]}, "tags must be 1 to 8"),
        ({"tags": ["Upper"]}, "tags must be 1 to 8"),
        ({"tags": ["dup", "dup"]}, "tags must be 1 to 8"),
        ({"tags": [f"tag-{n}" for n in range(9)]}, "tags must be 1 to 8"),
        ({"license": "WTFPL"}, "license must be one of"),
        ({"license": "mit"}, "license must be one of"),
        ({"support_url": "http://example.test/issues"}, "support_url must be an https"),
        ({"support_url": "javascript:alert(1)"}, "support_url must be an https"),
        ({"support_url": "https://x y"}, "support_url must be an https"),
        ({"cover": {"file": "assets/cover.svg", "alt": "A cover picture"}}, "an SVG"),
        (
            {"cover": {"file": "https://example.test/c.webp", "alt": "A cover picture"}},
            "never a URL",
        ),
        ({"cover": {"file": "../c.webp", "alt": "A cover picture"}}, "never a URL"),
        ({"cover": {"file": "assets/sub/c.webp", "alt": "A cover picture"}}, "never a URL"),
        ({"cover": {"file": "assets/cover.webp", "alt": "short"}}, "alt must be plain text of 10"),
        (
            {"cover": {"file": "assets/cover.webp", "alt": "x" * 141}},
            "alt must be plain text of 10",
        ),
        ({"cover": {"file": "assets/cover.webp"}}, "exactly alt, file"),
        ({"cover": {"file": "assets/cover.webp", "alt": "A cover picture", "x": 1}}, "exactly"),
        ({"screenshots": []}, "screenshots must be a list of 2 to 6"),
        ({"screenshots": [{"file": "assets/s.webp", "alt": "One screenshot only"}]}, "2 to 6"),
        (
            {
                "screenshots": [
                    {"file": f"assets/s{n}.webp", "alt": "A screenshot alt"} for n in range(7)
                ]
            },
            "2 to 6",
        ),
        (
            {"cover": {"file": "assets/shot-1.webp", "alt": "A cover picture"}},
            "repeat a file",
        ),
        ({"install": "vth plugins install x"}, "unknown key install"),
        ({"command": "rm -rf /"}, "unknown key command"),
    ],
)
def test_an_entry_that_breaks_a_rule_is_refused(change: dict[str, Any], match: str) -> None:
    with pytest.raises(ConfigError, match=f"entry: .*{match}"):
        entry.parse_entry(json.dumps(entry_doc(**change)), kind="js")


def test_an_entry_has_no_install_command_field() -> None:
    assert "install" not in entry.parse_entry.__doc__ or "no install command" in (
        entry.parse_entry.__doc__ or ""
    )
    with pytest.raises(ConfigError, match="unknown key"):
        entry.parse_entry(json.dumps(entry_doc(install_command="x")), kind="js")


@pytest.mark.parametrize("missing", sorted(entry_doc()))
def test_every_field_is_required(missing: str) -> None:
    doc = entry_doc()
    del doc[missing]
    with pytest.raises(ConfigError, match=f"missing .*{missing}"):
        entry.parse_entry(json.dumps(doc), kind="js")


@pytest.mark.parametrize("text", ["", "[]", "null", "not json", "1"])
def test_what_is_not_an_entry_is_refused(text: str) -> None:
    with pytest.raises(ConfigError, match="entry: "):
        entry.parse_entry(text, kind="js")


def test_every_license_of_the_list_is_accepted() -> None:
    for license_id in contracts.LICENSES:
        assert entry.parse_entry(json.dumps(entry_doc(license=license_id)), kind="js")


def test_the_kind_of_the_folder_must_be_a_catalog_kind() -> None:
    with pytest.raises(ConfigError, match="kind must be one of"):
        entry.parse_entry(json.dumps(entry_doc(kind="bot-template")), kind="bot-template")


def test_tier_comes_from_the_owner_alone() -> None:
    assert entry.tier_of(ids.MAINTAINER_OWNER) == "official"
    assert entry.tier_of("kimnt93") == "community"
    assert entry.tier_of("VTH") == "community"
    assert entry.tier_of("vth-fake") == "community"
    assert contracts.TIERS == ("official", "community")


# ----------------------------------------------------------------------- the files of one entry


def files_of(kind: str = "js", versions: tuple[str, ...] = ("1.0.0",)) -> dict[str, bytes]:
    return {
        "entry.json": json.dumps(entry_doc(kind)).encode(),
        "DESCRIPTION.txt": b"Explore DNSE datasets with a candle chart.\n",
        "CHANGELOG.md": "".join(f"## {v}\n\n- released\n\n" for v in versions).encode(),
        "assets/cover.webp": webp(size=1000),
        "assets/shot-1.webp": webp(size=2000),
        "assets/shot-2.webp": webp(size=3000),
    }


def broken(**change: bytes | None) -> dict[str, bytes]:
    files = files_of()
    for name, data in change.items():
        path = name.replace("__", "/").replace("_dot_", ".")
        if data is None:
            del files[path]
        else:
            files[path] = data
    return files


def test_a_complete_entry_passes_and_gives_the_catalog_fields() -> None:
    checked = check_entry("js", files_of(), ["1.0.0"], base="plugins/kimnt93/dnse-data")
    listing = checked.listing
    assert listing.summary == "OHLCV explorer for DNSE datasets."
    assert listing.cover.path == "plugins/kimnt93/dnse-data/assets/cover.webp"
    assert (listing.cover.bytes, listing.cover.alt) == (1000, None)
    assert [(s.path, s.bytes, s.alt) for s in listing.screenshots] == [
        (
            "plugins/kimnt93/dnse-data/assets/shot-1.webp",
            2000,
            "Candle chart of VN30F1M with volume",
        ),
        (
            "plugins/kimnt93/dnse-data/assets/shot-2.webp",
            3000,
            "Dataset list with last bar and feed",
        ),
    ]
    assert listing.cover.sha256 == hashlib.sha256(files_of()["assets/cover.webp"]).hexdigest()


def test_the_entry_files_are_required() -> None:
    for name in ("entry.json", "DESCRIPTION.txt", "CHANGELOG.md", "assets/cover.webp"):
        files = files_of()
        del files[name]
        with pytest.raises(ConfigError, match="missing"):
            check_entry("js", files, ["1.0.0"])


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"assets__cover.webp": webp(1281, 720)}, "found 1281x720"),
        ({"assets__cover.webp": webp(size=301_000)}, "over the limit"),
        ({"assets__cover.webp": png()}, "the content is png, not webp"),
        ({"assets__cover.webp": SVG}, "SVG"),
        ({"assets__cover.webp": webp(form="animated")}, "animated WebP"),
        ({"assets__shot-1.webp": webp(size=400_001)}, "over the limit"),
        ({"assets__shot-2.webp": webp(1280, 721)}, "found 1280x721"),
        ({"assets__extra.webp": webp()}, "not named by the listing"),
        ({"assets__notes.txt": b"hello"}, "not named by the listing"),
        ({"assets__shot-2.webp": None}, "named by the listing but is missing"),
        ({"DESCRIPTION.txt": b"x" * 8001}, "DESCRIPTION.txt must hold"),
        ({"DESCRIPTION.txt": b"   \n"}, "DESCRIPTION.txt must hold"),
        ({"DESCRIPTION.txt": b"A <b>bold</b> claim"}, "no HTML tag"),
        ({"DESCRIPTION.txt": b"bell\x07 here"}, "no control character"),
        ({"DESCRIPTION.txt": b"\xff\xfe"}, "not UTF-8"),
        ({"CHANGELOG.md": b"## 1.0.0\n" + b"x" * 20_000}, "CHANGELOG.md must hold"),
        ({"CHANGELOG.md": b"## 0.9.0\n- old\n"}, "no section '## 1.0.0'"),
        ({"CHANGELOG.md": b"### 1.0.0\n"}, "no section '## 1.0.0'"),
        ({"CHANGELOG.md": b"## 1.0.01\n"}, "no section '## 1.0.0'"),
        ({"CHANGELOG.md": b"## 1.0.0\n<script>x</script>\n"}, "no HTML tag"),
        ({"LICENSE": b"x" * 5_000_001}, "over 5000000 bytes"),
    ],
)
def test_an_entry_that_breaks_a_file_rule_is_refused(
    change: dict[str, bytes | None], match: str
) -> None:
    with pytest.raises(ConfigError, match=f"entry: .*{match}"):
        check_entry("js", broken(**change), ["1.0.0"])


def test_an_extra_file_beside_assets_is_not_an_image_and_is_left_to_the_package() -> None:
    files = files_of()
    files["LICENSE"] = b"MIT License\n"
    assert check_entry("js", files, ["1.0.0"])


def test_the_changelog_needs_a_section_for_every_released_version() -> None:
    files = files_of(versions=("1.0.0", "1.1.0"))
    assert check_entry("js", files, ["1.0.0", "1.1.0"])
    with pytest.raises(ConfigError, match=r"no section '## 1\.2\.0'"):
        check_entry("js", files, ["1.0.0", "1.1.0", "1.2.0"])
    assert check_entry(
        "js", {**files, "CHANGELOG.md": b"## 1.0.0 - 2026-12-14\n## 1.1.0\n"}, ["1.0.0", "1.1.0"]
    )


def test_six_screenshots_of_a_cover_stay_under_three_megabytes_and_the_total_is_checked() -> None:
    files = files_of()
    doc = entry_doc(
        screenshots=[
            {"file": f"assets/shot-{n}.webp", "alt": "A screenshot of the plugin"}
            for n in range(1, 7)
        ]
    )
    files["entry.json"] = json.dumps(doc).encode()
    for n in range(1, 7):
        files[f"assets/shot-{n}.webp"] = webp(size=400_000)
    files["assets/cover.webp"] = webp(size=300_000)
    assert check_entry("js", files, ["1.0.0"]).listing.screenshots[5].bytes == 400_000
    assert contracts.ENTRY_IMAGES_MAX_BYTES > 300_000 + 6 * 400_000


def test_a_file_over_five_megabytes_anywhere_is_refused() -> None:
    files = files_of()
    files["1.0.0/main.js"] = b"x" * (contracts.FILE_MAX_BYTES + 1)
    with pytest.raises(ConfigError, match="over 5000000 bytes"):
        check_entry("js", files, ["1.0.0"])


def test_no_asset_field_may_point_at_a_url() -> None:
    for target in (
        "http://example.test/c.webp",
        "https://example.test/c.webp",
        "//example.test/c.webp",
    ):
        doc = entry_doc(cover={"file": target, "alt": "A cover picture here"})
        files = files_of()
        files["entry.json"] = json.dumps(doc).encode()
        with pytest.raises(ConfigError, match="never a URL"):
            check_entry("js", files, ["1.0.0"])


# -------------------------------------------------------------------------- profile files

SPOT = "market_id: my_spot\ncurrency: USDT\ntaker_fee_bps: 5.0\n"


def test_a_built_in_profile_has_no_profile_yaml_and_a_copied_one_has() -> None:
    files = files_of("profile")
    assert check_entry("profile", files, ["1.0.0"], built_in=True)
    files["1.0.0/profile.yaml"] = SPOT.encode()
    with pytest.raises(ConfigError, match=r"a built-in profile has no profile\.yaml"):
        check_entry("profile", files, ["1.0.0"], built_in=True)
    assert check_entry("profile", files, ["1.0.0"])
    del files["1.0.0/profile.yaml"]
    with pytest.raises(ConfigError, match=r"1\.0\.0/profile\.yaml is missing"):
        check_entry("profile", files, ["1.0.0"])


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("extends: binance_spot\nmarket_id: mine\n", "extends is not allowed"),
        ("market_id: mine\nkind: stock\nsettlement_days: 2\n", "kind spot"),
        ("market_id: mine\nkind: future\n", "kind spot"),
        ("market_id: mine\nsettlement_days: 2\n", "stock or future fields: settlement_days"),
        ("market_id: mine\nat_expiry: roll\nfee_per_contract: 1\n", "at_expiry, fee_per_contract"),
        ("currency: USDT\n", "needs a market_id"),
        ("market_id: Mine-1\n", "needs a market_id"),
        ("- a\n- b\n", "must be a mapping"),
        ("market_id: [unclosed\n", "not valid YAML"),
    ],
)
def test_a_profile_that_is_not_the_simplest_spot_one_is_refused(text: str, match: str) -> None:
    with pytest.raises(ConfigError, match=match):
        entry.check_profile_text(text)


def test_a_simplest_spot_profile_gives_its_market_id() -> None:
    assert entry.check_profile_text(SPOT) == "my_spot"
    assert entry.check_profile_text(SPOT + "kind: spot\n") == "my_spot"


def test_a_copied_profile_is_checked_in_every_version() -> None:
    files = files_of("profile", ("1.0.0", "1.1.0"))
    files["1.0.0/profile.yaml"] = SPOT.encode()
    files["1.1.0/profile.yaml"] = b"extends: binance_spot\nmarket_id: mine\n"
    with pytest.raises(ConfigError, match="extends"):
        check_entry("profile", files, ["1.0.0", "1.1.0"])


# ---------------------------------------------------------------------------- dataset files


@pytest.fixture(autouse=True)
def _sources(monkeypatch: pytest.MonkeyPatch) -> None:
    """The source plugins the recipes here read are installed."""
    serve(monkeypatch, "dnse", "binance", "yahoo", "tradingview")


def recipe(**change: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema": "vth.dataset.v1",
        "requests": [
            {
                "source": "dnse",
                "market": "hose",
                "interval": "1d",
                "group": "VN30",
                "start": "2015-01-01",
            }
        ],
        "hosts": [f"https://{VIETNAM_HOST}"],
        "sends": "The symbols, the interval and the date range.",
    }
    doc.update(change)
    return doc


def test_the_four_official_recipes_of_the_plan_are_valid() -> None:
    four = [
        recipe(),
        recipe(
            requests=[
                {
                    "source": "dnse",
                    "market": "derivative",
                    "interval": "1m",
                    "start": "2024-01-01",
                    "symbols": ["VN30F1M", "VN30F2M"],
                },
                {
                    "source": "dnse",
                    "market": "index",
                    "interval": "1m",
                    "start": "2024-01-01",
                    "symbols": ["VN30"],
                },
            ]
        ),
        recipe(
            requests=[
                {
                    "source": "binance",
                    "market": "spot-usdt",
                    "interval": "1d",
                    "start": "2019-01-01",
                    "symbols": [f"COIN{n}USDT" for n in range(20)],
                }
            ],
            hosts=[f"https://{HOST}"],
        ),
        recipe(
            requests=[
                {
                    "source": "yahoo",
                    "market": "global",
                    "interval": "1d",
                    "start": "2010-01-01",
                    "symbols": ["^GSPC", "^NDX", "^VIX", "EURUSD=X"],
                }
            ],
            hosts=[f"https://{HOST}"],
        ),
    ]
    for document in four:
        assert contracts.parse_dataset(json.dumps(document))


def test_a_binance_perpetual_recipe_names_its_own_host() -> None:
    request = {
        "source": "binance",
        "market": "perp-usdt",
        "interval": "1d",
        "start": "2020-01-01",
        "symbols": ["BTCUSDT"],
    }
    with pytest.raises(ConfigError, match="hosts must be exactly"):
        contracts.parse_dataset(json.dumps(recipe(requests=[request], hosts=[f"https://{HOST}"])))
    parsed = contracts.parse_dataset(
        json.dumps(recipe(requests=[request], hosts=[f"https://{FUTURES_HOST}"]))
    )
    assert parsed.requests[0].hosts == (f"https://{FUTURES_HOST}",)


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"schema": "vth.dataset.v2"}, "schema must be"),
        ({"hosts": ["https://evil.example"]}, "hosts must be exactly"),
        ({"hosts": []}, "hosts must be exactly"),
        ({"hosts": [f"https://{VIETNAM_HOST}", "https://evil.example"]}, "hosts must be exactly"),
        ({"hosts": [f"https://{VIETNAM_HOST}"] * 2}, "hosts must be exactly"),
        ({"hosts": f"https://{VIETNAM_HOST}"}, "hosts must be exactly"),
        ({"requests": []}, "1 to 4"),
        ({"sends": ""}, "plain sentence"),
        ({"sends": "<b>x</b>"}, "plain sentence"),
        ({"extra": 1}, "must have exactly"),
    ],
)
def test_a_dataset_recipe_that_breaks_a_rule_is_refused(change: dict[str, Any], match: str) -> None:
    with pytest.raises(ConfigError, match=f"dataset.json: .*{match}"):
        contracts.parse_dataset(json.dumps(recipe(**change)))


def request_with(**change: Any) -> dict[str, Any]:
    return recipe(requests=[{**recipe()["requests"][0], **change}])


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"source": "evil"}, "source must be one of"),
        ({"source": "tradingview"}, "hosts must be exactly"),
        ({"interval": "7s"}, "not an interval"),
        ({"start": "2015-13-01"}, "start must be a date"),
        ({"start": "15-01-01"}, "start must be a date"),
        ({"group": "bad group"}, "not a group name"),
        ({"market": "x/y"}, "not a market name"),
        ({"symbols": ["A"]}, "not exactly one of symbols and group"),
        ({"url": "https://evil.example"}, "unknown keys"),
    ],
)
def test_a_dataset_request_that_breaks_a_rule_is_refused(
    change: dict[str, Any], match: str
) -> None:
    with pytest.raises(ConfigError, match=match):
        contracts.parse_dataset(json.dumps(request_with(**change)))


def test_a_recipe_has_at_most_four_requests_and_two_hundred_symbols() -> None:
    one = recipe()["requests"][0]
    with pytest.raises(ConfigError, match="1 to 4"):
        contracts.parse_dataset(json.dumps(recipe(requests=[one] * 5)))
    many = {k: v for k, v in one.items() if k != "group"}
    ok = {**many, "symbols": [f"S{n}" for n in range(200)]}
    assert contracts.parse_dataset(json.dumps(recipe(requests=[ok])))
    over = {**many, "symbols": [f"S{n}" for n in range(201)]}
    with pytest.raises(ConfigError, match="symbols must be 1 to 200"):
        contracts.parse_dataset(json.dumps(recipe(requests=[over])))
    split = [{**many, "symbols": [f"S{n}" for n in range(101)]}] * 2
    with pytest.raises(ConfigError, match="at most 200 symbols"):
        contracts.parse_dataset(json.dumps(recipe(requests=split)))


def test_a_dataset_entry_checks_dataset_json_of_each_version() -> None:
    files = files_of("dataset")
    files["1.0.0/dataset.json"] = json.dumps(recipe()).encode()
    assert check_entry("dataset", files, ["1.0.0"])
    files["1.0.0/dataset.json"] = json.dumps(recipe(hosts=["https://evil.example"])).encode()
    with pytest.raises(ConfigError, match="hosts must be exactly"):
        check_entry("dataset", files, ["1.0.0"])
    del files["1.0.0/dataset.json"]
    with pytest.raises(ConfigError, match=r"1\.0\.0/dataset\.json is missing"):
        check_entry("dataset", files, ["1.0.0"])


@pytest.mark.parametrize("text", ["", "[]", "not json", "null"])
def test_what_is_not_a_recipe_is_refused(text: str) -> None:
    with pytest.raises(ConfigError, match=r"dataset\.json: "):
        contracts.parse_dataset(text)


# ------------------------------------------------------------------- a README.md entry in src/

FRONT = """kind: page
title: DNSE data
summary: OHLCV explorer for DNSE datasets.
tags: [vth-community]
license: MIT
support_url: https://github.com/kimnt93/demo/issues
changelog:
  "1.0.0": The first version.
"""


def readme(body: str = "A chart.\n", more: str = "") -> str:
    return f"---\n{FRONT}{more}---\n\n{body}"


def readme_files(body: str = "A chart.\n", more: str = "", **files: bytes) -> dict[str, bytes]:
    return {"README.md": readme(body, more).encode(), "src/vth-plugin.json": b"{}", **files}


def pictures(count: int, data: bytes) -> dict[str, bytes]:
    return {f"assets/p{n}.webp": data for n in range(count)}


def shown(names: Any) -> str:
    return "\n".join(f"![A picture]({name})" for name in names) + "\n"


def test_a_readme_may_name_its_repository_and_its_former_names() -> None:
    more = "repository: https://github.com/KimNT93/Demo\nformer_names: [old-demo, demo2]\n"
    parsed = entry.parse_readme(readme(more=more), kind="page", identity=("kimnt93", "demo"))
    assert parsed.repository == "https://github.com/KimNT93/Demo"
    assert parsed.former_names == ("old-demo", "demo2")
    plain = entry.parse_readme(readme(), kind="page")
    assert (plain.repository, plain.former_names) == (None, ())
    assert entry.parse_readme(readme(more=more), kind="page").repository
    assert check_entry("page", readme_files(more=more), ["1.0.0"], base="page/kimnt93/demo")


@pytest.mark.parametrize(
    ("more", "match"),
    [
        ("repository: https://github.com/kimnt93/other\n", "repository must be"),
        ("repository: https://github.com/other/demo\n", "repository must be"),
        ("repository: https://gitlab.com/kimnt93/demo\n", "repository must be"),
        ("repository: http://github.com/kimnt93/demo\n", "repository must be"),
        ("repository: [a]\n", "repository must be a text"),
        ("former_names: []\n", "list of 1 to 10 names"),
        ("former_names: old\n", "former_names must be a list"),
        ("former_names: [1]\n", "former_names must be a list"),
        ("former_names: [Old_Name]\n", "found 'Old_Name'"),
        (f"former_names: [{', '.join(f'n{n}' for n in range(11))}]\n", "list of 1 to 10 names"),
        ("homepage: https://example.com\n", "unknown key homepage"),
    ],
)
def test_a_wrong_repository_or_former_name_is_refused(more: str, match: str) -> None:
    for call in (
        lambda: entry.parse_readme(readme(more=more), kind="page", identity=("kimnt93", "demo")),
        lambda: check_entry("page", readme_files(more=more), ["1.0.0"], base="page/kimnt93/demo"),
    ):
        with pytest.raises(ConfigError, match=f"entry: .*{match}"):
            call()


def test_the_former_names_of_a_package_follow_the_name_rule_of_a_package() -> None:
    more = "former_names: [1st-demo]\n"
    text = readme(more=more).replace("kind: page", "kind: execution")
    assert entry.parse_readme(text, kind="execution").former_names == ("1st-demo",)
    with pytest.raises(ConfigError, match="slug '1st-demo'"):
        entry.parse_readme(text, kind="execution", package=True)
    files = {"README.md": text.encode(), "pyproject.toml": b""}
    with pytest.raises(ConfigError, match="slug '1st-demo'"):
        check_entry("execution", files, ["1.0.0"])


@pytest.mark.parametrize(
    ("more", "match"),
    [
        ("cover: " + "[" * 20000 + "\n", "nested too deeply|not valid YAML"),
        ("cover: 2026-02-31\n", "not valid YAML"),
        ("cover: [\n", "not valid YAML"),
    ],
)
def test_a_hostile_front_matter_is_refused_and_does_not_crash(more: str, match: str) -> None:
    with pytest.raises(ConfigError, match=match):
        entry.parse_readme(readme(more=more), kind="page")


def _front(more: str = "", length: int = 0) -> str:
    """A README whose front matter has ``more``, then a comment that makes it ``length``
    characters long."""
    fill = f"# {'x' * (length - len(FRONT + more) - 2)}\n" if length else ""
    return readme(more=more + fill)


@pytest.mark.parametrize("line_end", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_a_front_matter_over_the_maximum_size_is_refused_by_its_limit(line_end: str) -> None:
    inside = _front(length=readme_module.FRONT_CHARS).replace("\n", line_end)
    assert entry.parse_readme(inside, kind="page").changelog == {"1.0.0": "The first version."}
    outside = _front(length=readme_module.FRONT_CHARS + 1).replace("\n", line_end)
    with pytest.raises(ConfigError) as refused:
        entry.parse_readme(outside, kind="page")
    assert str(refused.value) == (
        "entry: the front matter of README.md is too long: at most 32000 characters."
    )


def test_a_front_matter_over_the_maximum_nesting_is_refused_by_its_limit() -> None:
    def nested(levels: int) -> str:
        return _front(f"cover: {'[' * (levels - 1)}{']' * (levels - 1)}\n")

    # inside the limit the rule of the field answers, as before
    with pytest.raises(ConfigError, match="cover must be an object with exactly alt, file"):
        entry.parse_readme(nested(readme_module.FRONT_LEVELS), kind="page")
    for call in (
        lambda text: entry.parse_readme(text, kind="page"),
        lambda text: check_entry(
            "page", {"README.md": text.encode(), "src/vth-plugin.json": b"{}"}, ["1.0.0"]
        ),
    ):
        with pytest.raises(ConfigError) as refused:
            call(nested(readme_module.FRONT_LEVELS + 1))
        assert str(refused.value) == (
            "entry: the front matter of README.md is nested too deeply: at most 5 levels."
        )


def test_the_longest_listing_passes_and_its_whole_change_log_is_shown() -> None:
    """Every field at its longest, and 200 notes that fill the 20 000 characters of the shown
    change log, in the text that a YAML writer makes of them."""
    shots = [{"file": f"assets/{n}{'s' * 63}.webp", "alt": "p" * 140} for n in range(7)]
    notes = {f"1.{n}.0": ("Ghi chú mới. " * 6).strip() for n in range(200)}
    length = sum(len(f"## {version}\n{note}\n\n") for version, note in notes.items()) - 1
    notes["1.199.0"] += "." * (contracts.CHANGELOG_MAX - length)
    listing = {
        "kind": "page", "title": "t" * 60, "summary": "s" * 140,
        "tags": ["vth-community", *(f"{n}{'t' * 23}" for n in range(7))],
        "license": "Proprietary", "support_url": f"https://github.com/{'u' * 181}",
        "cover": shots[0], "screenshots": shots[1:],
        "repository": "https://github.com/kimnt93/demo",
        "former_names": [f"{n}{'f' * 47}" for n in range(10)], "changelog": notes,
    }  # fmt: skip
    front = yaml.safe_dump(listing, allow_unicode=True, sort_keys=False)
    text = f"---\n{front}---\n\nA chart.\n"
    files = {
        "README.md": text.encode(), "src/vth-plugin.json": b"{}",
        **{shot["file"]: webp() for shot in shots},
    }  # fmt: skip
    assert check_entry("page", files, list(notes), base="page/kimnt93/demo")
    log = catalog_readme.changelog(catalog_readme.split(text.encode()).front) or ""
    assert len(log) == contracts.CHANGELOG_MAX
    assert [part.split("\n", 1) for part in log.removesuffix("\n").split("\n\n")] == [
        [f"## {version}", note] for version, note in reversed(notes.items())
    ]


def test_twelve_pictures_of_the_largest_size_pass() -> None:
    files = pictures(12, webp(4096, 2197, size=200_000))
    assert check_entry("page", readme_files(shown(files), **files), ["1.0.0"])
    square = {"assets/A.webp": webp(3000, 3000, size=400_000)}
    assert check_entry("page", readme_files(shown(square), **square), ["1.0.0"])


@pytest.mark.parametrize(
    ("files", "match"),
    [
        (pictures(13, webp()), "shows 13 pictures; it may show at most 12"),
        ({"assets/a.webp": webp(4097, 10)}, "4097x10 is over the limit of 4096 pixels a side"),
        ({"assets/a.webp": webp(10, 4097)}, "10x4097 is over the limit"),
        ({"assets/a.webp": webp(3000, 3001)}, "3000x3001 is over the limit"),
        ({"assets/a.webp": webp(size=400_001)}, "400001 bytes is over the limit of 400000"),
        ({"assets/sub/a.webp": webp()}, "a picture is a file directly in assets/"),
        ({"assets/_a.webp": webp()}, "a picture is a file directly in assets/"),
        ({"assets/.a.webp": webp()}, "a picture is a file directly in assets/"),
        ({"assets/a.webp": webp(form="animated")}, "animated WebP"),
        ({"assets/a.jpeg": jpeg()}, "extension must be"),
        (pictures(8, webp(size=400_000)), "the images are over 3000000 bytes in total"),
    ],
)
def test_a_picture_of_the_readme_that_breaks_a_rule_is_refused(
    files: dict[str, bytes], match: str
) -> None:
    with pytest.raises(ConfigError, match=f"entry: .*{match}"):
        check_entry("page", readme_files(shown(files), **files), ["1.0.0"])


def test_the_three_megabytes_are_for_all_pictures_of_the_entry() -> None:
    more = (
        "cover: {file: assets/cover.webp, alt: The cover picture}\n"
        "screenshots: [{file: assets/s.webp, alt: The first screenshot}]\n"
    )
    listed = {"assets/cover.webp": webp(size=300_000), "assets/s.webp": webp(size=400_000)}
    body = pictures(6, webp(size=400_000))
    body["assets/p5.webp"] = webp(size=300_000)
    for names in (body, {**body, **listed}):  # a picture shown twice counts once
        files = {**listed, **body}
        assert check_entry("page", readme_files(shown(names), more, **files), ["1.0.0"])
    files["assets/p5.webp"] = webp(size=300_001)
    with pytest.raises(ConfigError, match="over 3000000 bytes in total"):
        check_entry("page", readme_files(shown(body), more, **files), ["1.0.0"])


PROFILE_V2 = "schema: vth.profile.v2\nversion: 1.0.0\nprofile: {market_id: my_spot, kind: spot}\n"


def test_a_profile_in_src_states_its_version() -> None:
    files = files_of("profile")
    files["src/profile.yaml"] = PROFILE_V2.encode()
    assert check_entry("profile", files, ["1.0.0"])
    files["CHANGELOG.md"] = b"## 1.0.1\n"
    with pytest.raises(ConfigError, match=r"src/profile\.yaml states another version than 1\.0\.1"):
        check_entry("profile", files, ["1.0.1"])
    files["CHANGELOG.md"] = b"## 1.0.0\n"
    files["src/more.yaml"] = b"a: 1\n"
    with pytest.raises(ConfigError, match="src/ of a profile holds one file only"):
        check_entry("profile", files, ["1.0.0"])
    with pytest.raises(ConfigError, match="src/ of a profile holds one file only"):
        check_entry("profile", files, ["1.0.0"], files_only=True)


def test_a_recipe_in_src_states_its_version_and_a_package_may_hold_more_files() -> None:
    files = files_of("dataset")
    document = recipe(schema="vth.dataset.v2", version="1.0.0")
    files["src/dataset.json"] = json.dumps(document).encode()
    assert check_entry("dataset", files, ["1.0.0"])
    files["src/dataset.json"] = json.dumps(recipe()).encode()
    with pytest.raises(ConfigError, match=r"must state its version: use schema vth\.dataset\.v2"):
        check_entry("dataset", files, ["1.0.0"])
    package = {**files_of("dataset"), "pyproject.toml": b"", "src/a.py": b"", "src/b.py": b""}
    assert check_entry("dataset", package, ["1.0.0"])


def test_the_readme_reader_is_the_same_name_in_both_modules() -> None:
    for name in ("Entry", "ImageRef", "Readme", "parse_readme", "BUILT_IN_ID"):
        assert getattr(entry, name) is getattr(readme_module, name)
