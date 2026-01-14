# iOS Backup Extractor

Extract photos and videos from unencrypted iOS backups. Free alternative to paid tools like iMazing.

## Features

- **List backups** - Find all iOS backups on your system
- **Extract photos** - JPG, HEIC, PNG, etc.
- **Extract videos** - MOV, MP4, M4V, etc.
- **Smart filtering** - Automatically filters video thumbnails and junk
- **Batch extraction** - Extract in chunks for large backups
- **Cross-platform** - macOS, Windows, Linux

## Installation

```bash
pip install ios-backup-extractor
```

Or run directly:

```bash
python ios_backup_extractor.py
```

## Usage

### List available backups

```bash
ios-backup-extractor list
```

### Show backup info

```bash
ios-backup-extractor info
ios-backup-extractor info --backup /path/to/backup
```

### Extract photos

```bash
ios-backup-extractor extract photos
ios-backup-extractor extract photos --output ~/MyPhotos
```

### Extract videos

```bash
ios-backup-extractor extract videos
ios-backup-extractor extract videos --batch-size 100 --batch 1
```

### Extract everything

```bash
ios-backup-extractor extract all
```

## Options

| Option | Description |
|--------|-------------|
| `--backup`, `-b` | Path to backup (default: most recent) |
| `--output`, `-o` | Output directory |
| `--batch-size` | Extract N files at a time |
| `--batch` | Which batch to extract (default: 1) |
| `--no-filter` | Include thumbnails and junk files |
| `--flat` | Don't organize by date |
| `--dry-run` | Preview without extracting |
| `--no-color` | Disable colored output |

## Requirements

- Python 3.8+
- **Unencrypted backup** (encrypted backups not supported)

To create an unencrypted backup:
1. Connect iPhone to Mac/PC
2. Open Finder (Mac) or iTunes (Windows)
3. Uncheck "Encrypt local backup"
4. Click "Back Up Now"

## Backup Locations

| Platform | Path |
|----------|------|
| macOS | `~/Library/Application Support/MobileSync/Backup/` |
| Windows | `%APPDATA%\Apple Computer\MobileSync\Backup\` |
| Linux | `~/.config/apple/MobileSync/Backup/` |

## License

MIT
