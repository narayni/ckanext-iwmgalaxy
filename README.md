# ckanext-iwmgalaxy

CKAN 2.11 extension that integrates Galaxy bioinformatics platform with CKAN.
Adds an Electrospinning experiment dataset type (DCAT-AP mapped) and per-organisation
Galaxy import/export functionality.

## Features

- **Electrospinning dataset schema** — custom CKAN dataset type with DCAT-AP field mapping,
  covering material, device, environment, process, observation, and data-log metadata
- **Export to Galaxy** — sends CKAN resource URLs into a new Galaxy history via the fetch API
- **Import from Galaxy** — pulls datasets from a Galaxy history as new CKAN resources
- **Per-user Galaxy API key** — stored in CKAN `plugin_extras`, managed via `/galaxy/apikey`
- **Organisation-scoped** — Galaxy features only appear for orgs listed in `org_names` config

## Requirements

- CKAN 2.11+
- [ckanext-scheming](https://github.com/ckan/ckanext-scheming) — required for the electrospinning schema:
  ```bash
  pip install ckanext-scheming
  ```
- Python package `requests`

## Installation

### Option A — pip install from GitHub

```bash
pip install git+https://github.com/narayni/ckanext-iwmgalaxy.git
```

### Option B — Docker (recommended for ckan-docker setups)

1. Add to your `Dockerfile` (before `USER ckan`):

```dockerfile
RUN pip3 install --no-cache-dir \
    git+https://github.com/narayni/ckanext-iwmgalaxy.git
```

Or copy the source and install locally (useful for development):

```dockerfile
COPY src/ckanext-iwmgalaxy /tmp/ckanext-iwmgalaxy
RUN pip3 install --no-cache-dir /tmp/ckanext-iwmgalaxy && rm -rf /tmp/ckanext-iwmgalaxy
```

2. Rebuild the image:

```bash
docker compose build ckan
docker compose up -d --force-recreate ckan
```

## Configuration

### .env file — required additions

```env
# ── Galaxy plugin ──────────────────────────────────────────────────────────────
# Comma-separated list of CKAN organisation names that get Galaxy features
CKANINI__CKANEXT__IWMGALAXY__ORG_NAMES=my-galaxy-org

# URL of the Galaxy instance your users will connect to
CKANINI__CKANEXT__IWMGALAXY__GALAXY_URL=https://usegalaxy.eu

# Fallback/system-level Galaxy API key (users set their own via /galaxy/apikey)
CKANINI__CKANEXT__IWMGALAXY__GALAXY_API_KEY=changeme

# Set to false if Galaxy uses a self-signed certificate
CKANINI__CKANEXT__IWMGALAXY__SSL_VERIFY=true

# ── Scheming — add electrospinning schema ─────────────────────────────────────
CKANINI__SCHEMING__DATASET_SCHEMAS="ckanext.iwmgalaxy:schemas/electrospinning.yaml"
# If you already have other schemas, append:
# CKANINI__SCHEMING__DATASET_SCHEMAS="ckanext.dcat.schemas:dcat_ap_full.yaml ckanext.iwmgalaxy:schemas/electrospinning.yaml"

CKANINI__SCHEMING__PRESETS="ckanext.scheming:presets.json"
# If you use DCAT presets too:
# CKANINI__SCHEMING__PRESETS="ckanext.scheming:presets.json ckanext.dcat.schemas:presets.yaml"

# ── Plugins — add iwmgalaxy ───────────────────────────────────────────────────
# Append iwmgalaxy to your existing CKAN__PLUGINS value
CKAN__PLUGINS="... scheming_datasets iwmgalaxy"
```

### Configuration keys reference

| Key | Description | Default |
|-----|-------------|---------|
| `ckanext.iwmgalaxy.org_names` | Comma-separated org names that activate Galaxy features | _(empty — disabled everywhere)_ |
| `ckanext.iwmgalaxy.galaxy_url` | URL of your Galaxy instance | _(empty)_ |
| `ckanext.iwmgalaxy.galaxy_api_key` | System-level fallback API key | _(empty)_ |
| `ckanext.iwmgalaxy.ssl_verify` | Verify Galaxy TLS certificate | `true` |

## Usage

### Electrospinning datasets

1. Open an organisation page that matches an `org_names` entry.
2. Click **Add Electrospinning** — fills out the full experiment metadata form.
3. Upload or link data files as resources.

### Galaxy API key setup (per user)

Each user who wants to export/import must save their personal Galaxy API key:

1. Log in to Galaxy, go to **User → Preferences → Manage API Key**.
2. In CKAN, go to `/galaxy/apikey` and paste the key.

### Export CKAN dataset to Galaxy

On any dataset page belonging to a Galaxy-enabled org, the right sidebar shows a **Galaxy** panel (visible to org admins and editors):

- Click **Export to Galaxy** — creates a new Galaxy history and fetches all resource URLs into it.
- After export, an **Open in Galaxy** link appears on the dataset page.

### Import from Galaxy

In the same Galaxy panel:

1. Paste a Galaxy history ID into the field.
2. Click **Import from Galaxy** — creates one CKAN resource per dataset in that history.

## Troubleshooting

**Galaxy panel not visible on dataset page**
- Check `CKANINI__CKANEXT__IWMGALAXY__ORG_NAMES` is set and matches the exact CKAN organisation name (not title).
- No error is shown if `org_names` is empty — features are silently disabled.

**Export fails with SSL error**
- Set `CKANINI__CKANEXT__IWMGALAXY__SSL_VERIFY=false` if Galaxy uses a self-signed certificate.

**"No Galaxy API key set" error**
- Each user must visit `/galaxy/apikey` and save their personal Galaxy API key before exporting.

**Private dataset export fails**
- User must also save a CKAN API token at `/galaxy/apikey` — required for CKAN to fetch private resource URLs server-side before uploading to Galaxy.

## Development / contributing

```bash
git clone https://github.com/narayni/ckanext-iwmgalaxy.git
cd ckanext-iwmgalaxy
pip install -e .
```

Plugin entry point: `ckanext.iwmgalaxy.plugin:IwmGalaxyPlugin`

Source layout:

```
ckanext/iwmgalaxy/
  plugin.py          # IConfigurer, IBlueprint, ITemplateHelpers
  helpers.py         # Galaxy org check, API key read/write, permission check
  galaxy.py          # GalaxySession — wraps Galaxy REST API
  views.py           # Flask blueprint: /galaxy/apikey, export, import, histories
  schemas/
    electrospinning.yaml   # ckanext-scheming dataset type
  templates/
    organization/read.html # "Add Electrospinning" button on org page
    package/read_base.html # Galaxy export/import sidebar on dataset page
    user/galaxy_apikey.html# API key management page
```

## License

MIT
