import argparse
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
import yaml
from dateutil.parser import parse as parse_date
from requests import Session
from requests.adapters import HTTPAdapter
from requests.exceptions import ConnectionError, SSLError, Timeout
from urllib3.util.retry import Retry


NOTION_API = "https://api.notion.com/v1"
DATABASE_VERSION = "2022-06-28"
DATA_SOURCE_VERSION = "2025-09-03"
MAX_RICH_TEXT = 1800
MAX_BLOCKS_PER_REQUEST = 100
VALID_CODE_LANGUAGES = {
    "abap",
    "abc",
    "agda",
    "arduino",
    "ascii art",
    "assembly",
    "bash",
    "basic",
    "bnf",
    "c",
    "c#",
    "c++",
    "clojure",
    "coffeescript",
    "coq",
    "css",
    "dart",
    "dhall",
    "diff",
    "docker",
    "ebnf",
    "elixir",
    "elm",
    "erlang",
    "f#",
    "flow",
    "fortran",
    "gherkin",
    "glsl",
    "go",
    "graphql",
    "groovy",
    "haskell",
    "hcl",
    "html",
    "idris",
    "java",
    "javascript",
    "json",
    "julia",
    "kotlin",
    "latex",
    "less",
    "lisp",
    "livescript",
    "llvm ir",
    "lua",
    "makefile",
    "markdown",
    "markup",
    "matlab",
    "mathematica",
    "mermaid",
    "nix",
    "notion formula",
    "objective-c",
    "ocaml",
    "pascal",
    "perl",
    "php",
    "plain text",
    "powershell",
    "prolog",
    "protobuf",
    "purescript",
    "python",
    "r",
    "racket",
    "reason",
    "ruby",
    "rust",
    "sass",
    "scala",
    "scheme",
    "scss",
    "shell",
    "smalltalk",
    "solidity",
    "sql",
    "swift",
    "toml",
    "typescript",
    "vb.net",
    "verilog",
    "vhdl",
    "visual basic",
    "webassembly",
    "xml",
    "yaml",
    "java/c/c++/c#",
}


@dataclass
class HexoPost:
    filepath: Path
    title: str
    date: datetime
    tags: list[str]
    categories: list[str]
    slug: str
    summary: str
    content: str
    cover: str | None = None


def die(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def normalize_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()]


def clean_invisible(text: str) -> str:
    # Remove zero-width and bidi control characters that sometimes appear in copied front matter.
    return re.sub(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]", "", text)


