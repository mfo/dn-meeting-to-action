"""A draft as a card shows it: an issue's title and description, a mail's five fields.

The draft itself stays one markdown text, the one pi writes and the one the log keeps: these
functions only split it for the page and join the page's fields back into it.
"""
import re

MAIL_FIELDS = (("to", "À"), ("cc", "Cc"), ("bcc", "Cci"), ("subject", "Objet"))
HEADER = re.compile(r"^(À|A|To|Cc|Cci|Bcc|Objet|Subject)\s*:\s*(.*)$", re.IGNORECASE)
NAMES = {"à": "to", "a": "to", "to": "to", "cc": "cc", "cci": "bcc", "bcc": "bcc", "objet": "subject", "subject": "subject"}


def issue_fields(draft):
    """The first line, without its « # », is the title; the rest is the description."""
    lines = (draft or "").strip().splitlines()
    if lines and lines[0].startswith("#"):
        return {"title": lines[0].lstrip("# ").strip(), "description": "\n".join(lines[1:]).strip()}
    return {"title": "", "description": "\n".join(lines).strip()}


def issue_draft(title, description):
    return f"# {title.strip()}\n\n{description.strip()}\n"


def mail_fields(draft):
    """The header lines at the top (À, Cc, Cci, Objet), then the body after the first blank line."""
    fields = {name: "" for name, _ in MAIL_FIELDS}
    lines = (draft or "").strip().splitlines()
    index = 0
    while index < len(lines) and (match := HEADER.match(lines[index].strip())):
        fields[NAMES[match.group(1).lower()]] = match.group(2).strip()
        index += 1
    fields["body"] = "\n".join(lines[index:]).strip()
    return fields


def mail_draft(fields):
    head = "\n".join(f"{label} : {fields.get(name, '').strip()}" for name, label in MAIL_FIELDS)
    return f"{head}\n\n{fields.get('body', '').strip()}\n"


def fields(kind, draft):
    return issue_fields(draft) if kind == "issue" else mail_fields(draft) if kind == "mail" else {}


def draft_of(kind, values):
    return issue_draft(values.get("title", ""), values.get("description", "")) if kind == "issue" else mail_draft(values)
