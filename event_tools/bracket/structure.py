"""The bracket structure on the Python side: the text form, the running order, the code.

Python cannot run the engine (`static/engine.js`), so `bracket.json` stores the structure
as the engine's text form (`RRCore.toText`). This module reads that text exactly as
`RRCore.parseText` does, checks it as `RRCore.validate` does, and works out the running
order as `RRCore.defaultOrder` and `RRCore.validOrder` do. It never resolves results:
who is in a race once results are in is the engine's job.

The structure code a results sheet carries is defined once, here and in engine.js:

    code = FNV-1a 32-bit over the UTF-8 bytes of
           canonical_text(structure) + "\\n\\n" + "\\n".join(seed ids)
    written as 8 lowercase hex digits; the sheet's header holds "bracket:<code>".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SIDE_NAMES = {"W": "Winners", "L": "Losers", "LF": "Losers final", "GF": "Grand final"}

# One ASCII grammar, the same as engine.js: re.ASCII keeps case folding to A-Z (otherwise
# "ſ" and "ı" would match [A-Za-z] with re.I), and the classes are spelled out.
_LINE_RE = re.compile(r"^([A-Za-z]+)[ \t]+(LF|GF|W|L)([0-9]{1,4})?(?:[ \t]+x[ \t]*([0-9]{1,4}))?"
                      r"[ \t]*:[ \t]*(.+)$", re.I | re.A)
_SEED_RE = re.compile(r"^#([0-9]{1,4})$", re.A)
_FROM_RE = re.compile(r"^([A-Za-z]+)([0-9]{1,4})$", re.A)


@dataclass
class Slot:
    seed: int | None = None
    source: str | None = None   # race id ("from" in the engine)
    place: int | None = None

    def text(self) -> str:
        return f"#{self.seed}" if self.seed is not None else f"{self.source}{self.place}"


@dataclass
class Race:
    id: str
    side: str                   # W, L, LF or GF
    round: int                  # winners round, 0 elsewhere
    heats: int
    slots: list[Slot] = field(default_factory=list)

    @property
    def cars(self) -> int:
        return len(self.slots)


class StructureError(ValueError):
    """The structure text cannot be read, or does not make a bracket for these teams."""

    def __init__(self, errors: list[str]):
        self.errors = list(errors)
        first = self.errors[0] if self.errors else "invalid structure"
        more = f" (and {len(self.errors) - 1} more)" if len(self.errors) > 1 else ""
        super().__init__(f"bracket structure: {first}{more}")


# ---------------------------------------------------------------------------
# Text form
# ---------------------------------------------------------------------------

def norm_text(text) -> str:
    """The text with a leading byte-order mark dropped and every line ending turned into \\n."""
    s = "" if text is None else str(text)
    if s.startswith("﻿"):
        s = s[1:]
    return re.sub(r"\r\n?", "\n", s)


def _bad_char(line: str) -> str | None:
    """"U+XXXX" of the first character outside tab and printable ASCII, or None."""
    for ch in line:
        if ch == "\t" or " " <= ch <= "~":
            continue
        return f"U+{ord(ch):04X}"
    return None


def parse_text(text) -> tuple[list[Race], list[str]]:
    """(races, errors) from the text form, as RRCore.parseText reads it."""
    races: list[Race] = []
    errors: list[str] = []
    for ln, raw in enumerate(norm_text(text).split("\n")):
        line = re.sub(r"//[^\n]*$", "", raw).strip(" \t")
        if not line:
            continue
        bad = _bad_char(line)
        if bad:
            errors.append(f"Line {ln + 1}: unexpected character {bad}. Use plain letters, digits, "
                          f"spaces, # and commas.")
            continue
        m = _LINE_RE.match(line)
        if not m:
            errors.append(f'Line {ln + 1}: expected "ID SIDE: slots", for example "C W2: A2 A3 B2 B3".')
            continue
        slots: list[Slot] = []
        for tok in re.split(r"[ \t,]+", m.group(5)):
            a, b = _SEED_RE.match(tok), _FROM_RE.match(tok)
            if a:
                slots.append(Slot(seed=int(a.group(1))))
            elif b:
                slots.append(Slot(source=b.group(1).upper(), place=int(b.group(2))))
            else:
                errors.append(f'Line {ln + 1}: cannot read slot "{tok}". Use #3 for seed 3 or A2 '
                              f"for 2nd place of race A.")
        side = m.group(2).upper()
        races.append(Race(
            id=m.group(1).upper(),
            side=side,
            round=int(m.group(3)) if side == "W" and m.group(3) else 0,
            heats=max(1, int(m.group(4))) if m.group(4) else 1,
            slots=slots,
        ))
    return races, errors


def to_text(races: list[Race]) -> str:
    """The text form, as RRCore.toText writes it."""
    lines = []
    for r in races:
        head = r.id + " " + r.side + (str(r.round) if r.round else "") + (f" x{r.heats}" if r.heats > 1 else "")
        lines.append(head + ": " + " ".join(s.text() for s in r.slots))
    return "\n".join(lines)


def canonical_text(structure) -> str:
    """The structure in the one spelling to_text writes; takes text or a list of races."""
    races = parse_text(structure)[0] if isinstance(structure, str) else structure
    return to_text(races)


# ---------------------------------------------------------------------------
# Checks and order
# ---------------------------------------------------------------------------

def _ready(race: Race, done) -> bool:
    return all(s.seed is not None or s.source in done for s in race.slots)


def topo(races: list[Race]) -> list[Race] | None:
    """Stable topological order; None for a loop or a dangling source (RRCore.topo)."""
    done: set[str] = set()
    out: list[Race] = []
    left = list(races)
    while left:
        nxt, progressed = [], False
        for r in left:
            if _ready(r, done):
                out.append(r)
                done.add(r.id)
                progressed = True
            else:
                nxt.append(r)
        if not progressed:
            return None
        left = nxt
    return out


def validate(races: list[Race], n: int | None) -> list[str]:
    """Problems with the structure for n teams, worded as RRCore.validate words them."""
    errors: list[str] = []
    by_id: dict[str, Race] = {}
    seeds: dict[int, str] = {}
    used: dict[str, str] = {}
    if not races:
        errors.append("The bracket has no races.")
    for r in races:
        if r.id in by_id:
            errors.append(f"Race {r.id} is defined twice.")
        by_id[r.id] = r
        if len(r.slots) < 2:
            errors.append(f"Race {r.id} needs at least two cars.")
    for r in races:
        for s in r.slots:
            if s.seed is not None:
                if s.seed < 1 or (n is not None and s.seed > n):
                    errors.append(f"Race {r.id} uses seed {s.seed}, but there are {n} teams.")
                if s.seed in seeds:
                    errors.append(f"Seed {s.seed} enters twice ({seeds[s.seed]} and {r.id}).")
                seeds[s.seed] = r.id
            else:
                src = by_id.get(s.source)
                if src is None:
                    errors.append(f"Race {r.id} takes a car from race {s.source}, which does not exist.")
                    continue
                if s.source == r.id:
                    errors.append(f"Race {r.id} takes a car from itself.")
                if s.place < 1 or s.place > len(src.slots):
                    errors.append(f"Race {r.id} takes place {s.place} of race {s.source}, which has "
                                  f"{len(src.slots)} cars.")
                key = f"{s.source}:{s.place}"
                if key in used:
                    errors.append(f"Place {s.place} of race {s.source} feeds two races ({used[key]} and {r.id}).")
                used[key] = r.id
    if n is not None:
        for i in range(1, n + 1):
            if i not in seeds:
                errors.append(f"Seed {i} never enters the bracket.")
    gf = [r for r in races if r.side == "GF"]
    if len(gf) != 1:
        errors.append(f"The bracket needs exactly one GF race. Found {len(gf)}.")
    if not errors and topo(races) is None:
        errors.append("The races depend on each other in a loop.")
    return errors


def default_order(races: list[Race]) -> list[str]:
    """Running order (RRCore.defaultOrder): winners heats in bracket order, each losers heat
    as soon as its cars are known, then the losers final and the grand final."""
    W = [r for r in races if r.side == "W"]
    L = [r for r in races if r.side == "L"]
    tail = [r for r in races if r.side not in ("W", "L")]
    done: set[str] = set()
    order: list[str] = []
    li = 0

    def push(r: Race) -> None:
        order.append(r.id)
        done.add(r.id)

    for w in W:
        if not _ready(w, done):
            continue
        push(w)
        while li < len(L) and _ready(L[li], done):
            push(L[li])
            li += 1
    while li < len(L) and _ready(L[li], done):
        push(L[li])
        li += 1
    for r in tail:
        if _ready(r, done):
            push(r)
    if len(order) != len(races):
        t = topo(races)
        return [r.id for r in t] if t else [r.id for r in races]
    return order


def valid_order(order, races: list[Race]) -> bool:
    """RRCore.validOrder: every race once, each after the races that feed it."""
    if not isinstance(order, list) or len(order) != len(races):
        return False
    by_id = {r.id: r for r in races}
    seen: set[str] = set()
    for rid in order:
        r = by_id.get(rid)
        if r is None or r.id in seen or not _ready(r, seen):
            return False
        seen.add(r.id)
    return True


def running_order(races: list[Race], order=None) -> list[str]:
    """The stored order when it is valid, otherwise the default one."""
    return list(order) if order and valid_order(list(order), races) else default_order(races)


def race_numbers(races: list[Race], order: list[str]) -> dict[str, int]:
    """Race id -> running number of its first heat ("Race 1", ...), as the viewer counts."""
    by_id = {r.id: r for r in races}
    out, n = {}, 0
    for rid in order:
        r = by_id.get(rid)
        if r is None:
            continue
        out[rid] = n + 1
        n += r.heats
    return out


def stage(race: Race) -> str:
    """Stage name for people: "Winners round 2", "Losers", "Losers final", "Grand final"."""
    if race.side == "W":
        return "Winners round " + str(race.round) if race.round else "Winners"
    return SIDE_NAMES.get(race.side, race.side)


# ---------------------------------------------------------------------------
# The structure code
# ---------------------------------------------------------------------------

def fnv1a(text: str) -> str:
    """32-bit FNV-1a of the UTF-8 bytes of text, as 8 lowercase hex digits (RRCore.fnv1a)."""
    # Lone surrogates become U+FFFD, as in the browser (a JSON file can hold them).
    text = str(text).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    h = 0x811C9DC5
    for b in text.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def structure_code(structure, seed_ids) -> str:
    """The code a results sheet carries (RRCore.structureCode)."""
    return fnv1a(canonical_text(structure) + "\n\n" + "\n".join(str(s) for s in (seed_ids or [])))


# ---------------------------------------------------------------------------
# A bracket.json's structure
# ---------------------------------------------------------------------------

def bracket_races(bracket: dict) -> list[Race]:
    """The checked races of a bracket.json. Raises StructureError when the structure is
    missing (null: it is only generated in the browser), unreadable, or does not fit the
    seeds."""
    text = bracket.get("structure") if isinstance(bracket, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise StructureError([
            "bracket.json has no stored structure (\"structure\" is null). Set the bracket up "
            "in the Event Manager first: it stores the structure text, which the results sheet "
            "is made from."])
    races, errors = parse_text(text)
    seeds = bracket.get("seeds") if isinstance(bracket.get("seeds"), list) else []
    errors = errors or validate(races, len(seeds))
    if errors:
        raise StructureError(errors)
    return races
