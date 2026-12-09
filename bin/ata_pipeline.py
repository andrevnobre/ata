"""From a recording to a note: recording, local transcription (Whisper), telling voices apart
and naming them, the LLM summary, and filing the result in the second brain.
"""

import datetime as dt
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import ata_llm as llm
from ata_i18n import tr
from ata_core import (  # noqa: F401
    AUDIO, COMMITMENTS, DIARIZE, DIARIZE_PYTHON, DIARIZE_SCRIPT, HALLUCINATIONS,
    LANG, ME, NO_SPEECH, OTHERS, OWNER, RECORDER,
    RECORDINGS, REPO, SPEAKER, SPEAKERS, SPEAKER_LABEL, TRANSCRIPT,
    VAD_MODEL, VOICES, WHISPER_MODEL, frontmatter, load_json, log,
    norm, run, save_json, slugify,
)
from ata_brain import (  # noqa: F401
    commitment_blocks, file_note, meta_guests, note_guests, people,
)


# ---------------------------------------------------------------- recording


def record():
    if not RECORDER.exists():
        sys.exit(f"recorder not built: cd {REPO}/macos && swift build -c release")
    folder = RECORDINGS / dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen([str(RECORDER), str(folder)])
    try:
        proc.wait()
    except KeyboardInterrupt:
        # Ctrl+C also reaches the recorder (same process group); wait for it to close the WAVs.
        proc.wait()
    if proc.returncode != 0:
        sys.exit(f"recorder exited with an error ({proc.returncode})")
    return folder


# ---------------------------------------------------------------- transcription


