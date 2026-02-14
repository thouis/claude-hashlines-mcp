# Hashline MCP Server

An MCP server that gives Claude Code two new tools — `hashline_read` and
`hashline_edit` — which use content-hash-tagged line references instead of
string matching for file edits.

The idea: instead of reproducing old content to identify *where* to edit
(like `str_replace`), the model references lines by their number and a
2-character content hash. The server verifies hashes before applying any
changes, rejecting the entire edit if the file has changed since the last
read.

See [ARTICLE.txt](ARTICLE.txt) for the motivation and benchmark results.

## Setup

```bash
# Create venv and install dependencies
python3 -m venv .venv
.venv/bin/pip install "mcp[cli]"
```

The `.mcp.json` at the project root tells Claude Code to start the server:

```json
{
  "mcpServers": {
    "hashline": {
      "type": "stdio",
      "command": "/absolute/path/to/.venv/bin/python3",
      "args": ["/absolute/path/to/hashline_server.py"]
    }
  }
}
```

After editing `.mcp.json`, **restart your Claude Code session** to pick up
the new server. Verify with `/mcp` inside Claude Code.

## Tools

### hashline_read

Reads a file and returns each line tagged with its number and content hash:

```
1:a3|function hello() {
2:f1|  return "world";
3:0e|}
```

Parameters:
- `file_path` — absolute path to the file
- `offset` — start at this 1-based line number (default: beginning)
- `limit` — max lines to return (default: all)

### hashline_edit

Edits a file using the `N:hh` references from a previous `hashline_read`.
All hashes are verified before any changes are applied. If any hash doesn't
match, nothing is written.

Parameters:
- `file_path` — absolute path to the file
- `edits` — JSON array of edit operations (see below)

#### Edit operations

**Replace** a single line:
```json
{"type": "replace", "start": "2:f1", "content": "  return 42;"}
```

**Replace** a range of lines (inclusive):
```json
{"type": "replace", "start": "2:f1", "end": "4:a3", "content": "line1\nline2"}
```

**Insert** after a line:
```json
{"type": "insert_after", "anchor": "3:0e", "content": "new line\nanother"}
```

**Insert** at the beginning of the file (line 0 is a virtual anchor):
```json
{"type": "insert_after", "anchor": "0:", "content": "first line"}
```

**Delete** a single line or range:
```json
{"type": "delete", "start": "5:b2"}
{"type": "delete", "start": "5:b2", "end": "8:c4"}
```

Multiple operations can be combined in one call. They are sorted by line
number and applied bottom-up so indices stay valid.

## Error handling

When a hash doesn't match, the response includes the line number, expected
vs actual hash, and the current content of that line:

```
rejected (file may have changed since last read):
op 0: line 3: hash mismatch (expected 'f1', got 'a3') — file has changed
since last read. Current content: '  return "universe";'
```

The model can then re-read the file and retry with fresh hashes.

## Tests

```bash
.venv/bin/python3 test_hashline.py
```

## How it works

- Hashes are the first 2 hex characters of the SHA-256 of the line content.
- Verification is stateless: hashes are recomputed from the current file at
  edit time and compared against the references the model remembered from its
  last read.
- The trailing newline of the original file is preserved.
