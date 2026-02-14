#!/usr/bin/env python3
"""Tests for hashline_server core logic."""

import json
import os
import tempfile

# Import the server module directly
import hashline_server as hs


def make_file(content: str) -> str:
    """Write content to a temp file and return its path."""
    fd, path = tempfile.mkstemp(suffix=".txt")
    with os.fdopen(fd, "w") as f:
        f.write(content)
    return path


def test_hash_determinism():
    """Same content → same hash, different content → (usually) different hash."""
    assert hs._hash("hello") == hs._hash("hello")
    assert len(hs._hash("hello")) == 2
    # Not a guarantee, but vanishingly unlikely to collide on these two:
    assert hs._hash("hello") != hs._hash("world")
    print("  hash determinism: ok")


def test_read_basic():
    path = make_file("alpha\nbeta\ngamma\n")
    out = hs.hashline_read(path)
    lines = out.split("\n")
    assert len(lines) == 3
    # Check format: N:hh|content
    for i, expected in enumerate(["alpha", "beta", "gamma"]):
        num, rest = lines[i].split(":", 1)
        assert int(num) == i + 1
        h, content = rest.split("|", 1)
        assert len(h) == 2
        assert content == expected
    os.unlink(path)
    print("  read basic: ok")


def test_read_offset_limit():
    path = make_file("a\nb\nc\nd\ne\n")
    out = hs.hashline_read(path, offset=2, limit=2)
    lines = out.split("\n")
    assert len(lines) == 2
    assert lines[0].endswith("|b")
    assert lines[1].endswith("|c")
    os.unlink(path)
    print("  read offset/limit: ok")


def test_edit_replace_single():
    path = make_file("one\ntwo\nthree\n")
    # Read to get hashes
    out = hs.hashline_read(path)
    # Parse line 2's ref
    line2 = out.split("\n")[1]
    ref = line2.split("|")[0]  # "2:hh"

    edits = json.dumps([{"type": "replace", "start": ref, "content": "TWO"}])
    result = hs.hashline_edit(path, edits)
    assert result.startswith("ok"), f"Expected ok, got: {result}"

    with open(path) as f:
        assert f.read() == "one\nTWO\nthree\n"
    os.unlink(path)
    print("  edit replace single: ok")


def test_edit_replace_range():
    path = make_file("a\nb\nc\nd\ne\n")
    out = hs.hashline_read(path)
    lines = out.split("\n")
    ref2 = lines[1].split("|")[0]  # "2:hh"
    ref4 = lines[3].split("|")[0]  # "4:hh"

    edits = json.dumps([
        {"type": "replace", "start": ref2, "end": ref4, "content": "X\nY"}
    ])
    result = hs.hashline_edit(path, edits)
    assert result.startswith("ok"), f"Expected ok, got: {result}"

    with open(path) as f:
        assert f.read() == "a\nX\nY\ne\n"
    os.unlink(path)
    print("  edit replace range: ok")


def test_edit_insert_after():
    path = make_file("first\nlast\n")
    out = hs.hashline_read(path)
    ref1 = out.split("\n")[0].split("|")[0]

    edits = json.dumps([
        {"type": "insert_after", "anchor": ref1, "content": "middle"}
    ])
    result = hs.hashline_edit(path, edits)
    assert result.startswith("ok"), f"Expected ok, got: {result}"

    with open(path) as f:
        assert f.read() == "first\nmiddle\nlast\n"
    os.unlink(path)
    print("  edit insert_after: ok")


def test_edit_insert_at_beginning():
    path = make_file("second\n")
    edits = json.dumps([
        {"type": "insert_after", "anchor": "0:", "content": "first"}
    ])
    result = hs.hashline_edit(path, edits)
    assert result.startswith("ok"), f"Expected ok, got: {result}"

    with open(path) as f:
        assert f.read() == "first\nsecond\n"
    os.unlink(path)
    print("  edit insert at beginning: ok")


def test_edit_delete():
    path = make_file("a\nb\nc\nd\n")
    out = hs.hashline_read(path)
    lines = out.split("\n")
    ref2 = lines[1].split("|")[0]
    ref3 = lines[2].split("|")[0]

    edits = json.dumps([
        {"type": "delete", "start": ref2, "end": ref3}
    ])
    result = hs.hashline_edit(path, edits)
    assert result.startswith("ok"), f"Expected ok, got: {result}"

    with open(path) as f:
        assert f.read() == "a\nd\n"
    os.unlink(path)
    print("  edit delete range: ok")