def read_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        die(f"Config file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data


def resolve_post_path(config_path: Path, configured_path: str) -> Path:
    base_dir = config_path.parent
    post_path = Path(configured_path)
    if not post_path.is_absolute():
        post_path = base_dir / post_path
    if post_path.exists():
        return post_path

    # The old config often says "_post" while Hexo's default directory is "_posts".
    if post_path.name == "_post":
        plural = post_path.with_name("_posts")
        if plural.exists():
            print(f"Using {plural} because configured path {post_path} does not exist.")
            return plural
    die(f"Hexo post path not found: {post_path}")


def parse_front_matter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    header = yaml.safe_load(parts[1]) or {}
    return header, parts[2].lstrip("\r\n")


def slug_hash(slug: str, date: datetime) -> str:
    import hashlib

    sha = hashlib.sha1()
    sha.update((slug + str(int(date.timestamp()))).encode("utf-8"))
    return sha.hexdigest()[:12]


def format_slug(post: dict[str, Any], fmt: str) -> str:
    date = post["date"]
    categories = post.get("categories") or []
    values = {
        "year": date.strftime("%Y"),
        "month": date.strftime("%m"),
        "day": f"{date.day:02d}",
        "i_month": str(date.month),
        "i_day": str(date.day),
        "hour": date.strftime("%H"),
        "minute": date.strftime("%M"),
        "second": date.strftime("%S"),
        "title": post.get("relative_title", ""),
        "category": "/".join(categories),
        "name": post.get("name", ""),
        "post_title": post.get("title", ""),
        "hash": slug_hash(post.get("relative_title", ""), date),
    }
    slug = fmt
    for key, value in values.items():
        slug = slug.replace(f":{key}", value)
    return slug.replace("//", "/").replace(" ", "")


def read_hexo_posts(post_dir: Path, slug_format: str) -> list[HexoPost]:
    posts: list[HexoPost] = []
    for filepath in post_dir.rglob("*.md"):
        raw = filepath.read_text(encoding="utf-8", errors="replace")
        header, body = parse_front_matter(raw)
        title = str(header.get("title") or filepath.stem)
        date_value = header.get("date")
        if isinstance(date_value, datetime):
            date = date_value
        elif date_value:
            try:
                date = parse_date(clean_invisible(str(date_value)))
            except Exception:
                print(f"Warning: could not parse date in {filepath}; using file creation time.")
                date = datetime.fromtimestamp(filepath.stat().st_ctime)
        else:
            date = datetime.fromtimestamp(filepath.stat().st_ctime)

        categories = normalize_list(header.get("categories"))
        tags = normalize_list(header.get("tags"))
        relative_title = str(filepath.relative_to(post_dir)).replace(" ", "")
        name = filepath.stem.strip()
        slug = format_slug(
            {
                "title": title,
                "date": date,
                "categories": categories,
                "relative_title": relative_title,
                "name": name,
            },
            slug_format,
        )
        plain_summary = re.sub(r"\s+", " ", re.sub(r"[#>*_`~\[\]()>!-]", " ", body)).strip()
        cover = header.get("cover")
        posts.append(
            HexoPost(
                filepath=filepath,
                title=title,
                date=date,
                tags=tags,
                categories=categories,
                slug=slug,
                summary=(plain_summary[:200] + "...") if len(plain_summary) > 200 else plain_summary,
                content=body.strip(),
                cover=str(cover).strip() if cover else None,
            )
        )
    posts.sort(key=lambda post: post.date.timestamp(), reverse=True)
    return posts


def extract_notion_id(value: str) -> str:
    candidate = value.strip()
    if re.fullmatch(r"[0-9a-fA-F-]{32,36}", candidate):
        return candidate.replace("-", "")
    parsed = urlparse(candidate)
    text = parsed.path + "?" + parsed.query
    matches = re.findall(r"[0-9a-fA-F]{32}", text.replace("-", ""))
    if not matches:
        die(f"Could not extract a Notion database/data source id from: {value}")
    return matches[0]


class NotionOfficialClient:
    def __init__(self, token: str):
        if not token:
            die("Missing Notion integration token. Set NOTION_API_KEY or notion_secret in config.")
        self.token = token
        retry = Retry(
            total=5,
            connect=5,
            read=5,
            status=5,
            backoff_factor=1.0,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET", "POST", "PATCH"),
            respect_retry_after_header=True,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=8)
        self.session = Session()
        self.session.mount("https://", adapter)

    def request(
        self,
        method: str,
        path: str,
        *,
        version: str,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = path if path.startswith("http") else f"{NOTION_API}{path}"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Notion-Version": version,
            "Content-Type": "application/json",
        }
        last_error: Exception | None = None
        for attempt in range(8):
            try:
                response = self.session.request(method, url, headers=headers, json=json_body, timeout=(20, 120))
            except (SSLError, ConnectionError, Timeout) as exc:
                last_error = exc
                sleep_seconds = min(2**attempt, 30)
                print(
                    f"  transient network error on {method} {path}: {exc}. "
                    f"Retrying in {sleep_seconds}s..."
                )
                time.sleep(sleep_seconds)
                continue
            if response.status_code == 429:
                retry_after = float(response.headers.get("Retry-After", "1"))
                time.sleep(retry_after)
                continue
            if response.ok:
                if not response.text:
                    return {}
                return response.json()
            if response.status_code >= 500 and attempt < 4:
                time.sleep(1 + attempt)
                continue
            try:
                detail = response.json()
            except Exception:
                detail = response.text
            raise RuntimeError(f"Notion API {method} {path} failed: {response.status_code} {detail}")
        raise RuntimeError(f"Notion API {method} {path} failed after retries: {last_error}")

    def detect_target(self, raw_id: str) -> tuple[str, str, dict[str, Any], str]:
        target_id = extract_notion_id(raw_id)
        try:
            schema = self.request("GET", f"/data_sources/{target_id}", version=DATA_SOURCE_VERSION)
            return "data_source", target_id, schema.get("properties", {}), DATA_SOURCE_VERSION
        except Exception as data_source_error:
            try:
                schema = self.request("GET", f"/databases/{target_id}", version=DATABASE_VERSION)
                return "database", target_id, schema.get("properties", {}), DATABASE_VERSION
            except Exception as database_error:
                raise RuntimeError(
                    "Could not retrieve target as either a data source or a legacy database. "
                    "Make sure the integration is shared with the target database/page.\n"
                    f"Data source error: {data_source_error}\n"
                    f"Database error: {database_error}"
                )

    def create_page(
        self,
        *,
        target_type: str,
        target_id: str,
        version: str,
        properties: dict[str, Any],
        cover_url: str | None = None,
    ) -> str:
        if target_type == "data_source":
            parent = {"data_source_id": target_id}
        else:
            parent = {"database_id": target_id}
        body: dict[str, Any] = {
            "parent": parent,
            "properties": properties,
        }
        if cover_url and cover_url.startswith(("http://", "https://")):
            body["cover"] = {"type": "external", "external": {"url": cover_url}}
        page = self.request("POST", "/pages", version=version, json_body=body)
        return page["id"]

    def append_children(self, page_id: str, blocks: list[dict[str, Any]], *, version: str) -> None:
        for start in range(0, len(blocks), MAX_BLOCKS_PER_REQUEST):
            chunk = blocks[start : start + MAX_BLOCKS_PER_REQUEST]
            self.request(
                "PATCH",
                f"/blocks/{page_id}/children",
                version=version,
                json_body={"children": chunk},
            )
            time.sleep(0.35)

    def archive_page(self, page_id: str, *, version: str) -> None:
        self.request("PATCH", f"/pages/{page_id}", version=version, json_body={"archived": True})

    def query_existing_slug(
        self,
        *,
        target_type: str,
        target_id: str,
        version: str,
        slug_property: str,
        slug: str,
        slug_property_type: str,
    ) -> bool:
        if slug_property_type not in {"rich_text", "url"}:
            return []
        endpoint = "/data_sources/{}/query" if target_type == "data_source" else "/databases/{}/query"
        property_filter_type = "rich_text" if slug_property_type == "rich_text" else "url"
        body = {
            "filter": {
                "property": slug_property,
                property_filter_type: {"equals": slug},
            },
            "page_size": 1,
        }
        result = self.request("POST", endpoint.format(target_id), version=version, json_body=body)
        return result.get("results", [])


def rich_text(value: str) -> list[dict[str, Any]]:
    text = str(value or "")
    if not text:
        return []
    chunks = [text[i : i + MAX_RICH_TEXT] for i in range(0, len(text), MAX_RICH_TEXT)]
    return [{"type": "text", "text": {"content": chunk}} for chunk in chunks]


def property_value(prop_type: str, value: Any) -> dict[str, Any] | None:
    if value is None or value == "" or value == []:
        return None
    if prop_type == "title":
        return {"title": rich_text(str(value))}
    if prop_type == "rich_text":
        return {"rich_text": rich_text(str(value))}
    if prop_type == "url":
        return {"url": str(value)}
    if prop_type == "date":
        if isinstance(value, datetime):
            return {"date": {"start": value.isoformat()}}
        return {"date": {"start": str(value)}}
    if prop_type == "select":
        items = normalize_list(value)
        return {"select": {"name": items[0]}} if items else None
    if prop_type == "status":
        return {"status": {"name": str(value)}}
    if prop_type == "multi_select":
        return {"multi_select": [{"name": item} for item in normalize_list(value)]}
    if prop_type == "checkbox":
        return {"checkbox": bool(value)}
    if prop_type == "number":
        try:
            return {"number": float(value)}
        except Exception:
            return None
    return None


def pick_property(
    schema: dict[str, Any],
    *,
    prop_type: str | None = None,
    candidates: list[str],
) -> tuple[str, str] | None:
    lowered = {name.lower(): name for name in schema}
    for candidate in candidates:
        actual = lowered.get(candidate.lower())
        if actual and (prop_type is None or schema[actual].get("type") == prop_type):
            return actual, schema[actual].get("type")
    if prop_type:
        for name, definition in schema.items():
            if definition.get("type") == prop_type:
                return name, prop_type
    return None


def build_page_properties(post: HexoPost, schema: dict[str, Any], mappings: dict[str, list[str]]) -> dict[str, Any]:
    fields = {
        "title": (post.title, "title", ["Name", "Title", "title"]),
        "type": ("Post", None, ["Type", "type"]),
        "status": ("Published", None, ["Status", "status"]),
        "summary": (post.summary, None, ["Summary", "summary", "Excerpt", "Description"]),
        "slug": (post.slug, None, ["Slug", "slug"]),
        "category": (post.categories[0] if post.categories else None, None, ["Category", "category"]),
        "tags": (post.tags, None, ["Tags", "tags"]),
        "date": (post.date, "date", ["Date", "date", "Published", "Created"]),
        "cover": (post.cover, None, ["Cover", "cover"]),
    }
    properties: dict[str, Any] = {}
    for logical_name, (value, preferred_type, default_candidates) in fields.items():
        candidates = mappings.get(logical_name) or default_candidates
        picked = pick_property(schema, prop_type=preferred_type, candidates=candidates)
        if not picked and logical_name != "title":
            picked = pick_property(schema, candidates=candidates)
        if not picked:
            continue
        property_name, property_type = picked
        converted = property_value(property_type, value)
        if converted is not None:
            properties[property_name] = converted
    return properties


def inline_or_plain_block(block_type: str, text: str) -> dict[str, Any]:
    return {
        "object": "block",
        "type": block_type,
        block_type: {"rich_text": rich_text(text)},
    }


def code_block(code: str, language: str) -> dict[str, Any]:
    safe_language = clean_invisible(language).lower().strip() if language else "plain text"
    aliases = {
        "": "plain text",
        "text": "plain text",
        "txt": "plain text",
        "plaintext": "plain text",
        "plain": "plain text",
        "plain-text": "plain text",
        "md": "markdown",
        "yml": "yaml",
        "js": "javascript",
        "ts": "typescript",
        "py": "python",
        "rb": "ruby",
        "rs": "rust",
        "ps1": "powershell",
        "sh": "shell",
        "zsh": "shell",
        "fish": "shell",
        "console": "shell",
        "terminal": "shell",
        "cmd": "shell",
        "csharp": "c#",
        "cpp": "c++",
        "objectivec": "objective-c",
        "objc": "objective-c",
        "htmlmixed": "html",
    }
    safe_language = aliases.get(safe_language, safe_language)
    if safe_language not in VALID_CODE_LANGUAGES:
        safe_language = "plain text"
    return {
        "object": "block",
        "type": "code",
        "code": {
            "rich_text": rich_text(code),
            "language": safe_language or "plain text",
        },
    }


def image_block(url: str, alt: str) -> dict[str, Any]:
    return {
        "object": "block",
        "type": "image",
        "image": {
            "type": "external",
            "external": {"url": url},
            "caption": rich_text(alt),
        },
    }


def markdown_to_blocks(markdown: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    paragraph_buffer: list[str] = []
    code_buffer: list[str] = []
    code_language = ""
    in_code = False

    def flush_paragraph() -> None:
        if paragraph_buffer:
            text = " ".join(line.strip() for line in paragraph_buffer).strip()
            if text:
                blocks.append(inline_or_plain_block("paragraph", text))
            paragraph_buffer.clear()

    for raw_line in markdown.splitlines():
        line = raw_line.rstrip()
        fence = re.match(r"^```(.*)$", line.strip())
        if fence:
            if in_code:
                blocks.append(code_block("\n".join(code_buffer), code_language))
                code_buffer.clear()
                code_language = ""
                in_code = False
            else:
                flush_paragraph()
                in_code = True
                code_language = fence.group(1).strip()
            continue

        if in_code:
            code_buffer.append(raw_line)
            continue

        if not line.strip():
            flush_paragraph()
            continue

        image = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$", line.strip())
        if image:
            flush_paragraph()
            alt, url = image.groups()
            if url.startswith(("http://", "https://")):
                blocks.append(image_block(url, alt))
            else:
                blocks.append(inline_or_plain_block("paragraph", f"[Local image not uploaded: {url}]"))
            continue

        heading = re.match(r"^(#{1,6})\s+(.+)$", line)
        if heading:
            flush_paragraph()
            level = min(len(heading.group(1)), 3)
            blocks.append(inline_or_plain_block(f"heading_{level}", heading.group(2).strip()))
            continue

        if re.match(r"^\s*([-*_])\s*\1\s*\1\s*$", line):
            flush_paragraph()
            blocks.append({"object": "block", "type": "divider", "divider": {}})
            continue

        quote = re.match(r"^>\s?(.*)$", line)
        if quote:
            flush_paragraph()
            blocks.append(inline_or_plain_block("quote", quote.group(1)))
            continue

        bullet = re.match(r"^\s*[-*+]\s+(.+)$", line)
        if bullet:
            flush_paragraph()
            blocks.append(inline_or_plain_block("bulleted_list_item", bullet.group(1).strip()))
            continue

        numbered = re.match(r"^\s*\d+[.)]\s+(.+)$", line)
        if numbered:
            flush_paragraph()
            blocks.append(inline_or_plain_block("numbered_list_item", numbered.group(1).strip()))
            continue

        paragraph_buffer.append(line)

    if in_code:
        blocks.append(code_block("\n".join(code_buffer), code_language))
    flush_paragraph()
    return blocks


def load_property_mappings(config: dict[str, Any]) -> dict[str, list[str]]:
    raw = config.get("property_mappings") or {}
    mappings: dict[str, list[str]] = {}
    for key, value in raw.items():
        mappings[str(key)] = normalize_list(value)
    return mappings


def main() -> None:
    parser = argparse.ArgumentParser(description="Import Hexo Markdown posts into Notion using the official API.")
    parser.add_argument("-c", "--config", default="config.yaml", help="Path to config YAML.")
    parser.add_argument("--dry-run", action="store_true", help="Parse posts and schema without creating pages.")
    parser.add_argument("--limit", type=int, default=0, help="Import only the first N posts after sorting by date.")
    parser.add_argument("--start-at", type=int, default=1, help="Start from the Nth post after sorting by date.")
    parser.add_argument("--skip-existing", action="store_true", help="Skip posts whose slug already exists.")
    parser.add_argument(
        "--replace-existing",
        action="store_true",
        help="Archive existing pages with the same slug before importing. Useful after a failed partial import.",
    )
    args = parser.parse_args()

    config_path = Path(args.config).resolve()
    config = read_config(config_path)
    token = os.environ.get("NOTION_API_KEY") or config.get("notion_secret") or config.get("notion_token")
    target_url = config.get("target_url") or config.get("data_source_url") or config.get("database_url")
    if not target_url:
        die("Config must include target_url, data_source_url, or database_url.")

    hexo_post_path = config.get("hexo_post_path", "_posts")
    post_dir = resolve_post_path(config_path, hexo_post_path)
    slug_format = config.get("slug_format") or config.get("sulg_format") or ":year/:month/:day/:title"
    posts = read_hexo_posts(post_dir, slug_format)
    if args.start_at < 1:
        die("--start-at must be >= 1.")
    if args.start_at > 1:
        posts = posts[args.start_at - 1 :]
    if args.limit:
        posts = posts[: args.limit]
    print(f"Found {len(posts)} posts in {post_dir}.")
    if not posts:
        return

    if args.dry_run and not token:
        for post in posts[:10]:
            print(f"DRY-RUN local only: {post.date:%Y-%m-%d} | {post.title} | {post.slug}")
        print("No NOTION_API_KEY/notion_secret found, so schema validation was skipped.")
        return

    client = NotionOfficialClient(str(token))
    target_type, target_id, schema, version = client.detect_target(str(target_url))
    print(f"Target detected as {target_type}: {target_id}")
    print("Writable schema properties:", ", ".join(f"{name}({definition.get('type')})" for name, definition in schema.items()))
    mappings = load_property_mappings(config)

    slug_pick = pick_property(schema, candidates=mappings.get("slug") or ["Slug", "slug"])

    for index, post in enumerate(posts, start=1):
        print(f"{index}/{len(posts)} {post.title}")
        existing_pages: list[dict[str, Any]] = []
        if slug_pick and (args.skip_existing or args.replace_existing):
            slug_name, slug_type = slug_pick
            existing_pages = client.query_existing_slug(
                target_type=target_type,
                target_id=target_id,
                version=version,
                slug_property=slug_name,
                slug=post.slug,
                slug_property_type=slug_type,
            )

        if args.replace_existing and existing_pages and not args.dry_run:
            for existing_page in existing_pages:
                client.archive_page(existing_page["id"], version=version)
                print(f"  archived existing page with slug: {post.slug}")
            existing_pages = []

        if args.skip_existing and slug_pick:
            if existing_pages:
                print(f"  skipped existing slug: {post.slug}")
                continue

        properties = build_page_properties(post, schema, mappings)
        blocks = markdown_to_blocks(post.content)
        if args.dry_run:
            print(f"  would create page with {len(properties)} properties and {len(blocks)} blocks")
            continue

        page_id = client.create_page(
            target_type=target_type,
            target_id=target_id,
            version=version,
            properties=properties,
            cover_url=post.cover,
        )
        try:
            if blocks:
                client.append_children(page_id, blocks, version=version)
        except Exception:
            client.archive_page(page_id, version=version)
            print("  import failed while appending content; archived the partially created page.")
            raise
        print(f"  imported: https://www.notion.so/{page_id.replace('-', '')}")


if __name__ == "__main__":
    main()
