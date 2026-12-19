"""Formatted notes: plain text, the editor document (Quill delta) and sanitized HTML."""

import json
import re

# Plain text of a note, as typed.
NOTES_MAX_LENGTH = 2000
# The editor document and its HTML carry the markup on top of the text.
NOTES_MARKUP_MAX_LENGTH = 50000

ALLOWED_TAGS = ("p", "br", "strong", "em", "u", "s", "a", "ul", "ol", "li", "span")
# Colours the editor sets, as rgb(), hex or a colour name.
_STYLE_RULE = re.compile(
    r"^\s*(color|background-color)\s*:\s*"
    r"(#[0-9a-fA-F]{3,8}|rgba?\(\s*[0-9.,%\s]+\)|[a-zA-Z]{3,20})\s*$"
)
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_SAFE_SCHEMES = ("http:", "https:", "mailto:")

_sanitizer = None


def normalizeLinkUrl(url):
    """A link without a scheme points to another site, never to the OctoPrint page."""
    url = (url or "").strip()
    if not url or _SCHEME.match(url) or url.startswith("//"):
        return url
    return "https://" + url


def safeLinkUrl(url):
    """The link as a web or mail address, or None if it points anywhere else."""
    url = normalizeLinkUrl(url)
    if url.startswith("//"):
        url = "https:" + url
    return url if url.lower().startswith(_SAFE_SCHEMES) else None


def _styleOf(value):
    rules = [rule for rule in (value or "").split(";") if _STYLE_RULE.match(rule)]
    return "; ".join(rule.strip() for rule in rules)


def _cleanElement(element):
    # Links open in a new tab and only to web or mail addresses; others become text.
    if element.tag == "a":
        href = safeLinkUrl(element.get("href"))
        if href is None:
            element.tag = "span"
            element.attrib.clear()
        else:
            element.attrib.clear()
            element.set("href", href)
            element.set("target", "_blank")
            element.set("rel", "noopener noreferrer")
    elif element.tag == "span":
        style = _styleOf(element.get("style"))
        element.attrib.clear()
        if style:
            element.set("style", style)
    return element


def _isMergeable(first, second):
    # Neighbouring spans and links merge only when they look and point the same.
    return dict(first.attrib) == dict(second.attrib)


def _getSanitizer():
    global _sanitizer
    if _sanitizer is None:
        # A dependency of OctoPrint itself.
        from html_sanitizer import Sanitizer

        _sanitizer = Sanitizer(
            {
                "tags": set(ALLOWED_TAGS),
                "attributes": {"a": ("href", "target", "rel"), "span": ("style",)},
                "empty": {"br"},
                "separate": {"a", "p", "li", "ul", "ol"},
                "whitespace": {"br"},
                # NFC instead of NFKC, so characters like ² stay as typed.
                "keep_typographic_whitespace": True,
                "sanitize_href": lambda href: href,
                "element_postprocessors": [_cleanElement],
                "is_mergeable": _isMergeable,
            }
        )
    return _sanitizer


def sanitizeHtml(html):
    """The note HTML with only the formatting the editor offers; scripts and handlers
    go."""
    if not html:
        return ""
    # The editor writes every space as a no-break space, which would keep lines from
    # wrapping.
    html = html.replace("&nbsp;", " ").replace("\xa0", " ")
    return _getSanitizer().sanitize(html).strip()


def validateNote(data, textKey, deltaKey, htmlKey, label, errors):
    """Checks a note of a request; returns (text, delta as JSON text, sanitized HTML)."""
    text = data.get(textKey)
    if text is None:
        text = ""
    if not isinstance(text, str):
        errors.append("The {} must be text".format(label))
        return "", "", ""
    if len(text) > NOTES_MAX_LENGTH:
        verb = "are" if label.endswith("s") else "is"
        errors.append(
            "The {} {} longer than {} characters".format(label, verb, NOTES_MAX_LENGTH)
        )
    text = text.strip()

    delta = data.get(deltaKey)
    if isinstance(delta, str):
        try:
            delta = json.loads(delta) if delta.strip() else None
        except ValueError:
            delta = False
    if delta is not None and not (
        isinstance(delta, dict) and isinstance(delta.get("ops"), list)
    ):
        errors.append("The formatting of the {} is not valid".format(label))
        delta = None
    delta = json.dumps(delta, separators=(",", ":")) if delta else ""

    html = data.get(htmlKey)
    if html is None:
        html = ""
    if not isinstance(html, str):
        errors.append("The formatting of the {} is not valid".format(label))
        html = ""

    if len(delta) > NOTES_MARKUP_MAX_LENGTH or len(html) > NOTES_MARKUP_MAX_LENGTH:
        errors.append("The formatting of the {} is too long".format(label))
    if not text:
        # An empty note keeps no formatting.
        return "", "", ""
    return text, delta, sanitizeHtml(html)
