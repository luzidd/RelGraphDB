"""Reference implementation of the staging digest (see staging_digest() in schema.sql).

The parser computes staging_digest() over exactly the rows it loads into
stage_conversations / stage_messages and passes the result to begin_import().
import_snapshot() recomputes it in the database with the SQL function
staging_digest() and refuses the import if the two differ.

Row formats (same column order as the staging tables):
  conversations: (external_id, title, updated_at, current_node)
  messages:      (conversation_ext, external_id, parent_ext, role, sent_at, content)
UUIDs as str or uuid.UUID, timestamps as timezone-aware datetime, any field
except IDs and role may be None. None is encoded as \\N, so None and "" differ.
"""
import hashlib
import uuid
from datetime import datetime, timedelta, timezone

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_NULL = "\\N"          # backslash + N; no encoded value can look like this


def _uuid(value):
    return _NULL if value is None else str(uuid.UUID(str(value)))      # lowercase, hyphenated


def _micros(ts):
    if ts is None:
        return _NULL
    if ts.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return str((ts - _EPOCH) // timedelta(microseconds=1))


def _sha(text):
    return _NULL if text is None else hashlib.sha256(text.encode("utf-8")).hexdigest()


def staging_digest(conversations, messages):
    conv_lines = sorted(
        "\t".join((_uuid(ext), _sha(title), _micros(updated), _uuid(current)))
        for ext, title, updated, current in conversations)
    msg_lines = sorted(
        "\t".join((_uuid(conv), _uuid(ext), _uuid(parent), role, _micros(sent), _sha(content)))
        for conv, ext, parent, role, sent, content in messages)
    payload = "\n".join(conv_lines) + "\n--\n" + "\n".join(msg_lines)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
