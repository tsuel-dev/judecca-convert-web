"""Source-language parsers bundled in this package (TypeScript, JavaScript, HTML, CSS)."""

from .js_ts_parser import parse_js, parse_ts
from .css_parser import parse_css
from .html_parser import parse_html

__all__ = ['parse_js', 'parse_ts', 'parse_css', 'parse_html']
