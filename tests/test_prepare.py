from __future__ import annotations

import copy
import gzip
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from ableton_live_arrangement_2_session.als import AlsError, load_als
from ableton_live_arrangement_2_session.prepare import (
    prepare_set,
    warp_rule_for_track,
)
from tests.builders import GigSetBuilder, _sub


def _add_locator(root: ET.Element, name: str, time: float) -> None:
    live = root.find("LiveSet")
    container = live.find("Locators/Locators")
    if container is None:
        locators = live.find("Locators")
        if locators is None:
            locators = _sub(live, "Locators")
        container = _sub(locators, "Locators")
    locator = _sub(container, "Locator", Id="1")
    _sub(locator, "Time", Value=str(time))
    _sub(locator, "Name", Value=name)


def _add_arrangement_clip(root: ET.Element, track_index: int, kind: str, start: float,
                          end: float, name: str = "Clip") -> None:
    live = root.find("LiveSet")
    tracks = live.findall("Tracks/*")
    track = tracks[track_index]
    main = track.find("DeviceChain/MainSequencer")
    if kind == "audio":
        events = main.find("Sample/ArrangerAutomation/Events")
        clip = _sub(events, "AudioClip", Id="0", Time=str(start))
    else:
        events = main.find("ClipTimeable/ArrangerAutomation/Events")
        clip = _sub(events, "MidiClip", Id="0", Time=str(start))
    _sub(clip, "CurrentStart", Value=str(start))
    _sub(clip, "CurrentEnd", Value=str(end))
    _sub(clip, "Name", Value=name)
    loop = _sub(clip, "Loop")
    _sub(loop, "LoopStart", Value="0")
    _sub(loop, "LoopEnd", Value=str(end - start))
    _sub(loop, "LoopOn", Value="true")
    if kind == "audio":
        _sub(clip, "IsWarped", Value="false")
        _sub(clip, "WarpMode", Value="1")


def _write(root: ET.Element, path: Path) -> Path:
    xml = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")
    path.write_bytes(gzip.compress(xml))
    return path


def make_set(path: Path) -> Path:
    builder = GigSetBuilder()
    builder.add_scene("Old Scene")
    audio = builder.add_audio_track("Backing Stereo")
    ltc = builder.add_audio_track("LTC Timecode")
    drums = builder.add_audio_track("Drums Loop")
    vox = builder.add_audio_track("Lead Vox")
    root = builder.build()
    _add_locator(root, "Intro", 0)
    _add_locator(root, "Verse 1", 16)
    _add_locator(root, "Chorus", 32)
    _add_arrangement_clip(root, 0, "audio", 0, 48, "Backing")
    _add_arrangement_clip(root, 1, "audio", 0, 48, "LTC")
    _add_arrangement_clip(root, 2, "audio", 0, 48, "Drums")
    _add_arrangement_clip(root, 3, "audio", 0, 48, "Vox")
    return _write(root, path)


def test_warp_rules():
    assert warp_rule_for_track("Drums Loop").mode == 0
    assert warp_rule_for_track("Perc Main").mode == 0
    assert warp_rule_for_track("Lead Vocal").mode == 6
    assert warp_rule_for_track("Backing Vox").mode == 6
    assert warp_rule_for_track("Keys").mode == 4
    assert warp_rule_for_track("LTC").mode is None


def test_prepare_builds_scenes_clips_and_warp(tmp_path):
    path = make_set(tmp_path / "song.als")
    report = prepare_set(str(path), apply=True)
    assert report["written"] is True
    assert [s["name"] for s in report["scenes"]] == [
        "Intro (4)", "Verse 1 (4)", "Chorus (4)"
    ]
    assert report["summary"]["scenes_created"] == 3
    assert report["summary"]["clips_copied"] == 12
    assert report["summary"]["ltc_tracks"] == 1
    assert Path(report["backup_path"]).exists()

    root, _ = load_als(path)
    live = root.find("LiveSet")
    # unique scene ids
    scene_ids = [int(s.get("Id")) for s in live.findall("Scenes/Scene")]
    assert len(scene_ids) == 3 and len(set(scene_ids)) == 3
    for scene in live.findall("Scenes/Scene"):
        assert scene.find("Color").get("Value") == "13"
        assert scene.find("TimeSignatureId").get("Value") == "201"
        assert scene.find("IsTimeSignatureEnabled").get("Value") == "true"

    # Audio track slots: each scene has a clip with Loop off, starting at locator.
    tracks = live.findall("Tracks/*")
    backing_slots = tracks[0].findall("DeviceChain/MainSequencer/ClipSlotList/ClipSlot")
    assert len(backing_slots) == 3
    for index, expected_start in enumerate((0, 16, 32)):
        clip = backing_slots[index].find("ClipSlot/Value/AudioClip")
        assert clip is not None
        assert clip.find("CurrentStart").get("Value") == str(expected_start)
        assert clip.find("CurrentEnd").get("Value") == "48"
        assert clip.find("Loop/LoopOn").get("Value") == "false"
        assert clip.find("IsWarped").get("Value") == "true"
        assert clip.find("WarpMode").get("Value") == "4"

    ltc_slots = tracks[1].findall("DeviceChain/MainSequencer/ClipSlotList/ClipSlot")
    ltc_clip = ltc_slots[0].find("ClipSlot/Value/AudioClip")
    assert ltc_clip.find("IsWarped").get("Value") == "false"
    assert ltc_clip.find("WarpMode").get("Value") == "1"

    drums_clip = tracks[2].find("DeviceChain/MainSequencer/ClipSlotList/ClipSlot/ClipSlot/Value/AudioClip")
    assert drums_clip.find("WarpMode").get("Value") == "0"
    vox_clip = tracks[3].find("DeviceChain/MainSequencer/ClipSlotList/ClipSlot/ClipSlot/Value/AudioClip")
    assert vox_clip.find("WarpMode").get("Value") == "6"


