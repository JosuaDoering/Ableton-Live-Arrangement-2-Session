"""Build Session-View scenes from an arrangement's locators.

The engine works directly on the ``.als`` XML: it reads arrangement locators and
clips, replaces the Session-View scenes/clips, applies the track-name warp rules
and writes the set back atomically after making a backup.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from pathlib import Path
import xml.etree.ElementTree as ET

from .als import (
    AlsError,
    SESSION_TRACK_TAGS,
    clip_slot_list,
    freeze_slot_list,
    live_set,
    load_als,
    make_backup,
    max_any_numeric_id,
    scene_elements,
    scenes_container,
    session_tracks,
    tracks_container,
    track_name,
    validate_structure,
    write_als_atomic,
)

# Ableton Live warp-mode enum: 0 = Beats, 4 = Complex, 6 = Complex Pro.
WARP_BEATS = 0
WARP_COMPLEX = 4
WARP_COMPLEX_PRO = 6
WARP_MODES = {
    "Beats": WARP_BEATS,
    "Complex": WARP_COMPLEX,
    "Complex Pro": WARP_COMPLEX_PRO,
}

# Live 12 palette index 13 is pure white (#FFFFFF); Live 10 stores 140+13.
WHITE_COLOR_V12 = 13
WHITE_COLOR_V10 = 153
# Live 12 palette color 65; Live 10 shifts scene/track colors by +140.
BLUE_COLOR_V12 = 65
BLUE_COLOR_V10 = 205
NEXT_TRACK_NAME = "NEXT"

SOUND_TRACK_TAGS = ("AudioTrack", "MidiTrack")
DEFAULT_TIME_SIGNATURE_ID = 201  # 4/4


@dataclass(frozen=True)
class WarpRule:
    label: str
    mode: int | None  # None = LTC: leave untouched


def warp_rule_for_track(name: str) -> WarpRule:
    """Warp algorithm from the track name (case-insensitive)."""
    lower = name.lower()
    if "ltc" in lower:
        return WarpRule("LTC (not warped)", None)
    if "loop" in lower or "perc" in lower or "drums" in lower or "drum" in lower:
        return WarpRule("Beats", WARP_BEATS)
    if "vocal" in lower or "vox" in lower:
        return WarpRule("Complex Pro", WARP_COMPLEX_PRO)
    return WarpRule("Complex", WARP_COMPLEX)


def warp_rule_from_label(label: str | None) -> WarpRule | None:
    if not label:
        return None
    if label in WARP_MODES:
        return WarpRule(label, WARP_MODES[label])
    if label.strip().lower() in ("ltc", "not warped", "ltc (not warped)"):
        return WarpRule("LTC (not warped)", None)
    return None


def decode_time_signature_id(value: int) -> tuple[int, int]:
    """Decode Live 11+'s TimeSignatureId into (numerator, denominator)."""
    if value < 0:
        return 4, 4
    return value % 99 + 1, 2 ** (value // 99)


def encode_time_signature_id(numerator: int, denominator: int) -> int:
    if numerator < 1 or denominator < 1:
        return DEFAULT_TIME_SIGNATURE_ID
    power = int(round(math.log2(denominator)))
    if 2**power != denominator:
        return DEFAULT_TIME_SIGNATURE_ID
    return 99 * power + (numerator - 1)


def _number(value: str | None, default: float = 0.0) -> float:
    try:
        return float(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _child_value(parent: ET.Element, tag: str, default: str = "") -> str:
    element = parent.find(tag)
    if element is None:
        return default
    return element.get("Value", default)


def _set_value(parent: ET.Element, tag: str, value: str) -> ET.Element:
    element = parent.find(tag)
    if element is None:
        element = ET.SubElement(parent, tag)
    element.set("Value", value)
    return element


def _project_bpm(live: ET.Element) -> float | None:
    for master_path in ("MasterTrack", "MainTrack"):
        tempo = live.find(f"{master_path}/DeviceChain/Mixer/Tempo/Manual")
        if tempo is not None:
            value = _number(tempo.get("Value"), -1)
            if value > 0:
                return value
    return None


def _project_time_signature(live: ET.Element) -> tuple[int, int, int]:
    """Return (time_signature_id, numerator, denominator) of the project."""
    # Live 11+ stores the song time signature as an encoded id on the master mixer.
    for master_path in ("MasterTrack", "MainTrack"):
        for manual in live.findall(f"{master_path}/DeviceChain/Mixer/TimeSignature/Manual"):
            value = int(round(_number(manual.get("Value"), -1)))
            if value >= 0:
                num, den = decode_time_signature_id(value)
                return value, num, den

    # Fallback: explicit RemoteableTimeSignature definitions in the project.
    for container in live.findall("TimeSignature/TimeSignatures"):
        for sig in container.findall("RemoteableTimeSignature"):
            num = int(round(_number(_child_value(sig, "Numerator"), 4)))
            den = int(round(_number(_child_value(sig, "Denominator"), 4)))
            if num > 0 and den > 0:
                sig_id = sig.get("Id")
                try:
                    decoded = int(sig_id) if sig_id is not None else -1
                except ValueError:
                    decoded = -1
                if encoded_matches(decoded, num, den):
                    return decoded, num, den
                return encode_time_signature_id(num, den), num, den

    num, den = 4, 4
    return encode_time_signature_id(num, den), num, den


def encoded_matches(sig_id: int, numerator: int, denominator: int) -> bool:
    if sig_id < 0:
        return False
    return decode_time_signature_id(sig_id) == (numerator, denominator)


def _format_number(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text or "0"


def _read_locators(live: ET.Element) -> list[dict]:
    container = live.find("Locators/Locators")
    if container is None:
        container = live.find("Locators")
    if container is None:
        return []
    locators: list[dict] = []
    for index, locator in enumerate(container.findall("Locator"), start=1):
        time = _number(_child_value(locator, "Time"), 0.0)
        name = _child_value(locator, "Name", "").strip() or f"Locator {index}"
        locators.append({"name": name, "time": time})
    locators.sort(key=lambda item: item["time"])
    return locators


def _arrangement_events(track: ET.Element) -> ET.Element | None:
    main = track.find("DeviceChain/MainSequencer")
    if main is None:
        return None
    path = (
        "ClipTimeable/ArrangerAutomation/Events"
        if track.tag == "MidiTrack"
        else "Sample/ArrangerAutomation/Events"
    )
    events = main.find(path)
    if events is not None:
        return events
    for container in main.findall("ArrangerAutomation"):
        found = container.find("Events")
        if found is not None:
            return found
    arranger = main.find(".//ArrangerAutomation")
    return arranger.find("Events") if arranger is not None else None


def _arrangement_clips(track: ET.Element) -> list[dict]:
    """Arrangement clips with timeline start/end in beats."""
    events = _arrangement_events(track)
    if events is None:
        return []
    clips: list[dict] = []
    for clip in events:
        if clip.tag not in ("AudioClip", "MidiClip"):
            continue
        time_attr = _number(clip.get("Time"), 0.0)
        current_start = _number(_child_value(clip, "CurrentStart"), 0.0)
        current_end = _number(_child_value(clip, "CurrentEnd"), 0.0)
        if current_end > current_start and current_start >= time_attr - 1e-6:
            start, end = current_start, current_end
        else:
            duration = current_end - current_start
            if duration <= 0:
                duration = current_end if current_end > 0 else 4.0
            start, end = time_attr, time_attr + duration
        clips.append({"element": clip, "start": start, "end": end})
    return clips


def _clear_children(container: ET.Element) -> None:
    for child in list(container):
        container.remove(child)


def _empty_slot(template: ET.Element | None, scene_id: int) -> ET.Element:
    if template is not None:
        wrapper = copy.deepcopy(template)
    else:
        wrapper = ET.Element("ClipSlot")
        ET.SubElement(wrapper, "LomId", {"Value": "0"})
        ET.SubElement(ET.SubElement(wrapper, "ClipSlot"), "Value")
        ET.SubElement(wrapper, "HasStop", {"Value": "true"})
    wrapper.set("Id", str(scene_id))
    lom = wrapper.find("LomId")
    if lom is not None:
        lom.set("Value", "0")
    inner = wrapper.find("ClipSlot")
    if inner is None:
        inner = ET.SubElement(wrapper, "ClipSlot")
    value = inner.find("Value")
    if value is None:
        value = ET.SubElement(inner, "Value")
    for child in list(value):
        value.remove(child)
    has_stop = wrapper.find("HasStop")
    if has_stop is None:
        has_stop = ET.SubElement(wrapper, "HasStop")
    has_stop.set("Value", "true")
    for stale in wrapper.findall("NeedRefreeze"):
        wrapper.remove(stale)
    return wrapper


def _filled_slot(template: ET.Element | None, scene_id: int, clip: ET.Element) -> ET.Element:
    wrapper = _empty_slot(template, scene_id)
    value = wrapper.find("ClipSlot/Value")
    assert value is not None
    value.append(clip)
    return wrapper


def _destroy_clip_end(clip: ET.Element, start: float, end: float) -> None:
    """Turn an arrangement clip clone into a Session clip running start..end."""
    clip.set("Time", "0")
    _set_value(clip, "CurrentStart", _format_number(start))
    _set_value(clip, "CurrentEnd", _format_number(end))
    loop = clip.find("Loop")
    if loop is None:
        loop = ET.SubElement(clip, "Loop")
    _set_value(loop, "LoopStart", _format_number(start))
    _set_value(loop, "LoopEnd", _format_number(end))
    _set_value(loop, "StartRelative", "0")
    _set_value(loop, "LoopOn", "false")
    _set_value(loop, "OutMarker", _format_number(end))
    _set_value(loop, "HiddenLoopStart", _format_number(start))
    _set_value(loop, "HiddenLoopEnd", _format_number(end))


def _make_scene(template: ET.Element | None, scene_id: int, lom_id: int, name: str,
                sig_id: int, bpm: float | None,
                tempo_enabled: bool = False,
                follow_beats: float | None = None) -> ET.Element:
    if template is not None:
        scene = copy.deepcopy(template)
    else:
        scene = ET.Element("Scene")
        for tag in (
            "Name", "Annotation", "Color", "Tempo", "IsTempoEnabled",
            "TimeSignatureId", "IsTimeSignatureEnabled", "LomId",
        ):
            ET.SubElement(scene, tag, {"Value": "0"})
        ET.SubElement(scene, "ClipSlotsListWrapper", {"LomId": "0"})
    scene.set("Id", str(scene_id))
    _set_value(scene, "Name", name)
    _set_value(scene, "Annotation", "")
    color = scene.find("Color")
    if color is not None:
        color.set("Value", str(WHITE_COLOR_V12))
    color_index = scene.find("ColorIndex")
    if color_index is not None:
        color_index.set("Value", str(WHITE_COLOR_V10))
    _set_value(scene, "TimeSignatureId", str(sig_id))
    _set_value(scene, "IsTimeSignatureEnabled", "true")
    if bpm is not None:
        _set_value(scene, "Tempo", _format_number(bpm))
    _set_value(scene, "IsTempoEnabled", "true" if tempo_enabled else "false")
    follow = scene.find("FollowAction")
    if follow is None and follow_beats is not None:
        follow = ET.SubElement(scene, "FollowAction")
    if follow is not None:
        if follow_beats is not None:
            _set_value(follow, "FollowTime", _format_number(follow_beats))
            _set_value(follow, "IsLinked", "false")
            _set_value(follow, "LoopIterations", "1")
            _set_value(follow, "FollowActionA", "4")  # 4 = Next
            _set_value(follow, "FollowActionB", "0")
            _set_value(follow, "FollowChanceA", "100")
            _set_value(follow, "FollowChanceB", "0")
            _set_value(follow, "JumpIndexA", "1")
            _set_value(follow, "JumpIndexB", "1")
            _set_value(follow, "FollowActionEnabled", "true")
            _set_value(follow, "FollowActionChance", "1")
        else:
            _set_value(follow, "FollowActionEnabled", "false")
    _set_value(scene, "LomId", str(lom_id))
    wrapper = scene.find("ClipSlotsListWrapper")
    if wrapper is not None:
        wrapper.set("LomId", "0")
    return scene


def _max_lom_id(root: ET.Element) -> int:
    highest = 0
    for element in root.iter("LomId"):
        value = _number(element.get("Value"), 0)
        if value > highest:
            highest = int(value)
    return highest


def _next_pointee(root: ET.Element) -> int:
    live = live_set(root)
    element = live.find("NextPointeeId")
    if element is None:
        element = ET.SubElement(live, "NextPointeeId")
    value = max(max_any_numeric_id(root) + 1, int(_number(element.get("Value"), 0)))
    element.set("Value", str(value))
    return value


def _read_tempo_automation(live: ET.Element) -> dict | None:
    """Read the master tempo automation envelope.

    Returns ``{"events": [(time, bpm), ...], "gradual": bool, "changes": [...]}``
    or ``None`` when the set has no tempo automation.
    """
    target_id = None
    for master in ("MasterTrack", "MainTrack"):
        tempo_param = live.find(f"{master}/DeviceChain/Mixer/Tempo")
        if tempo_param is None:
            continue
        target = tempo_param.find("AutomationTarget")
        if target is not None:
            target_id = target.get("Id")
            break
    envelopes: list[ET.Element] = []
    if target_id is not None:
        for env in live.iter("AutomationEnvelope"):
            pointee = env.find("EnvelopeTarget/PointeeId")
            if pointee is not None and pointee.get("Value") == target_id:
                envelopes.append(env)
    if not envelopes:
        return None

    events: list[tuple[float, float]] = []
    initial: float | None = None
    for env in envelopes:
        for event in env.iter():
            if event.tag not in ("FloatEvent", "AutomationEvent", "EnumEvent"):
                continue
            time = _number(event.get("Time"), None)  # type: ignore[arg-type]
            value = _number(event.get("Value"), None)  # type: ignore[arg-type]
            if time is None or value is None or value <= 0:
                continue
            # Live stores the automation's base value at the negative sentinel time.
            if time < 0:
                initial = value
                continue
            events.append((time, value))
    if not events:
        return None
    events.sort(key=lambda item: item[0])

    raw_groups: list[tuple[float, list[float]]] = []
    for time, value in events:
        if raw_groups and abs(raw_groups[-1][0] - time) <= 1e-4:
            raw_groups[-1][1].append(value)
        else:
            raw_groups.append((time, [value]))

    gradual = False
    for (t1, v1s), (t2, v2s) in zip(raw_groups, raw_groups[1:]):
        if t2 - t1 > 1e-4 and abs(v2s[0] - v1s[-1]) > 1e-6:
            gradual = True
            break

    grouped = [(time, values[-1]) for time, values in raw_groups]
    changes: list[dict] = []
    previous = None
    for time, value in grouped:
        if previous is None or abs(value - previous) > 1e-6:
            changes.append({"time": time, "bpm": value})
        previous = value
    return {
        "events": grouped,
        "gradual": gradual,
        "changes": changes,
        "initial": initial,
    }


def _tempo_at(events: list[tuple[float, float]], time: float, default: float | None) -> float | None:
    value = default
    for event_time, event_bpm in events:
        if event_time <= time + 1e-4:
            value = event_bpm
        else:
            break
    return value


def _build_plan(root: ET.Element, source: Path,
                warp_overrides: dict[str, str] | None = None,
                ignore_tempo: bool = False) -> dict:
    live = live_set(root)
    locators = _read_locators(live)
    bpm = _project_bpm(live)
    tempo_automation = _read_tempo_automation(live)
    tempo_issue = None
    tempo_active = False
    if tempo_automation and not ignore_tempo:
        if tempo_automation["gradual"]:
            tempo_issue = (
                "This set has gradual tempo automation (a tempo ramp over time). "
                "It cannot be converted into Session View scene tempos."
            )
        else:
            tempo_active = True
            base_bpm = tempo_automation.get("initial") or bpm
            previous_bpm = base_bpm
            changes: list[dict] = []
            for change in tempo_automation["changes"]:
                if previous_bpm is not None and abs(change["bpm"] - previous_bpm) <= 1e-6:
                    continue
                changes.append(change)
                previous_bpm = change["bpm"]
            tempo_automation["changes"] = changes
            for change in changes:
                time = change["time"]
                if any(abs(loc["time"] - time) <= 1e-4 for loc in locators):
                    continue
                locators.append({"name": "Tempo Change", "time": time})
            locators.sort(key=lambda item: item["time"])

    if not locators:
        raise AlsError(
            f"'{source.name}' has no arrangement locators. Add locators to the Arrangement "
            "View to mark the sections first."
        )

    tracks = session_tracks(live)
    if not tracks:
        raise AlsError(f"'{source.name}' contains no audio or MIDI tracks.")

    clip_map: dict[int, list[dict]] = {}
    song_end = 0.0
    for track in tracks:
        clips = _arrangement_clips(track)
        clip_map[id(track)] = clips
        for clip in clips:
            song_end = max(song_end, clip["end"])
    if song_end <= 0:
        raise AlsError(
            f"'{source.name}' has no arrangement clips. Record or drag audio into the "
            "Arrangement View first."
        )

    sig_id, numerator, denominator = _project_time_signature(live)
    beats_per_bar = numerator * 4.0 / denominator

    scene_rows: list[dict] = []
    for index, locator in enumerate(locators):
        start = locator["time"]
        end = locators[index + 1]["time"] if index + 1 < len(locators) else song_end
        raw_bars = (end - start) / beats_per_bar if beats_per_bar > 0 else 0
        bars_value = round(raw_bars, 2)
        bars_text = _format_number(bars_value)
        name = f"{locator['name']} ({bars_text})"
        scene_tempo = tempo_automation.get("initial", bpm) if (tempo_active and tempo_automation) else bpm
        if tempo_active and tempo_automation:
            scene_tempo = _tempo_at(
                tempo_automation["events"],
                start,
                tempo_automation.get("initial") or bpm,
            )
        scene_rows.append(
            {
                "index": index,
                "locator_name": locator["name"],
                "name": name,
                "start_beat": start,
                "end_beat": end,
                "bars": bars_value,
                "beats": end - start,
                "tempo": scene_tempo,
                "tempo_enabled": bool(tempo_active),
                "clips": [],
            }
        )

    clip_plans: list[dict] = []
    ignored_tracks: list[ET.Element] = []
    for track in tracks:
        name = track_name(track) or "Unnamed"
        if name.strip().upper() == NEXT_TRACK_NAME:
            continue
        # Empty arrangement tracks are ignored for clip copying and reporting.
        # Their Session slots are still resized to the new scene count below so
        # the saved set stays structurally valid.
        if not clip_map[id(track)]:
            ignored_tracks.append(track)
            continue
        rule = warp_rule_for_track(name)
        if track.tag == "AudioTrack" and warp_overrides:
            override = warp_rule_from_label(warp_overrides.get(name))
            if override is not None:
                rule = override
        track_row = {
            "id": int(track.get("Id", "0") or 0),
            "name": name,
            "kind": track.tag,
            "warp_mode": rule.label,
            "ltc": rule.mode is None,
            "audio": track.tag == "AudioTrack",
        }
        clip_plans.append({"track": track, "row": track_row, "rule": rule})

    # Resolve the source clip that covers each locator on every track.
    for scene_row in scene_rows:
        start_beat = scene_row["start_beat"]
        for plan in clip_plans:
            track = plan["track"]
            candidates = [
                clip
                for clip in clip_map[id(track)]
                if clip["start"] - 1e-6 <= start_beat < clip["end"] - 1e-6
            ]
            chosen = max(candidates, key=lambda item: item["start"]) if candidates else None
            scene_row["clips"].append(
                {
                    "track_id": plan["row"]["id"],
                    "clip": chosen,
                    "offset": (start_beat - chosen["start"]) if chosen else 0.0,
                    "length": (chosen["end"] - chosen["start"]) if chosen else 0.0,
                }
            )

    return {
        "live": live,
        "locators": locators,
        "song_end": song_end,
        "sig_id": sig_id,
        "numerator": numerator,
        "denominator": denominator,
        "bpm": bpm,
        "scenes": scene_rows,
        "clip_plans": clip_plans,
        "ignored_tracks": ignored_tracks,
        "tempo_automation": {
            "blocked": bool(tempo_issue),
            "error": tempo_issue,
            "active": bool(tempo_active),
            "changes": tempo_automation["changes"] if (tempo_automation and tempo_active) else [],
        },
    }


def prepare_set(path: str, apply: bool = False, backup: bool = True,
                add_next: bool = True,
                warp_overrides: dict[str, str] | None = None,
                ignore_tempo: bool = False) -> dict:
    """Analyse a set and (when ``apply``) rewrite its Session View."""
    source = Path(path).expanduser()
    root, version = load_als(source)
    live = live_set(root)
    original_scene_count = len(scene_elements(live))
    plan = _build_plan(root, source, warp_overrides, ignore_tempo)
    scenes = plan["scenes"]
    clip_plans = plan["clip_plans"]

    for scene in scenes:
        scene["clip_count"] = sum(1 for item in scene["clips"] if item["clip"] is not None)
    total_copies = sum(scene["clip_count"] for scene in scenes)
    missing_tracks: dict[str, int] = {}
    for scene in scenes:
        for item, plan_row in zip(scene["clips"], clip_plans):
            if item["clip"] is None:
                continue

    per_track_copies: dict[str, int] = {row["name"]: 0 for row in (p["row"] for p in clip_plans)}
    for scene in scenes:
        for item, track_plan in zip(scene["clips"], clip_plans):
            if item["clip"] is not None:
                per_track_copies[track_plan["row"]["name"]] += 1
    for track_plan in clip_plans:
        track_plan["row"]["clips_copied"] = per_track_copies[track_plan["row"]["name"]]

    warnings: list[str] = []
    empty_tracks = [
        plan_row["row"]["name"]
        for plan_row in clip_plans
        if plan_row["row"]["clips_copied"] == 0
    ]
    if empty_tracks:
        warnings.append(
            "No arrangement clip covers any locator on: " + ", ".join(empty_tracks)
        )
    non_bar_locators = [
        scene["locator_name"]
        for scene in scenes
        if abs(scene["bars"] - round(scene["bars"])) > 0.005
    ]
    if non_bar_locators:
        warnings.append(
            "Locators not aligned to full bars: " + ", ".join(non_bar_locators)
        )

    report = {
        "name": source.name,
        "path": str(source.resolve()),
        "written": False,
        "backup_path": None,
        "project": {
            "live_version": version.creator,
            "bpm": plan["bpm"],
            "time_signature": f"{plan['numerator']}/{plan['denominator']}",
            "time_signature_id": plan["sig_id"],
            "scene_count_before": original_scene_count,
            "locator_count": len(plan["locators"]),
            "song_end_beat": plan["song_end"],
        },
        "scenes": [
            {
                "index": scene["index"],
                "name": scene["name"],
                "locator_name": scene["locator_name"],
                "start_beat": scene["start_beat"],
                "end_beat": scene["end_beat"],
                "bars": scene["bars"],
                "beats": scene["beats"],
                "clips": scene["clip_count"],
            }
            for scene in scenes
        ],
        "tracks": [track_plan["row"] for track_plan in clip_plans],
        "summary": {
            "scenes_created": len(scenes),
            "clips_copied": total_copies,
            "tracks": len(clip_plans),
            "audio_tracks": sum(1 for p in clip_plans if p["row"]["audio"]),
            "ltc_tracks": sum(1 for p in clip_plans if p["row"]["ltc"]),
            "warped_tracks": sum(
                1 for p in clip_plans if p["rule"].mode is not None
            ),
            "white_scenes": len(scenes),
            "next_track_enabled": bool(add_next),
            "next_clips": len(scenes) if add_next else 0,
        },
        "warnings": warnings,
        "tempo_automation": plan["tempo_automation"],
    }

    if not apply:
        return report

    tempo_info = plan["tempo_automation"]
    if tempo_info["blocked"]:
        raise AlsError(tempo_info["error"])

    # --- build the new Session View -------------------------------------
    allocator_next = max_any_numeric_id(root) + 1
    def allocate_id() -> int:
        nonlocal allocator_next
        value = allocator_next
        allocator_next += 1
        return value

    lom_next = _max_lom_id(root) + 1
    def allocate_lom() -> int:
        nonlocal lom_next
        value = lom_next
        lom_next += 1
        return value

    scenes_el = scenes_container(live)
    existing_scenes = scene_elements(live)
    scene_template = existing_scenes[0] if existing_scenes else None

    new_scene_ids: list[int] = []
    for scene_row in scenes:
        scene_id = allocate_id()
        lom_id = allocate_lom()
        scene_el = _make_scene(
            scene_template,
            scene_id,
            lom_id,
            scene_row["name"],
            plan["sig_id"],
            scene_row.get("tempo", plan["bpm"]),
            scene_row.get("tempo_enabled", False),
            scene_row["beats"],
        )
        scenes_el.append(scene_el)
        new_scene_ids.append(scene_id)
    # Remove old scenes after appending new ones so the template stays valid.
    for old_scene in existing_scenes:
        scenes_el.remove(old_scene)

    # Build the clip element for every scene/track slot.
    new_clips: dict[tuple[int, int], ET.Element] = {}
    for scene_index, scene_row in enumerate(scenes):
        scene_id = new_scene_ids[scene_index]
        for track_index, (item, track_plan) in enumerate(zip(scene_row["clips"], clip_plans)):
            source_clip = item["clip"]
            if source_clip is None:
                continue
            clip = copy.deepcopy(source_clip["element"])
            _destroy_clip_end(clip, item["offset"], item["length"])
            # Ensure a fresh local clip id sequence to avoid duplicate ids across scenes.
            if "Id" in clip.attrib:
                clip.set("Id", str(allocate_id()))
            new_clips[(scene_index, track_index)] = clip

    # Apply the warp rules to every audio clip of the set (arrangement + new session).
    warped_audio_clips = 0
    for track_plan in clip_plans:
        track = track_plan["track"]
        rule = track_plan["rule"]
        if track.tag != "AudioTrack" or rule.mode is None:
            continue
        for clip_el in track.iter("AudioClip"):
            _set_value(clip_el, "IsWarped", "true")
            _set_value(clip_el, "WarpMode", str(rule.mode))
            warped_audio_clips += 1
    # Newly cloned session clips are not attached to tracks yet while counting;
    # count them too (each is an AudioClip on an audio track).
    for (scene_index, track_index), clip_el in new_clips.items():
        track_plan = clip_plans[track_index]
        if track_plan["track"].tag == "AudioTrack" and track_plan["rule"].mode is not None:
            _set_value(clip_el, "IsWarped", "true")
            _set_value(clip_el, "WarpMode", str(track_plan["rule"].mode))
            warped_audio_clips += 1

    # Rebuild all Session View slot lists to match the new scenes.
    for track_index, track_plan in enumerate(clip_plans):
        track = track_plan["track"]
        if track.tag not in SESSION_TRACK_TAGS:
            continue
        container = clip_slot_list(track)
        if container is None:
            raise AlsError(f"Track '{track_plan['row']['name']}' has no ClipSlotList.")
        existing_slots = container.findall("ClipSlot")
        slot_template = existing_slots[0] if existing_slots else None
        _clear_children(container)
        for scene_index, scene_id in enumerate(new_scene_ids):
            clip = new_clips.get((scene_index, track_index))
            if clip is not None:
                container.append(_filled_slot(slot_template, scene_id, clip))
            else:
                container.append(_empty_slot(slot_template, scene_id))

    # Empty arrangement tracks keep empty Session slots matching the new scenes.
    for track in plan["ignored_tracks"]:
        if track.tag not in SESSION_TRACK_TAGS:
            continue
        container = clip_slot_list(track)
        if container is None:
            continue
        existing_slots = container.findall("ClipSlot")
        slot_template = existing_slots[0] if existing_slots else None
        _clear_children(container)
        for scene_id in new_scene_ids:
            container.append(_empty_slot(slot_template, scene_id))

    if add_next:
        next_track = _find_next_track(live)
        next_created = next_track is None
        if next_track is None:
            next_track = _create_next_track(live, allocate_id)
        _style_next_track(next_track)
        _fill_next_track(
            next_track,
            scenes,
            new_scene_ids,
            allocate_id,
            plan["numerator"],
            plan["denominator"],
            _midi_clip_template(live),
        )
        report["summary"]["next_track_added"] = next_created
        report["tracks"].append(
            {
                "id": int(next_track.get("Id", "0") or 0),
                "name": NEXT_TRACK_NAME,
                "kind": "MidiTrack",
                "warp_mode": "MIDI (empty clips)",
                "ltc": False,
                "audio": False,
                "clips_copied": len(scenes),
                "next": True,
            }
        )
    else:
        existing_next = _find_next_track(live)
        if existing_next is not None:
            _empty_next_track_slots(existing_next, new_scene_ids)

    _rebuild_aux_slots(live, new_scene_ids)
    _next_pointee(root)
    validate_structure(root, label=source.name)

    if apply:
        backup_path = make_backup(source) if backup else None
        write_als_atomic(source, root)
        report["written"] = True
        report["backup_path"] = str(backup_path) if backup_path else None
        report["summary"]["audio_clips_warped"] = warped_audio_clips
    return report



def _set_color(element: ET.Element, v12: int, v10: int) -> None:
    color = element.find("Color")
    color_index = element.find("ColorIndex")
    if color is not None or color_index is None:
        if color is None:
            color = ET.SubElement(element, "Color")
        color.set("Value", str(v12))
    if color_index is not None:
        color_index.set("Value", str(v10))


def _find_next_track(live: ET.Element) -> ET.Element | None:
    for track in tracks_container(live):
        if track.tag == "AudioTrack" and track_name(track).strip().upper() == NEXT_TRACK_NAME:
            raise AlsError(
                "A track named NEXT already exists, but it is an audio track. "
                "Please rename or remove it before adding the NEXT MIDI track."
            )
        if track.tag == "MidiTrack" and track_name(track).strip().upper() == NEXT_TRACK_NAME:
            return track
    return None


def _remap_track_ids(track: ET.Element, allocate_id) -> None:
    id_map: dict[int, int] = {}
    for element in track.iter():
        has_id = element.get("Id") is not None
        is_target = (
            element.tag == "Pointee"
            or element.tag.endswith("Target")
            or element.tag.startswith("ControllerTargets")
        )
        if has_id and is_target:
            old = element.get("Id", "")
            if old not in id_map:
                id_map[old] = allocate_id()
            element.set("Id", str(id_map[old]))
    for element in track.iter("PointeeId"):
        value = element.get("Value", "")
        if value in id_map:
            element.set("Value", str(id_map[value]))


def _create_next_track(live: ET.Element, allocate_id) -> ET.Element:
    tracks = tracks_container(live)
    template = None
    for track in tracks:
        if track.tag == "MidiTrack":
            template = track
            break
    if template is None:
        for track in tracks:
            if track.tag == "AudioTrack":
                template = track
                break
    if template is None:
        raise AlsError(
            "The set has no audio or MIDI track that can be used to create the NEXT track."
        )

    track = copy.deepcopy(template)
    track.tag = "MidiTrack"
    track.set("Id", str(allocate_id()))
    _remap_track_ids(track, allocate_id)

    if template.tag == "AudioTrack":
        main = track.find("DeviceChain/MainSequencer")
        if main is not None:
            sample = main.find("Sample")
            timeable = main.find("ClipTimeable")
            if timeable is None:
                timeable = ET.Element("ClipTimeable")
                ET.SubElement(ET.SubElement(timeable, "ArrangerAutomation"), "Events")
                if sample is not None:
                    index = list(main).index(sample)
                    main.remove(sample)
                    main.insert(index, timeable)
                else:
                    main.append(timeable)

    # Make it a clean, empty MIDI track.
    name = track.find("Name")
    if name is None:
        name = ET.SubElement(track, "Name")
    _set_value(name, "EffectiveName", NEXT_TRACK_NAME)
    _set_value(name, "UserName", NEXT_TRACK_NAME)
    _set_value(name, "Annotation", "")
    _set_value(track, "TrackGroupId", "-1")
    _set_value(track, "LinkedTrackGroupId", "-1")
    for devices in track.iter("Devices"):
        _clear_children(devices)
    envelopes = track.find("AutomationEnvelopes/Envelopes")
    if envelopes is not None:
        _clear_children(envelopes)
    for events in track.iter("Events"):
        if events.tag == "Events":
            _clear_children(events)
    lanes = track.find("TakeLanes/TakeLanes")
    if lanes is not None:
        _clear_children(lanes)
    for freeze_tag in ("Freeze", "NeedArrangerRefreeze"):
        el = track.find(freeze_tag)
        if el is not None and freeze_tag == "Freeze":
            el.set("Value", "false")

    # Insert before the return tracks, like any regular track.
    insert_at = len(tracks)
    for index, item in enumerate(tracks):
        if item.tag == "ReturnTrack":
            insert_at = index
            break
    tracks.insert(insert_at, track)
    return track


def _style_next_track(track: ET.Element) -> None:
    _set_color(track, BLUE_COLOR_V12, BLUE_COLOR_V10)
    name = track.find("Name")
    if name is None:
        name = ET.SubElement(track, "Name")
    _set_value(name, "EffectiveName", NEXT_TRACK_NAME)
    _set_value(name, "UserName", NEXT_TRACK_NAME)
    _set_color_values = track.find("Color")
    if _set_color_values is not None:
        _set_color_values.set("Value", str(BLUE_COLOR_V12))
    color_index = track.find("ColorIndex")
    if color_index is not None:
        color_index.set("Value", str(BLUE_COLOR_V10))


def _midi_clip_template(live: ET.Element) -> ET.Element | None:
    for track in session_tracks(live):
        if track_name(track).strip().upper() == NEXT_TRACK_NAME:
            continue
        for clip in track.iter("MidiClip"):
            return copy.deepcopy(clip)
    return None


def _make_next_midi_clip(
    template: ET.Element | None,
    clip_id: int,
    name: str,
    beats: float,
    numerator: int,
    denominator: int,
) -> ET.Element:
    if template is not None:
        clip = copy.deepcopy(template)
        clip.set("Id", str(clip_id))
        clip.set("Time", "0")
    else:
        clip = ET.Element("MidiClip", {"Id": str(clip_id), "Time": "0"})
        _set_value(clip, "LomId", "0")
        _set_value(clip, "LomIdView", "0")
        _set_value(clip, "Name", name)
        _set_value(clip, "Annotation", "")
        _set_value(clip, "Color", str(BLUE_COLOR_V12))
        _set_value(clip, "LaunchMode", "0")
        _set_value(clip, "LaunchQuantisation", "0")
        for tag, value in (
            ("Legato", "false"), ("Ram", "false"), ("Disabled", "false"),
            ("VelocityAmount", "0"), ("FollowTime", "4"),
            ("FollowActionA", "0"), ("FollowActionB", "0"),
            ("FollowChanceA", "1"), ("FollowChanceB", "0"),
            ("FreezeStart", "0"), ("FreezeEnd", "0"), ("IsWarped", "false"),
            ("BankSelectCoarse", "-1"), ("BankSelectFine", "-1"),
            ("ProgramChange", "-1"),
        ):
            _set_value(clip, tag, value)
        groove = ET.SubElement(clip, "GrooveSettings")
        _set_value(groove, "GrooveId", "-1")
        envelopes = ET.SubElement(clip, "Envelopes")
        ET.SubElement(envelopes, "Envelopes")
        scroller = ET.SubElement(clip, "ScrollerTimePreserver")
        _set_value(scroller, "LeftTime", "0")
        _set_value(scroller, "RightTime", "0")
        selection = ET.SubElement(clip, "TimeSelection")
        _set_value(selection, "AnchorTime", "0")
        _set_value(selection, "OtherTime", "0")
        grid = ET.SubElement(clip, "Grid")
        _set_value(grid, "FixedNumerator", "1")
        _set_value(grid, "FixedDenominator", "16")
        _set_value(grid, "GridIntervalPixel", "20")
        _set_value(grid, "Ntoles", "2")
        _set_value(grid, "SnapToGrid", "true")
        _set_value(grid, "Fixed", "false")

    _set_value(clip, "Name", name)
    _set_value(clip, "CurrentStart", "0")
    _set_value(clip, "CurrentEnd", _format_number(beats))
    loop = clip.find("Loop")
    if loop is None:
        loop = ET.SubElement(clip, "Loop")
    _set_value(loop, "LoopStart", "0")
    _set_value(loop, "LoopEnd", _format_number(beats))
    _set_value(loop, "StartRelative", "0")
    _set_value(loop, "LoopOn", "false")
    _set_value(loop, "OutMarker", _format_number(beats))
    _set_value(loop, "HiddenLoopStart", "0")
    _set_value(loop, "HiddenLoopEnd", _format_number(beats))
    _set_color(clip, BLUE_COLOR_V12, BLUE_COLOR_V10)

    # Project time signature on the clip.
    time_signature = clip.find("TimeSignature")
    if time_signature is None:
        time_signature = ET.SubElement(clip, "TimeSignature")
    signatures = time_signature.find("TimeSignatures")
    if signatures is None:
        signatures = ET.SubElement(time_signature, "TimeSignatures")
    _clear_children(signatures)
    remote = ET.SubElement(signatures, "RemoteableTimeSignature", {"Id": "0"})
    _set_value(remote, "Numerator", str(numerator))
    _set_value(remote, "Denominator", str(denominator))
    _set_value(remote, "Time", "0")

    # Remove every MIDI note: the clip is intentionally empty.
    notes = clip.find("Notes")
    if notes is None:
        notes = ET.SubElement(clip, "Notes")
    key_tracks = notes.find("KeyTracks")
    if key_tracks is None:
        key_tracks = ET.SubElement(notes, "KeyTracks")
    _clear_children(key_tracks)
    per_note = notes.find("PerNoteEventStore")
    if per_note is None:
        per_note = ET.SubElement(notes, "PerNoteEventStore")
    event_lists = per_note.find("EventLists")
    if event_lists is None:
        event_lists = ET.SubElement(per_note, "EventLists")
    _clear_children(event_lists)
    generator = notes.find("NoteIdGenerator")
    if generator is None:
        generator = ET.SubElement(notes, "NoteIdGenerator")
    _set_value(generator, "NextId", "1")
    return clip



def _empty_next_track_slots(track: ET.Element, scene_ids: list[int]) -> None:
    container = clip_slot_list(track)
    if container is None:
        return
    existing = container.findall("ClipSlot")
    template = existing[0] if existing else None
    _clear_children(container)
    for scene_id in scene_ids:
        container.append(_empty_slot(template, scene_id))


def _fill_next_track(track: ET.Element, scenes: list[dict], scene_ids: list[int],
                     allocate_id, numerator: int, denominator: int,
                     template: ET.Element | None) -> None:
    container = clip_slot_list(track)
    if container is None:
        raise AlsError("The NEXT track has no ClipSlotList.")
    existing_slots = container.findall("ClipSlot")
    slot_template = existing_slots[0] if existing_slots else None
    _clear_children(container)
    for scene, scene_id in zip(scenes, scene_ids):
        clip = _make_next_midi_clip(
            template,
            allocate_id(),
            _format_number(scene["bars"]),
            scene["beats"],
            numerator,
            denominator,
        )
        container.append(_filled_slot(slot_template, scene_id, clip))


def _rebuild_group_slots(track: ET.Element, scene_ids: list[int]) -> None:
    container = track.find("Slots")
    if container is None:
        container = ET.SubElement(track, "Slots")
    existing = container.findall("GroupTrackSlot")
    template = existing[0] if existing else None
    _clear_children(container)
    for scene_id in scene_ids:
        if template is not None:
            slot = copy.deepcopy(template)
        else:
            slot = ET.Element("GroupTrackSlot")
            ET.SubElement(slot, "LomId", {"Value": "0"})
        slot.set("Id", str(scene_id))
        lom = slot.find("LomId")
        if lom is not None:
            lom.set("Value", "0")
        container.append(slot)


def _rebuild_freeze_slots(track: ET.Element, scene_ids: list[int]) -> None:
    container = freeze_slot_list(track)
    if container is None:
        return
    existing = container.findall("ClipSlot")
    if not existing:
        return
    template = existing[0]
    _clear_children(container)
    for scene_id in scene_ids:
        container.append(_empty_slot(template, scene_id))


def _rebuild_aux_slots(live: ET.Element, scene_ids: list[int]) -> None:
    # Group tracks keep their own parallel group-slot list.
    for track in tracks_container(live):
        if track.tag == "GroupTrack":
            _rebuild_group_slots(track, scene_ids)
            _rebuild_freeze_slots(track, scene_ids)
        elif track.tag in SESSION_TRACK_TAGS:
            _rebuild_freeze_slots(track, scene_ids)
    for aux_tag in ("MainTrack", "PreHearTrack", "MasterTrack"):
        aux = live.find(aux_tag)
        if aux is None:
            continue
        for container in aux.iter("ClipSlotList"):
            existing = container.findall("ClipSlot")
            if not existing:
                continue
            template = existing[0]
            _clear_children(container)
            for scene_id in scene_ids:
                container.append(_empty_slot(template, scene_id))