def duration_seconds(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return 0.0


def to_16k(wav, tmp, limit=None):
    """16 kHz mono 16-bit copy for Whisper and diarization, or None if the track is empty.
    limit: keep only the first `limit` seconds."""
    if not wav.exists() or wav.stat().st_size < 10_000:
        return None
    mono = tmp / (wav.stem + "16k.wav")
    run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(wav)] + (["-t", f"{limit:.1f}"] if limit else [])
        + ["-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(mono)])
    return mono


def transcribe(mono):
    """Return word-level [(start_ms, end_ms, word)] for one track.

    Whisper's VAD skips silence, which avoids hallucinations, but it maps times back to
    the real timeline per *segment*: a sentence spanning a pause gets one wrong start
    time, so lines land out of order and on the wrong speaker. With one word per
    segment (-ml 1, split on word) every word is mapped on its own. The only word that
    still absorbs the pause is the first one after it, whose *end* is right."""
    if mono is None:
        return []
    out_base = mono.with_suffix("")
    run(["whisper-cli", "-m", str(WHISPER_MODEL), "-l", LANG,
         "--vad", "-vm", str(VAD_MODEL), "-sns", "-ml", "1", "-sow",
         "-t", str(max(4, (os.cpu_count() or 8) - 2)),
         "-np", "-oj", "-of", str(out_base), "-f", str(mono)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    data = json.loads((out_base.with_suffix(".json")).read_text(errors="replace"))
    words = []
    for seg in data.get("transcription", []):
        text = seg["text"].strip()
        if not text:
            continue
        start, end = seg["offsets"]["from"], seg["offsets"]["to"]
        if end - start > 1500:
            start = end - 600
        words.append((start, end, text))
    return words


def utterances(words, gap_ms=1000):
    """Group words into utterances: [(start_ms, end_ms, text, who)], splitting on pauses
    and on speaker changes. Drops utterances that are known Whisper hallucinations."""
    groups = []
    for start, end, text, who in words:
        last = groups[-1] if groups else None
        if last and last[3] == who and start - last[1] <= gap_ms:
            last[1] = end
            last[2].append(text)
        else:
            groups.append([start, end, [text], who])
    result = []
    for start, end, texts, who in groups:
        text = " ".join(texts)
        if not HALLUCINATIONS.search(text):
            result.append((start, end, text, who))
    return result


def drop_echo(mine, others):
    """Without headphones the mic also picks up the other side through the speakers.
    Drop my utterances that repeat, at the same moment, what came through system audio."""
    kept = []
    for start, end, text, who in mine:
        echo = any(
            s < end + 2000 and e > start - 2000
            and difflib.SequenceMatcher(None, norm(text), norm(t)).ratio() > 0.6
            for s, e, t, _ in others)
        if not echo:
            kept.append((start, end, text, who))
    return kept


def start_diarization(mono):
    """Start telling apart the voices in the other participants' track, in the
    background (it runs on the Neural Engine/CPU while Whisper uses the GPU)."""
    if not (DIARIZE and mono and DIARIZE_PYTHON.exists() and DIARIZE_SCRIPT.exists()):
        return None
    return subprocess.Popen([str(DIARIZE_PYTHON), str(DIARIZE_SCRIPT), str(mono)],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)


def finish_diarization(proc):
    """([(start_ms, end_ms, speaker_id)], {speaker_id: voice embedding}) or (None, {})."""
    if proc is None:
        return None, {}
    out, _ = proc.communicate()
    if proc.returncode != 0:
        log(tr("voice separation failed; using \"{others}\"", others=OTHERS))
        return None, {}
    try:
        data = json.loads(out)
        if isinstance(data, list):  # older ata-diarize: turns only
            data = {"turns": data}
        turns = [(int(t["start"] * 1000), int(t["end"] * 1000), t["speaker"]) for t in data["turns"]]
        voices = {int(k): v for k, v in (data.get("voices") or {}).items()}
        return turns, voices
    except (ValueError, KeyError, TypeError):
        return None, {}


# ---------------------------------------------------------------- voices
#
# Each diarized speaker comes with a voice embedding. Once you tell ata who a voice
# is (`ata name`, or the app), the embedding goes into a small library, and in later
# meetings that voice is labeled with the person's name instead of "Speaker N".
# Embeddings stay on this Mac, in <brain>/.ata/ (not in git).


VOICE_THRESHOLD = float(os.environ.get("ATA_VOICE_THRESHOLD", 0.6))


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def match_voices(voices):
    """{speaker_id: name} for the voices that clearly match someone in the library:
    similarity above the threshold and well ahead of the second-best person."""
    library = load_json(VOICES, {})
    candidates = []
    for spk, vector in voices.items():
        scores = sorted(((cosine(vector, v["vector"]), name) for name, v in library.items()), reverse=True)
        if scores and scores[0][0] >= VOICE_THRESHOLD and (len(scores) < 2 or scores[0][0] - scores[1][0] >= 0.1):
            candidates.append((scores[0][0], spk, scores[0][1]))
    matched, used = {}, set()
    for score, spk, name in sorted(candidates, reverse=True):  # each person at most once
        if spk not in matched and name not in used:
            matched[spk] = name
            used.add(name)
    return matched


def enroll_voice(name, vector):
    """Add one meeting's embedding of `name` to the library (running average)."""
    library = load_json(VOICES, {})
    entry = library.get(name)
    if entry:
        n = entry.get("samples", 1)
        mean = [(a * n + b) / (n + 1) for a, b in zip(entry["vector"], vector)]
        norm_ = sum(x * x for x in mean) ** 0.5 or 1
        library[name] = {"vector": [round(x / norm_, 5) for x in mean], "samples": n + 1}
    else:
        library[name] = {"vector": vector, "samples": 1}
    save_json(VOICES, library)


def label_speakers(words, turns, known=None):
    """Attach a speaker label to each of the others' words, picking the voice that
    overlaps the word the most. Voices in `known` ({speaker_id: name}) get that name;
    the rest are "Speaker N" by order of first appearance.
    Returns (labeled words, {speaker_id: label})."""
    if not turns:
        return [(s, e, t, OTHERS) for s, e, t in words], {}
    speakers = []
    for start, end, _ in words:
        # A word's start time is the unreliable part (it can absorb a preceding pause),
        # so attribute it by its last 300 ms.
        tail = max(start, end - 300)
        overlap = {}
        for ts, te, spk in turns:
            o = min(end, te) - max(tail, ts)
            if o > 0:
                overlap[spk] = overlap.get(spk, 0) + o
        if overlap:
            speakers.append(max(overlap, key=overlap.get))
        else:  # VAD/diarization boundaries differ slightly: take the nearest turn within 1.5s
            dist, spk = min((min(abs(start - te), abs(ts - end)), spk) for ts, te, spk in turns)
            speakers.append(spk if dist <= 1500 else None)

    # After a short pause, Whisper's VAD mapping leaves the first word of the next turn
    # glued to the end of the previous one ("…segunda-feira. No | engine area…").
    # If the previous word ends a sentence and the next word is someone else's, this
    # word starts that new turn.
    for i in range(1, len(words) - 1):
        if (speakers[i] == speakers[i - 1] != speakers[i + 1]
                and words[i - 1][2].endswith((".", "?", "!"))
                and words[i + 1][0] - words[i][1] < 2000):
            speakers[i] = speakers[i + 1]

    # Short interjections ("ainda", "até") can fall between diarization turns: give
    # them to the closest labeled word nearby rather than leaving them as "Others".
    for i in range(len(words)):
        if speakers[i] is not None:
            continue
        best = None
        for j in (i - 1, i + 1):
            while 0 <= j < len(words) and speakers[j] is None:
                j += -1 if j < i else 1
            if 0 <= j < len(words):
                gap = words[i][0] - words[j][1] if j < i else words[j][0] - words[i][1]
                if gap <= 5000 and (best is None or gap < best[0]):
                    best = (gap, speakers[j])
        if best:
            speakers[i] = best[1]

    names = dict(known or {})
    unknown = 0
    labeled = []
    for (start, end, text), spk in zip(words, speakers):
        if spk is None:
            labeled.append((start, end, text, OTHERS))
            continue
        if spk not in names:
            unknown += 1
            names[spk] = f"{SPEAKER} {unknown}"
        labeled.append((start, end, text, names[spk]))
    return labeled, names


def merge(mine, others):
    """Interleave both tracks' utterances by time and group consecutive ones from the
    same speaker into paragraphs."""
    events = sorted([(s, who, t) for s, _, t, who in mine + others])
    blocks = []
    for start, who, text in events:
        if blocks and blocks[-1][1] == who:
            blocks[-1][2].append(text)
        else:
            blocks.append((start, who, [text]))
    lines = []
    for start, who, texts in blocks:
        secs = start // 1000
        stamp = f"{secs // 3600:02d}:{secs % 3600 // 60:02d}:{secs % 60:02d}"
        lines.append(f"**[{stamp}] {who}:** {' '.join(texts)}")
    return "\n\n".join(lines)


# ---------------------------------------------------------------- summary


# The prompt and the JSON keys are in English; the values come back in the language the
# meeting was held in, so a meeting in English gets an English summary, one in
# Portuguese a Portuguese one, with the same structure in the files.
SUMMARY_PROMPT = """Below is the automatic transcript of a meeting on {date} (it may contain speech
recognition errors). "{me}" is {owner}; "{others}" are the other participants.
{hint}
Reply ONLY with a valid JSON object, no text around it, with these keys, in this order:
- "language": the language most of the conversation is held in, as a lowercase ISO 639-1 code
  ("en", "pt", "es"…). Decide it from the transcript alone: not from these instructions, the
  names, or anything else you know about the user.
- "title": short, specific title (8 words at most)
- "type": one of "1:1", "team", "client", "interview", "other"
- "summary": 3 to 6 sentences with what matters
- "decisions": list of strings, the decisions made (empty if none)
- "actions": list of objects {{"who": "...", "what": "...", "due": "YYYY-MM-DD or null"}}
  with what someone committed to do. For what "{me}" took on, "who" is "{owner}".
  Turn relative deadlines ("Wednesday", "tomorrow") into dates counting from {date}.
- "topics": list of topics discussed (short phrases)
- "participants": names of who was present (only those you can infer; leave out people who
  were only mentioned)
- "people": list of objects {{"name": "...", "notes": ["..."]}}, one per person identified by
  name, present or only mentioned in a relevant way (except {owner}), with what a manager would
  want to remember about that person: concerns, blockers, feedback given or received, career,
  mood, personal context they shared. Short, factual notes; empty list if nothing relevant.
- "tags": 2 to 5 lowercase tags without spaces or accents (e.g. "client", "product", "hiring")
Write every other value (title, summary, decisions, actions, topics, notes, tags) in that
"language": a meeting held in English gets an English summary, one in Portuguese a Portuguese one.{known}

TRANSCRIPT:
"""


KNOWN_PEOPLE_PROMPT = """
People already known: {names}. If a participant is one of them, use exactly that name
(the name before the parentheses; in parentheses are other names they go by).
If only a first name is heard and it belongs to exactly one known person who is among the
calendar invitees, use their full name."""


SPEAKERS_PROMPT = """
"{speaker} 1", "{speaker} 2"… are different voices told apart automatically (there may be mistakes).
Add the key "speakers": an object mapping each "{speaker} N" to that person's real name
ONLY if the conversation makes it clear (e.g. someone answers "Pedro, can you…?"); otherwise null.
"""


DONE_PROMPT = """
Commitments still open, from earlier meetings:
{items}
Add the key "done": list of objects {{"n": number, "evidence": "what was said, in one sentence"}}
ONLY for the commitments above that the conversation clearly shows are already done; [] if none.
"""


def open_commitment_lines(before_stem=None, limit=60):
    """The open commitments made before meeting `before_stem` (all, for a new one), newest last."""
    if not COMMITMENTS.exists():
        return []
    def earlier(line):
        m = re.search(r"\[\[meetings/([^|\]]+)\|", line)
        return not before_stem or (m.group(1) < before_stem if m else True)
    lines = [b[0] for b in commitment_blocks(COMMITMENTS.read_text().splitlines())
             if b[0].startswith("- [ ] **") and earlier(b[0])]
    return lines[-limit:]


def summarize(transcript, title_hint, when, speakers=(), attendees=(), before_stem=None):
    if not llm.available():
        log(tr("no summary: {why}", why=llm.problem()))
        return None
    pending = open_commitment_lines(before_stem)
    items = "\n".join(f"{i}. " + re.sub(r" · \[\[meetings/[^\]]*\]\]", "", l[6:]) for i, l in enumerate(pending, 1))
    known = [p["nome"] + (f" ({', '.join(p['aliases'])})" if p["aliases"] else "") for p in people()]
    prompt = SUMMARY_PROMPT.format(
        date=f"{when:%Y-%m-%d} ({when:%A})", me=ME, others=OTHERS,
        owner=OWNER or ME,
        known=KNOWN_PEOPLE_PROMPT.format(names=", ".join(known)) if known else "",
        hint=(f'The user gave the topic: "{title_hint}".\n' if title_hint else "")
        + (f"Calendar invitees: {', '.join(attendees)}.\n" if attendees else "")
        + (SPEAKERS_PROMPT.format(speaker=SPEAKER) if speakers else "")
        + (DONE_PROMPT.format(items=items) if pending else ""))
    try:
        out = llm.complete(prompt + transcript, json_mode=True, timeout=900)
        summary = json.loads(out[out.index("{"): out.rindex("}") + 1])
        done = []
        for d in summary.get("done") or []:  # numbers back to the lines they stand for
            n = d.get("n") if isinstance(d, dict) else None
            if isinstance(n, int) and 1 <= n <= len(pending):
                done.append({"line": pending[n - 1], "evidence": str(d.get("evidence") or "").strip()})
        summary["done"] = done
        return summary
    except Exception as exc:  # the summary is optional: never lose a transcript over it
        log(tr("summary failed ({exc}); keeping the transcript only", exc=exc))
        return None


# ---------------------------------------------------------------- note


def apply_speaker_names(transcript, names):
    """Replace "Speaker N" labels with the names Claude could infer from the conversation."""
    if not isinstance(names, dict):
        return transcript
    for label, name in names.items():
        if name and isinstance(name, str) and SPEAKER_LABEL.fullmatch(label):
            transcript = transcript.replace(f"] {label}:**", f"] {name.strip()}:**")
    return transcript


def rename_voices(speaker_voices, names):
    """Follow Claude's "Speaker N" -> name guesses in the per-meeting voice file."""
    if not isinstance(names, dict):
        return speaker_voices
    out = {}
    for label, v in speaker_voices.items():
        name = names.get(label)
        if isinstance(name, str) and name.strip() and v["source"] == "unknown":
            out[name.strip()] = dict(v, source="guessed")
        else:
            out[label] = v
    return out


def rename_speaker(note_path, label, name, resummarize=True):
    """Name (or confirm) a voice in one meeting: relabel the transcript, teach the
    voice library, and update the meeting's people/commitments/decisions."""
    note_path = Path(note_path).resolve()
    name = name.strip()
    text = note_path.read_text()
    if f"] {label}:**" not in text:
        sys.exit(tr('"{label}" isn\'t in the transcript', label=label))
    if label != name:
        text = text.replace(f"] {label}:**", f"] {name}:**")
        note_path.write_text(text)
        # what "Speaker 2" committed to in this meeting is now that person's
        link = f"[[meetings/{note_path.stem}|"
        if COMMITMENTS.exists() and link in COMMITMENTS.read_text():
            lines = COMMITMENTS.read_text().splitlines()
            COMMITMENTS.write_text("\n".join(
                l.replace(f"**{label}**:", f"**{name}**:", 1) if link in l else l for l in lines) + "\n")
    voices_file = SPEAKERS / f"{note_path.stem}.json"
    voices = load_json(voices_file, {})
    entry = voices.pop(label, None)
    if entry:
        enroll_voice(name, entry["vector"])
        voices[name] = dict(entry, source="confirmed")
        save_json(voices_file, voices)
    if resummarize and label != name:
        refresh(note_path)
    return bool(entry)


# ---------------------------------------------------------------- pipeline


def process(folder, title_hint=None, with_summary=True):
    folder = Path(folder)
    mic, system = folder / "mic.wav", folder / "system.wav"
    when = dt.datetime.strptime(folder.name[:17], "%Y-%m-%d-%H%M%S") if re.match(
        r"\d{4}-\d{2}-\d{2}-\d{6}", folder.name) else dt.datetime.now()
    meta = load_json(folder / "meta.json", {})  # written by the app: calendar event, if any
    seconds = max(duration_seconds(mic), duration_seconds(system))
    # The app stopped a recording left running after the call (end_seconds: where the
    # call ended): what came after is the room, not the meeting. ("fim_segundos" before.)
    limit = meta.get("end_seconds", meta.get("fim_segundos"))
    limit = limit if isinstance(limit, (int, float)) else None
    if limit and limit < seconds:
        log(tr("using only the first {min} min: the call ended there", min=round(limit / 60)))
        seconds = limit
    else:
        limit = None
    minutes = round(seconds / 60)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mic16, system16 = to_16k(mic, tmp, limit), to_16k(system, tmp, limit)
        diarization = start_diarization(system16)
        log(tr("transcribing your microphone…"))
        mine = transcribe(mic16)
        log(tr("transcribing the other participants…"))
        others = transcribe(system16)
        if diarization:
            log(tr("telling the other participants' voices apart…"))
        turns, voices = finish_diarization(diarization)
    recognized = match_voices(voices)
    if recognized:
        log(tr("voices recognized: {names}", names=", ".join(sorted(recognized.values()))))
    mine = utterances([(s, e, t, ME) for s, e, t in mine])
    others, labels = label_speakers(others, turns, recognized)
    others = utterances(others)
    speakers = sorted({who for *_, who in others if SPEAKER_LABEL.fullmatch(who)})
    transcript = merge(drop_echo(mine, others), others)
    present = {who for *_, who in others}
    # label -> voice, kept per meeting so a "Speaker N" can be named (and learned) later
    speaker_voices = {label: {"vector": voices[spk], "source": "voice" if spk in recognized else "unknown"}
                      for spk, label in labels.items() if spk in voices and label in present}

    title_hint = title_hint or meta.get("title")
    guests = meta_guests(meta)
    attendees = [g["nome"] for g in guests]
    # A 1:1: one invitee, one voice nobody knows yet. That voice is the invitee
    # (shown as "calendário" until confirmed, so a wrong guess is one click away).
    unknown = [l for l, v in speaker_voices.items() if v["source"] == "unknown"]
    if len(guests) == 1 and len(unknown) == 1 and len(present - {OTHERS}) == 1:
        name = guests[0]["nome"]
        others = [(s, e, t, name if who == unknown[0] else who) for s, e, t, who in others]
        transcript = merge(drop_echo(mine, others), others)
        speaker_voices = {name: dict(speaker_voices[unknown[0]], source="calendar")}
        speakers = []
        log(tr("1:1 with {name}: the other voice should be {name}'s (to confirm)", name=name))

    if not transcript and seconds < 60:  # started by mistake: nothing worth keeping
        shutil.rmtree(folder)
        print("\n✓ " + tr("Empty recording discarded"))
        return

    summary = None
    if with_summary and transcript:
        log(tr("summarizing with {llm}…", llm=llm.label()))
        summary = summarize(transcript, title_hint, when, speakers, attendees)
        inferred = (summary or {}).get("speakers")
        transcript = apply_speaker_names(transcript, inferred)
        speaker_voices = rename_voices(speaker_voices, inferred)

    stem = f"{when:%Y-%m-%d-%H%M}-" + slugify((summary or {}).get("title") or title_hint or "meeting")
    AUDIO.mkdir(parents=True, exist_ok=True)
    audio_path = AUDIO / f"{stem}.m4a"
    log(tr("compressing the audio…"))
    inputs = [p for p in (mic, system) if p.exists() and p.stat().st_size > 10_000]
    cmd = ["ffmpeg", "-loglevel", "error", "-y"]
    for p in inputs:
        cmd += ["-i", str(p)]
    if len(inputs) == 2:
        cmd += ["-filter_complex", "amix=inputs=2:normalize=0", "-ac", "1"]
    run(cmd + (["-t", f"{limit:.1f}"] if limit else []) + ["-c:a", "aac", "-b:a", "64k", str(audio_path)])

    title, note_path = file_note(when, minutes, summary, transcript, title_hint, stem, f"audio/{stem}.m4a", guests)
    if speaker_voices:
        save_json(SPEAKERS / f"{stem}.json", speaker_voices)
    shutil.rmtree(folder)  # raw WAVs are big; the m4a and the note stay
    # The menu bar app parses these lines.
    print(f"\n✓ {title}\n  {note_path}")
    pending = review_total()
    if pending:
        print("  " + tr("to review: {what}", what=pending))


def review_total():
    """How many questions wait in "Para rever" (the window's page), 0 if it can't tell."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import ata_server
        ata_server.ata = sys.modules.get("ata") or sys.modules["__main__"]  # bin/ata, with every name
        return ata_server.review()["total"]
    except Exception as exc:  # a count for a notification: never fail a meeting over it
        log(tr("couldn't count what there is to review ({exc})", exc=exc))
        return 0


def refresh(note_path):
    """Summarize an existing note again from its transcript and update the second
    brain: for notes made before the people/commitments files existed, or after
    fixing names in the transcript by hand."""
    note_path = Path(note_path).resolve()
    text = note_path.read_text()
    fm = frontmatter(text)
    when = dt.datetime.strptime(fm["date"], "%Y-%m-%d %H:%M")
    transcript = text.partition(TRANSCRIPT + "\n\n")[2].strip()
    if not transcript or transcript == NO_SPEECH:
        sys.exit(tr("this note has no transcript"))
    speakers = sorted(set(re.findall(rf"\] ({SPEAKER} \d+):\*\*", transcript)))
    log(tr("summarizing with {llm}…", llm=llm.label()))
    summary = summarize(transcript, None, when, speakers, [g["nome"] for g in note_guests(fm)], note_path.stem)
    if not summary:
        sys.exit(tr("the summary failed; the note was left as it was"))
    transcript = apply_speaker_names(transcript, summary.get("speakers"))
    voices_file = SPEAKERS / f"{note_path.stem}.json"
    if voices_file.exists():
        save_json(voices_file, rename_voices(load_json(voices_file, {}), summary.get("speakers")))
    title, _ = file_note(when, int(fm.get("duration_min") or 0), summary, transcript, fm.get("title"),
                         note_path.stem, fm.get("audio", ""))
    print(f"\n✓ {title}\n  {note_path}")
