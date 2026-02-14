#!/usr/bin/env python3
"""Hashline MCP Server — content-hash-tagged file reading and editing."""

import hashlib
import json
import os

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("hashline")


def _hash(line: str) -> str:
    """2-char content hash of a line."""
    return hashlib.sha256(line.encode("utf-8")).hexdigest()[:2]


def _parse_ref(ref: str) -> tuple[int, str]:
    """Parse 'N:hh' → (line_number, hash).  Line 0 means beginning-of-file."""
    i = ref.index(":")
    return int(ref[:i]), ref[i + 1 :]


def _verify(lines: list[str], num: int, h: str) -> str | None:
    """Return error string if hash doesn't match, else None."""
    if num == 0:
        return None  # virtual BOF anchor — always valid
    if num < 1 or num > len(lines):
        return f"line {num} out of range (file has {len(lines)} lines)"
    actual = _hash(lines[num - 1])
    if actual != h:
        return (
            f"line {num}: hash mismatch (expected '{h}', got '{actual}') — "
            f"file has changed since last read. "
            f"Current content: {lines[num - 1]!r}"
        )
    return None


# ── Tools ────────────────────────────────────────────────────────────────


@mcp.tool()
def hashline_read(file_path: str, offset: int = 0, limit: int = 0) -> str:
    """Read a file with content-hash-tagged lines.

    Each output line:  N:hh|content
    where N is the 1-based line number and hh is a 2-char content hash.

    Example:
        1:a3|function hello() {
        2:f1|  return "world";
        3:0e|}

    Use the N:hh tags with hashline_edit to make targeted edits.

    Args:
        file_path: Absolute path to the file.
        offset: Start at this 1-based line number (default: beginning).
        limit: Max lines to return (default: all).
    """
    if not os.path.isabs(file_path):
        return f"error: path must be absolute: {file_path}"
    if not os.path.exists(file_path):
        return f"error: not found: {file_path}"
    if os.path.isdir(file_path):
        return f"error: is a directory: {file_path}"

    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()

    start = max(0, offset - 1) if offset > 0 else 0
    end = (start + limit) if limit > 0 else len(lines)
    end = min(end, len(lines))

    parts = []
    for i in range(start, end):
        parts.append(f"{i + 1}:{_hash(lines[i])}|{lines[i]}")
    return "\n".join(parts)


@mcp.tool()
def hashline_edit(file_path: str, edits: str) -> str:
    """Edit a file using hashline references from a previous hashline_read.

    All hashes are verified BEFORE any changes are applied.
    If any hash doesn't match, the entire edit is rejected.

    edits is a JSON array of operations:

      Replace one line:
        {"type":"replace", "start":"2:f1", "content":"  return 42;"}

      Replace a range (start through end, inclusive):
        {"type":"replace", "start":"2:f1", "end":"4:a3", "content":"line1\\nline2"}

      Insert after a line (use "0:" for beginning of file):
        {"type":"insert_after", "anchor":"3:0e", "content":"new line"}

      Delete one line or a range:
        {"type":"delete", "start":"5:b2"}
        {"type":"delete", "start":"5:b2", "end":"8:c4"}

    Args:
        file_path: Absolute path to the file.
        edits: JSON array of edit operations (see above).
    """
    if not os.path.isabs(file_path):
        return f"error: path must be absolute: {file_path}"
    if not os.path.exists(file_path):
        return f"error: not found: {file_path}"

    # Read current content
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()
    trailing_newline = raw.endswith("\n")
    lines = raw.splitlines()

    # Parse edits
    try:
        ops = json.loads(edits)
    except json.JSONDecodeError as e:
        return f"error: invalid JSON: {e}"
    if not isinstance(ops, list):
        return "error: edits must be a JSON array"

    # ── Phase 1: validate all operations and verify hashes ───────────

    parsed: list[tuple[str, int, int, str]] = []  # (type, start, end, content)
    errors: list[str] = []
    warnings: list[str] = []

    for idx, op in enumerate(ops):
        t = op.get("type")

        if t == "replace":
            s_ref = op.get("start")
            e_ref = op.get("end", s_ref)
            content = op.get("content", "")
            if not s_ref:
                errors.append(f"op {idx}: replace needs 'start'")
                continue
            try:
                s_num, s_h = _parse_ref(s_ref)
                e_num, e_h = _parse_ref(e_ref)
            except Exception as exc:
                errors.append(f"op {idx}: bad ref: {exc}")
                continue
            err = _verify(lines, s_num, s_h)
            if err:
                errors.append(f"op {idx}: {err}")
            if e_ref != s_ref:
                err = _verify(lines, e_num, e_h)
                if err:
                    errors.append(f"op {idx}: {err}")
            if s_num > e_num:
                errors.append(f"op {idx}: start {s_num} > end {e_num}")
            if content.split("\n") == lines[s_num - 1 : e_num]:
                warnings.append(f"op {idx}: null edit — content is identical to lines {s_num}..{e_num}")
                continue
            parsed.append(("replace", s_num, e_num, content))

        elif t == "insert_after":
            a_ref = op.get("anchor")
            content = op.get("content", "")
            if not a_ref:
                errors.append(f"op {idx}: insert_after needs 'anchor'")
                continue
            try:
                a_num, a_h = _parse_ref(a_ref)
            except Exception as exc:
                errors.append(f"op {idx}: bad ref: {exc}")
                continue
            err = _verify(lines, a_num, a_h)
            if err:
                errors.append(f"op {idx}: {err}")
            parsed.append(("insert_after", a_num, a_num, content))

        elif t == "delete":
            s_ref = op.get("start")
            e_ref = op.get("end", s_ref)
            if not s_ref:
                errors.append(f"op {idx}: delete needs 'start'")
                continue
            try:
                s_num, s_h = _parse_ref(s_ref)
                e_num, e_h = _parse_ref(e_ref)
            except Exception as exc:
                errors.append(f"op {idx}: bad ref: {exc}")
                continue
            err = _verify(lines, s_num, s_h)
            if err:
                errors.append(f"op {idx}: {err}")
            if e_ref != s_ref:
                err = _verify(lines, e_num, e_h)
                if err:
                    errors.append(f"op {idx}: {err}")
            if s_num > e_num:
                errors.append(f"op {idx}: start {s_num} > end {e_num}")
            parsed.append(("delete", s_num, e_num, ""))

        else:
            errors.append(f"op {idx}: unknown type '{t}'")

    if errors:
        return "rejected (file may have changed since last read):\n" + "\n".join(errors)

    # ── Phase 2: sort descending by start line (apply bottom-up) ─────

    parsed.sort(key=lambda x: x[1], reverse=True)

    # ── Phase 3: apply edits ─────────────────────────────────────────

    for t, start, end, content in parsed:
        new = content.split("\n")
        if t == "replace":
            lines[start - 1 : end] = new
        elif t == "insert_after":
            lines[start:start] = new
        elif t == "delete":
            lines[start - 1 : end] = []

    # Write back, preserving original trailing-newline behaviour
    with open(file_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
        if trailing_newline or lines:
            f.write("\n")

    msg = f"ok: {len(parsed)} edit(s) applied to {file_path}"
    if warnings:
        msg += "\nwarnings:\n" + "\n".join(warnings)
    return msg


if __name__ == "__main__":
    mcp.run(transport="stdio")
