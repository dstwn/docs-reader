---
name: drive-docx-reader
description: Read .docx files from Google Drive with ~90% fewer tokens. Use when read_file with a file ID fails because the file is an uploaded .docx rather than a native Google Doc, when reading Word documents via Google Drive MCP tools, or when download/export output is too large for context. Parses locally to clean Markdown instead of base64.
---

# Read `.docx` without burning tokens

**Trigger:** `read_file` + fileId fails or returns garbled binary → the file
is an uploaded `.docx`, not a native Google Doc → follow this skill instead
of retrying `read_file`.

`read_file` fails on `.docx` (binary, not a native Google Doc).
`download_file` / `export_file` into the LLM costs ~70–80k tokens for a
227 KB file (base64). Never send those outputs to the LLM.

## Required order

1. Skip `search` when the file ID is already in the user's pasted URL.
   Otherwise search with `exact_name` + `mime_type_filter`.
2. Call `get_file_metadata(id)` first — report title/size/mimeType only.
   Do not call `read_file` / `export_file` yet.
3. If `mimeType = ...wordprocessingml.document` (`.docx`):
   - First try the connector's text reader if it has one: the claude.ai Google Drive connector's
     `read_file_content` accepts `.docx` and returns converted text (tested on a 271 KB BRD: about
     8k tokens, tables kept as Markdown tables), so no download is needed. Use the extractor below only
     when that tool is missing, fails, or returns garbled/truncated text ("may be incomplete for very
     large files"), or when you want just one section (`--section`).
   - Do NOT `read_file` (fails/binary).
   - Do NOT send `export_file` / `download_file` output to the LLM.
   - Download bytes to `/tmp` via local tooling (NOT into LLM context),
     then run the bundled extractor (stdlib only, no install — resolve
     paths relative to this SKILL.md's directory):
     `python3 scripts/extract.py /tmp/file.docx -o /tmp/file.md`
4. Read `/tmp/file.md` per section, not the whole file:
   `python3 scripts/extract.py /tmp/file.docx --section 6`
   If the section isn't found the extractor prints `warning: section ... not found` on stderr and returns the
   whole document, so check stderr before trusting a filtered read.
5. Don't `list_comments` / export PDF unless explicitly asked.

## What the extractor drops (not content, safe)

- XML metadata: author, revision, font, style IDs
- Image binaries, drawing anchors
- Empty paragraphs, double spaces → single, `\n{3,}` → `\n\n`
- Duplicated per-section headers/footers (kept once)

## What it preserves (same content, lossless text)

- Order, section numbers, requirement IDs
- Content-control (`w:sdt`) text, nested tables, merged cells (columns stay aligned), `|` escaped in cells
- Footnotes/endnotes and header/footer (once, deduplicated) at the end; skip them with `--no-notes`
- Tables → compact Markdown `| a | b |` (not XML)
- List/bullet levels

## Token math

- base64 into LLM: ~310k chars ≈ 77k tokens (232,916-byte file)
- extracted Markdown: ~30k chars ≈ 7.6k tokens → saves ~90%
- section filter saves another 60–80%. Quick rule: `tokens ~= chars/4`
