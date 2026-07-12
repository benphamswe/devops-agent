"""Convert LLM markdown output to Slack mrkdwn.

Slack uses its own mrkdwn dialect — markdown tables, ATX headers (## / ###),
and double-asterisk bold (**text**) do not render. This module normalizes
LLM-generated markdown so it displays correctly in Slack.

Reference: https://api.slack.com/reference/surfaces/formatting
"""
import re


def md_to_slack(text: str) -> str:
    """Convert markdown to Slack mrkdwn in-place.

    Conversions applied (in order):
    - ATX headings (#, ##, ###) -> *bold* line
    - Markdown tables -> key:value pairs
    - **bold** -> *bold*
    - Horizontal rules (---) -> blank line
    - Trailing whitespace per line
    """
    lines = text.split("\n")
    output: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]

        # ATX heading: # text / ## text / ### text / #### text
        heading_match = re.match(r"^#{1,4}\s+(.*)", line)
        if heading_match:
            output.append(f"*{heading_match.group(1).strip()}*")
            i += 1
            continue

        # Markdown table: detect header row followed by separator row
        if re.match(r"^\s*\|", line) and i + 1 < len(lines) and re.match(r"^\s*\|[-| :]+\|", lines[i + 1]):
            # Collect all rows until a non-table line
            table_rows: list[list[str]] = []
            while i < len(lines) and re.match(r"^\s*\|", lines[i]):
                row = lines[i]
                cells = [c.strip() for c in row.strip().strip("|").split("|")]
                table_rows.append(cells)
                i += 1
            # Skip separator row (index 1 if it looks like |---|)
            rows_to_render = [
                r for r in table_rows
                if not all(re.match(r"^[-: ]+$", c) for c in r if c)
            ]
            if len(rows_to_render) >= 2:
                # First row = header, rest = data rows
                headers = rows_to_render[0]
                for data_row in rows_to_render[1:]:
                    pairs = [
                        f"*{h}:* {v}"
                        for h, v in zip(headers, data_row)
                        if h and v
                    ]
                    output.append("  ".join(pairs))
            elif rows_to_render:
                # Single row — just join cells
                output.append("  ".join(c for c in rows_to_render[0] if c))
            continue

        # Standalone table row without a separator (belt-and-suspenders)
        if re.match(r"^\s*\|[-| :]+\|\s*$", line):
            i += 1
            continue

        # Horizontal rule
        if re.match(r"^\s*-{3,}\s*$", line) or re.match(r"^\s*\*{3,}\s*$", line):
            output.append("")
            i += 1
            continue

        # **bold** -> *bold*  (must come before * processing)
        line = re.sub(r"\*\*(.+?)\*\*", r"*\1*", line)

        output.append(line.rstrip())
        i += 1

    return "\n".join(output)
