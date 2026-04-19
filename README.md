# hexo2non

Import Hexo Markdown posts into a Notion database using the official Notion Integration API.

`hexo2non` is a safer replacement for old `token_v2`-based importers such as `hexo2notionnext`.
It does not use Notion private APIs, browser cookies, or `notion-py`.

## Features

- Uses the official Notion API with an internal integration token.
- Reads Hexo `_posts/*.md` files and YAML front matter.
- Writes NotionNext-style properties such as `title`, `slug`, `date`, `tags`, `category`, `summary`, `type`, and `status`.
- Supports legacy config keys from `hexo2notionnext`, including `database_url`, `hexo_post_path`, and the misspelled `sulg_format`.
- Automatically uses `_posts` if the old config says `_post` but only `_posts` exists.
- Supports `--dry-run`, `--limit`, `--start-at`, `--skip-existing`, and `--replace-existing`.
- Retries transient SSL, network, rate-limit, and Notion server errors.
- Safely downgrades unsupported code fence languages to Notion's `plain text`.

## Installation

Recommended: create a local virtual environment named `.venv` inside the cloned repository, then install dependencies into it.

```powershell
git clone git@github.com:WhyLIM/hexo2non.git
cd hexo2non

# This command creates the local .venv folder.
python -m venv .venv

# Activate the virtual environment in PowerShell.
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

If PowerShell blocks activation scripts, run this once in the same terminal and activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Alternatively, install the dependencies into your current Python environment without creating `.venv`:

```powershell
pip install -r requirements.txt
```

## Create a Notion integration

1. Open https://www.notion.so/my-integrations.
2. Create an internal integration.
3. Copy the integration secret. It starts with `ntn_`.
4. Open your target Notion database or NotionNext database.
5. Share the database/page with the integration.

## Configuration

Copy the example config:

```powershell
Copy-Item .\config.example.yaml .\config.yaml
```

Edit `config.yaml`:

```yaml
target_url: "https://www.notion.so/your-workspace/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx?v=..."
hexo_post_path: "D:/path/to/your/hexo/source/_posts"
slug_format: ":year-:day-:month-:name"
```

Recommended token setup:

```powershell
$env:NOTION_API_KEY="ntn_xxx"
```

Alternatively, add the token to `config.yaml`:

```yaml
notion_secret: "ntn_xxx"
```

Do not commit `config.yaml`; it is ignored by `.gitignore`.

## Dry run

Parse local Hexo posts without writing to Notion:

```powershell
python .\import_hexo_official.py -c .\config.yaml --dry-run --limit 5
```

If `NOTION_API_KEY` is set, dry run also validates the Notion target schema.

## Import posts

Import a small batch first:

```powershell
python .\import_hexo_official.py -c .\config.yaml --limit 3 --skip-existing
```

Import all posts:

```powershell
python .\import_hexo_official.py -c .\config.yaml --skip-existing
```

Resume after a failed partial import:

```powershell
python .\import_hexo_official.py -c .\config.yaml --start-at 9 --limit 1 --replace-existing
python .\import_hexo_official.py -c .\config.yaml --start-at 10 --skip-existing
```

## Notion property mapping

The importer auto-detects common NotionNext properties:

- `title`
- `type`
- `status`
- `summary`
- `slug`
- `category`
- `tags`
- `date`
- `cover`

If your database uses different property names, copy the `property_mappings` block from `config.example.yaml` into `config.yaml` and edit it.

## Markdown support

The Markdown importer is intentionally conservative. It supports:

- headings
- paragraphs
- block quotes
- bulleted and numbered lists
- fenced code blocks
- dividers
- remote images using `http://` or `https://`

Local relative images are not uploaded automatically. They are inserted as a note in the imported page.

## Why not token_v2?

Old importers relied on the private Notion web API and a browser cookie named `token_v2`.
That approach breaks whenever Notion changes internal response fields, and it exposes a powerful browser session token.

This project uses the official API instead, which is more stable and safer for a GitHub repository.

## Acknowledgements

Thanks to the [`hexo2notionnext`](https://github.com/zhangweidev/hexo2notionnext) project for the original Hexo-to-NotionNext import workflow and configuration conventions that inspired this official-API rewrite.