def test_stale_hash_rejected():
    """Edit with wrong hash should be rejected."""
    path = make_file("hello\nworld\n")
    edits = json.dumps([
        {"type": "replace", "start": "1:xx", "content": "nope"}
    ])
    result = hs.hashline_edit(path, edits)
    assert result.startswith("rejected"), f"Expected rejection, got: {result}"

    # File should be unchanged
    with open(path) as f:
        assert f.read() == "hello\nworld\n"
    os.unlink(path)
    print("  stale hash rejected: ok")


def test_multiple_edits_bottom_up():
    """Multiple non-overlapping edits applied correctly."""
    path = make_file("a\nb\nc\nd\ne\n")
    out = hs.hashline_read(path)
    lines = out.split("\n")
    ref2 = lines[1].split("|")[0]
    ref4 = lines[3].split("|")[0]

    edits = json.dumps([
        {"type": "replace", "start": ref2, "content": "B"},
        {"type": "replace", "start": ref4, "content": "D"},
    ])
    result = hs.hashline_edit(path, edits)
    assert result.startswith("ok"), f"Expected ok, got: {result}"

    with open(path) as f:
        assert f.read() == "a\nB\nc\nD\ne\n"
    os.unlink(path)
    print("  multiple edits bottom-up: ok")


def test_insert_blank_line():
    """insert_after with empty content should insert a blank line."""
    path = make_file("above\nbelow\n")
    out = hs.hashline_read(path)
    ref1 = out.split("\n")[0].split("|")[0]

    edits = json.dumps([
        {"type": "insert_after", "anchor": ref1, "content": ""}
    ])
    result = hs.hashline_edit(path, edits)
    assert result.startswith("ok"), f"Expected ok, got: {result}"

    with open(path) as f:
        assert f.read() == "above\n\nbelow\n"
    os.unlink(path)
    print("  insert blank line: ok")


def test_null_edit_warned():
    """Replacing a line with identical content should warn, not reject."""
    path = make_file("hello\nworld\n")
    out = hs.hashline_read(path)
    ref1 = out.split("\n")[0].split("|")[0]

    edits = json.dumps([
        {"type": "replace", "start": ref1, "content": "hello"}
    ])
    result = hs.hashline_edit(path, edits)
    assert result.startswith("ok"), f"Expected ok, got: {result}"
    assert "null edit" in result, f"Expected null edit warning, got: {result}"
    assert "0 edit(s) applied" in result

    # File should be unchanged
    with open(path) as f:
        assert f.read() == "hello\nworld\n"
    os.unlink(path)
    print("  null edit warned: ok")


def test_null_edit_range_warned():
    """Replacing a range with identical content should warn, not reject."""
    path = make_file("a\nb\nc\n")
    out = hs.hashline_read(path)
    lines = out.split("\n")
    ref1 = lines[0].split("|")[0]
    ref2 = lines[1].split("|")[0]

    edits = json.dumps([
        {"type": "replace", "start": ref1, "end": ref2, "content": "a\nb"}
    ])
    result = hs.hashline_edit(path, edits)
    assert result.startswith("ok"), f"Expected ok, got: {result}"
    assert "null edit" in result, f"Expected null edit warning, got: {result}"
    assert "0 edit(s) applied" in result

    with open(path) as f:
        assert f.read() == "a\nb\nc\n"
    os.unlink(path)
    print("  null edit range warned: ok")


def test_null_edit_partial_batch():
    """A batch with one real edit and one null edit: real applies, null warns."""
    path = make_file("a\nb\nc\n")
    out = hs.hashline_read(path)
    lines = out.split("\n")
    ref1 = lines[0].split("|")[0]
    ref2 = lines[1].split("|")[0]

    edits = json.dumps([
        {"type": "replace", "start": ref1, "content": "a"},  # null edit
        {"type": "replace", "start": ref2, "content": "B"},  # real edit
    ])
    result = hs.hashline_edit(path, edits)
    assert result.startswith("ok"), f"Expected ok, got: {result}"
    assert "1 edit(s) applied" in result
    assert "null edit" in result

    with open(path) as f:
        assert f.read() == "a\nB\nc\n"
    os.unlink(path)
    print("  null edit partial batch: ok")


if __name__ == "__main__":
    print("Running hashline tests...")
    test_hash_determinism()
    test_read_basic()
    test_read_offset_limit()
    test_edit_replace_single()
    test_edit_replace_range()
    test_edit_insert_after()
    test_edit_insert_at_beginning()
    test_edit_delete()
    test_stale_hash_rejected()
    test_multiple_edits_bottom_up()
    test_insert_blank_line()
    test_null_edit_warned()
    test_null_edit_range_warned()
    test_null_edit_partial_batch()
    print("\nAll tests passed!")
