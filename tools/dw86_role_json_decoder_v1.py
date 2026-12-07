"""Versioned role envelope decoding, never a canonical response rewrite."""
from tools import dw84_delegated_probe_pack_v1 as p

STRICT = 'strict-json-v1'
ESCAPE = 'single-escape-json-v1'
POLICY = ('role-format=single-escape-json-v1; raw UTF-8 <=8192 bytes; '
          'one exact escape envelope or raw JSON; no recursive decoding, '
          'entity decoding or arbitrary text extraction; raw response digests retained; '
          'existing strict JSON and role schemas remain mandatory')


def role_text(text, role_format):
    if role_format == STRICT:
        return text
    p.require(role_format == ESCAPE, 'UNKNOWN_ROLE_FORMAT')
    p.require(type(text) is str, 'INVALID_ROLE_OUTPUT_SIZE')
    try:
        size = len(text.encode('utf-8'))
    except UnicodeEncodeError as exc:
        raise p.PackStop('INVALID_ROLE_UTF8') from exc
    p.require(0 < size <= 8192, 'INVALID_ROLE_OUTPUT_SIZE')
    stripped = text.strip(' \t\r\n')
    if stripped.startswith('<escape>') and stripped.endswith('</escape>'):
        inner = stripped[len('<escape>'):-len('</escape>')].strip(' \t\r\n')
        p.require(inner.startswith('{') and inner.endswith('}'), 'INVALID_ESCAPE_ENVELOPE')
        return inner
    return text
