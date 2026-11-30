"""What kind of mistake each reviewer fix corrected.

Labels are by hand, from the reviewer's note, for the fixes used in the spot
task. A fix can have several types; the first is the main one. They are stored
in `reviews.mistake_types` (comma-separated) so they live next to the note.

    shape         a decision diamond (or other shape) used for something that isn't one
    wiring        a wrong, missing, reversed or extra connection, or a node left unconnected
    missing_step  a step, part or participant left out
    wrong_fact    the content is factually or logically wrong
    off_question  the diagram doesn't show what the question asked
    syntax        a drawing problem: LaTeX shown as text, no arrows, undeclared parts
"""

TYPES = ("shape", "wiring", "missing_step", "wrong_fact", "off_question", "syntax")

LABELS = {
    4: "shape", 12: "shape", 28: "missing_step", 63: "shape", 64: "shape", 70: "wiring",
    75: "syntax", 79: "shape", 90: "shape", 91: "shape", 100: "shape", 121: "syntax,shape",
    141: "wrong_fact", 145: "shape", 161: "shape", 162: "shape,wiring", 168: "wrong_fact",
    174: "shape", 183: "wiring,shape", 187: "wiring", 193: "wiring", 204: "wrong_fact",
    224: "wrong_fact", 247: "syntax", 256: "wiring", 269: "wiring", 310: "shape", 325: "syntax",
    347: "syntax,missing_step", 363: "shape", 369: "missing_step", 382: "wiring", 385: "wiring",
    387: "wiring", 389: "wrong_fact,syntax", 394: "wiring", 395: "wiring", 398: "wiring",
    403: "off_question", 404: "wrong_fact", 406: "shape", 425: "wrong_fact", 441: "wrong_fact",
    449: "shape", 454: "off_question", 457: "wiring", 462: "wrong_fact", 464: "wrong_fact",
    473: "wiring", 475: "shape", 484: "wiring", 504: "wiring", 518: "syntax,wrong_fact",
    527: "shape", 532: "syntax", 535: "wiring", 564: "wrong_fact", 576: "wrong_fact",
    583: "syntax,shape,wiring", 594: "wiring,shape",
}


def store_labels(con) -> int:
    """Write LABELS into reviews.mistake_types (on each sample's first 'fix' review). Returns rows updated."""
    if "mistake_types" not in {r[1] for r in con.execute("PRAGMA table_info(reviews)")}:
        con.execute("ALTER TABLE reviews ADD COLUMN mistake_types TEXT")
    n = 0
    with con:
        for sample_id, types in LABELS.items():
            assert all(t in TYPES for t in types.split(",")), (sample_id, types)
            row = con.execute("SELECT id FROM reviews WHERE sample_id=? AND verdict='fix' ORDER BY id LIMIT 1",
                              (sample_id,)).fetchone()
            if row:
                con.execute("UPDATE reviews SET mistake_types=? WHERE id=?", (types, row[0]))
                n += 1
    return n
