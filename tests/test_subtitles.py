"""Subtitles: captions cut from the voiceover text and timed from timing.json."""

import copy
import json
from pathlib import Path

import pytest

from pipeline import check, config, subtitles
from pipeline.paths import ArticlePaths

FIX = Path(__file__).resolve().parent / "fixtures"
DOC = json.loads((FIX / "verify" / "good.scenes.json").read_text(encoding="utf-8"))
TIMING = json.loads((FIX / "render" / "good.timing.json").read_text(encoding="utf-8"))


def test_short_text_is_one_caption():
    assert subtitles.split_text("Twelve shops were visited.", 84) == ["Twelve shops were visited."]


def test_long_text_is_cut_at_punctuation_when_possible():
    text = ("Northwind Cycles finished a tune-up in two days, Acme Bike Lab in three, and "
            "Blue Harbor Bikes needed five days because it was waiting for parts.")
    parts = subtitles.split_text(text, 84)
    assert len(parts) == 2 and all(len(p) <= 84 for p in parts)
    assert parts[0].endswith(",")
    assert " ".join(parts) == text


def test_no_stray_last_word():
    text = "Pew Research Center analyzed planned and operational data centers in the United States."
    parts = subtitles.split_text(text, 84)
    assert len(parts) == 2 and min(len(p) for p in parts) > 30


def test_a_word_longer_than_the_limit_stays_whole():
    assert subtitles.split_text("a " + "x" * 100 + " b", 20) == ["a", "x" * 100, "b"]


def test_cues_cover_every_line_in_order():
    items = subtitles.cues(DOC, TIMING, 84)
    words = " ".join(t for _, _, t in items).split()
    want = " ".join(v["text"] for s in DOC["scenes"] for v in s["voiceover"]).split()
    assert words == want
    for (a, b, _), (c, _, _) in zip(items, items[1:]):
        assert a < b <= c + 1e-6
    assert items[-1][1] <= TIMING["total_s"]


def test_cues_without_line_times_share_the_scene_time():
    t = copy.deepcopy(TIMING)
    for s in t["scenes"]:
        s.pop("lines", None)
    items = subtitles.cues(DOC, t, 84)
    assert items[0][0] == 0.0
    assert items[-1][1] == pytest.approx(t["scenes"][-1]["start_s"] + t["scenes"][-1]["duration_s"], abs=1e-3)


def test_srt_format():
    out = subtitles.srt([(0.0, 1.5, "One line"), (61.25, 3725.0, "x " * 30)], line_chars=42)
    blocks = out.strip().split("\n\n")
    assert blocks[0] == "1\n00:00:00,000 --> 00:00:01,500\nOne line"
    head, *lines = blocks[1].split("\n")[1:]
    assert head == "00:01:01,250 --> 01:02:05,000" and len(lines) == 2


def test_wrap_balances_two_lines():
    a, b = subtitles.wrap("one two three four five six seven eight nine ten eleven twelve", 42)
    assert abs(len(a) - len(b)) <= 6


def test_caption_frames():
    caps = subtitles.caption_props([(0.0, 1.0, "a"), (1.0, 2.5, "b"), (2.5, 2.51, "c")], fps=30, total_frames=70)
    assert caps == [{"from": 0, "durationInFrames": 30, "text": "a"},
                    {"from": 30, "durationInFrames": 40, "text": "b"}]


def test_burn_in_follows_config():
    cfg = config.load()
    assert subtitles.burn_in(cfg, "vertical") and not subtitles.burn_in(cfg, "landscape")
    assert subtitles.max_chars(cfg, "vertical") < subtitles.max_chars(cfg, "landscape")


def test_vertical_paths_and_report_key(tmp_path):
    art = tmp_path / "source" / "article-x.md"
    land = ArticlePaths.for_article(art, root=tmp_path)
    vert = ArticlePaths.for_article(art, root=tmp_path, format="vertical")
    assert land.final_mp4.name == "article-x.mp4" and vert.final_mp4.name == "article-x-vertical.mp4"
    assert vert.render_out.name == "article-x-vertical.mp4"
    assert land.subtitles == vert.subtitles == tmp_path / "output" / "article-x" / "article-x.srt"
    report = tmp_path / "r.json"
    report.write_text('{"verify": {"result": "pass"}}')
    check.write_check(report, {"result": "pass"})
    check.write_check(report, {"result": "fail"}, "vertical")
    data = json.loads(report.read_text())
    assert data["check"]["result"] == "pass" and data["check_vertical"]["result"] == "fail"