def test_no_locators_is_an_error(tmp_path):
    builder = GigSetBuilder()
    builder.add_scene("Old")
    root = builder.build()
    path = _write(root, tmp_path / "empty.als")
    with pytest.raises(AlsError):
        prepare_set(str(path), apply=False)


def test_preview_does_not_write(tmp_path):
    path = make_set(tmp_path / "song.als")
    before = path.read_bytes()
    report = prepare_set(str(path), apply=False)
    assert report["written"] is False
    assert path.read_bytes() == before


def test_group_tracks_and_no_backup(tmp_path):
    builder = GigSetBuilder(returns=["Reverb"])
    builder.add_scene("Old")
    group = builder.add_group("Backing")
    builder.add_audio_track("Keys", parent=group)
    builder.add_audio_track("Perc 1", parent=group)
    root = builder.build()
    _add_locator(root, "A", 0)
    _add_locator(root, "B", 8)
    _add_arrangement_clip(root, 1, "audio", 0, 16)
    _add_arrangement_clip(root, 2, "audio", 0, 16)
    path = _write(root, tmp_path / "group.als")
    report = prepare_set(str(path), apply=True, backup=False)
    assert report["backup_path"] is None
    assert report["summary"]["scenes_created"] == 2
    root2, _ = load_als(path)
    group_el = root2.find("LiveSet/Tracks/GroupTrack")
    assert len(group_el.findall("Slots/GroupTrackSlot")) == 2


def _find_track(root: ET.Element, name: str):
    for track in root.findall("LiveSet/Tracks/*"):
        el = track.find("Name/EffectiveName")
        if el is not None and el.get("Value") == name:
            return track
    return None


def test_next_track_is_created_with_empty_blue_midi_clips(tmp_path):
    path = make_set(tmp_path / "song.als")
    report = prepare_set(str(path), apply=True)
    assert report["summary"]["next_track_added"] is True
    assert report["summary"]["next_clips"] == 3

    root, _ = load_als(path)
    next_track = _find_track(root, "NEXT")
    assert next_track is not None
    assert next_track.tag == "MidiTrack"
    assert next_track.find("Color").get("Value") == "65"
    slots = next_track.findall("DeviceChain/MainSequencer/ClipSlotList/ClipSlot")
    assert len(slots) == 3
    for slot in slots:
        clip = slot.find("ClipSlot/Value/MidiClip")
        assert clip is not None
        assert clip.find("CurrentStart").get("Value") == "0"
        assert clip.find("CurrentEnd").get("Value") == "16"
        assert clip.find("Loop/LoopOn").get("Value") == "false"
        assert clip.find("Color").get("Value") == "65"
        assert not clip.findall("Notes/KeyTracks/KeyTrack")
        sig = clip.find("TimeSignature/TimeSignatures/RemoteableTimeSignature")
        assert sig.find("Numerator").get("Value") == "4"
        assert sig.find("Denominator").get("Value") == "4"

    # Second run must reuse the existing NEXT track.
    report2 = prepare_set(str(path), apply=True)
    assert report2["summary"]["next_track_added"] is False
    root2, _ = load_als(path)
    next_tracks = [
        t for t in root2.findall("LiveSet/Tracks/*")
        if t.find("Name/EffectiveName") is not None
        and t.find("Name/EffectiveName").get("Value") == "NEXT"
    ]
    assert len(next_tracks) == 1


def test_next_track_can_be_disabled(tmp_path):
    path = make_set(tmp_path / "song.als")
    report = prepare_set(str(path), apply=True, add_next=False)
    assert report["summary"]["next_clips"] == 0
    root, _ = load_als(path)
    assert _find_track(root, "NEXT") is None


def test_disabling_next_after_creation_keeps_the_set_valid(tmp_path):
    path = make_set(tmp_path / "song.als")
    prepare_set(str(path), apply=True)
    report = prepare_set(str(path), apply=True, add_next=False)
    assert report["summary"]["next_clips"] == 0
    root, _ = load_als(path)
    next_track = _find_track(root, "NEXT")
    assert next_track is not None
    slots = next_track.findall("DeviceChain/MainSequencer/ClipSlotList/ClipSlot")
    assert len(slots) == 3
    for slot in slots:
        assert slot.find("ClipSlot/Value/MidiClip") is None


def test_empty_tracks_are_ignored_but_session_stays_valid(tmp_path):
    builder = GigSetBuilder()
    builder.add_scene("Old")
    builder.add_audio_track("Empty Audio")
    builder.add_midi_track("Empty MIDI")
    builder.add_audio_track("Backing")
    root = builder.build()
    _add_locator(root, "Intro", 0)
    _add_locator(root, "Verse", 16)
    _add_arrangement_clip(root, 2, "audio", 0, 32, "Backing")
    path = _write(root, tmp_path / "empty-tracks.als")

    report = prepare_set(str(path), apply=True, add_next=False)
    assert [s["name"] for s in report["scenes"]] == ["Intro (4)", "Verse (4)"]
    assert report["summary"]["clips_copied"] == 2
    assert [t["name"] for t in report["tracks"]] == ["Backing"]
    assert not any("Empty" in w for w in report["warnings"])

    root2, _ = load_als(path)
    for name in ("Empty Audio", "Empty MIDI"):
        track = _find_track(root2, name)
        assert track is not None
        slots = track.findall("DeviceChain/MainSequencer/ClipSlotList/ClipSlot")
        assert len(slots) == 2
        for slot in slots:
            assert slot.find("ClipSlot/Value/AudioClip") is None
            assert slot.find("ClipSlot/Value/MidiClip") is None
