#!/usr/bin/env python3
"""
iOS Backup Extractor - Extract photos and videos from unencrypted iOS backups
"""

import argparse
import os
import sys
import sqlite3
import shutil
import plistlib
import re
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Dict, Set

__version__ = "1.0.0"

# Platform-specific backup locations
BACKUP_PATHS = {
    "darwin": [
        "~/Library/Application Support/MobileSync/Backup/"
    ],
    "win32": [
        "~/Apple/MobileSync/Backup/",
        "~/AppData/Roaming/Apple Computer/MobileSync/Backup/"
    ],
    "linux": [
        "~/.config/apple/MobileSync/Backup/"
    ]
}

PHOTO_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.gif', '.webp', '.tiff', '.bmp'}
VIDEO_EXTENSIONS = {'.mov', '.mp4', '.m4v', '.3gp', '.avi', '.mkv'}
ALL_EXTENSIONS = PHOTO_EXTENSIONS | VIDEO_EXTENSIONS

JUNK_PATTERNS = [
    r'_cvt_t\d+',       # video frame thumbnails
    r'_poster',         # video posters
    r'_thumb',          # thumbnails
    r'^\d+_\d+\.JPG$',  # numbered frames
    r'_preview',        # preview images
]


class Colors:
    """ANSI color codes for terminal output"""
    RED = '\033[91m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    BOLD = '\033[1m'
    END = '\033[0m'

    @classmethod
    def disable(cls):
        cls.RED = cls.GREEN = cls.YELLOW = cls.BLUE = cls.CYAN = cls.BOLD = cls.END = ''


def print_error(msg: str):
    print(f"{Colors.RED}Error:{Colors.END} {msg}", file=sys.stderr)


def print_success(msg: str):
    print(f"{Colors.GREEN}✓{Colors.END} {msg}")


def print_info(msg: str):
    print(f"{Colors.CYAN}ℹ{Colors.END} {msg}")


def print_warning(msg: str):
    print(f"{Colors.YELLOW}⚠{Colors.END} {msg}")


def get_backup_paths() -> List[Path]:
    """Get platform-specific backup paths"""
    platform = sys.platform
    if platform.startswith('linux'):
        platform = 'linux'

    paths = BACKUP_PATHS.get(platform, BACKUP_PATHS['darwin'])
    return [Path(p).expanduser() for p in paths]


def find_backups() -> List[Path]:
    """Find all iOS backups on the system"""
    backups = []

    for backup_dir in get_backup_paths():
        if backup_dir.exists():
            for item in backup_dir.iterdir():
                if item.is_dir():
                    manifest = item / "Manifest.db"
                    if manifest.exists():
                        backups.append(item)

    return sorted(backups, key=lambda x: x.stat().st_mtime, reverse=True)


def get_backup_info(backup_path: Path) -> Dict:
    """Get detailed info about a backup"""
    info = {
        'path': backup_path,
        'name': 'Unknown',
        'date': None,
        'ios_version': 'Unknown',
        'encrypted': False,
        'size': 0,
        'udid': backup_path.name
    }

    # Parse Info.plist
    info_plist = backup_path / "Info.plist"
    if info_plist.exists():
        try:
            with open(info_plist, 'rb') as f:
                plist = plistlib.load(f)
                info['name'] = plist.get('Device Name', 'Unknown')
                info['date'] = plist.get('Last Backup Date')
                info['ios_version'] = plist.get('Product Version', 'Unknown')
                info['product_type'] = plist.get('Product Type', 'Unknown')
                info['serial'] = plist.get('Serial Number', 'Unknown')
        except Exception:
            pass

    # Check encryption status
    manifest_plist = backup_path / "Manifest.plist"
    if manifest_plist.exists():
        try:
            with open(manifest_plist, 'rb') as f:
                manifest = plistlib.load(f)
                info['encrypted'] = manifest.get('IsEncrypted', False)
        except Exception:
            pass

    # Calculate size
    try:
        total_size = sum(f.stat().st_size for f in backup_path.rglob('*') if f.is_file())
        info['size'] = total_size
    except Exception:
        pass

    return info


def format_size(size: int) -> str:
    """Format bytes to human readable"""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size < 1024:
            return f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}PB"


def count_media_files(backup_path: Path) -> Dict[str, int]:
    """Count photos and videos in backup"""
    manifest_db = backup_path / "Manifest.db"
    if not manifest_db.exists():
        return {'photos': 0, 'videos': 0}

    conn = sqlite3.connect(manifest_db)
    cursor = conn.cursor()

    query = """
        SELECT relativePath FROM Files
        WHERE (domain LIKE '%CameraRoll%' OR domain LIKE '%Media%' OR relativePath LIKE '%DCIM%')
        AND flags = 1
    """

    cursor.execute(query)

    photos = 0
    videos = 0

    for (rel_path,) in cursor.fetchall():
        if not rel_path:
            continue
        ext = Path(rel_path).suffix.lower()
        if ext in PHOTO_EXTENSIONS:
            photos += 1
        elif ext in VIDEO_EXTENSIONS:
            videos += 1

    conn.close()
    return {'photos': photos, 'videos': videos}


def is_junk_file(filename: str, size: int) -> bool:
    """Check if file is likely junk (thumbnail, video frame, etc.)"""
    for pattern in JUNK_PATTERNS:
        if re.search(pattern, filename, re.IGNORECASE):
            return True

    # Very small files (except PNG which could be screenshots)
    if size < 30000 and not filename.lower().endswith('.png'):
        return True

    return False


def extract_media(
    backup_path: Path,
    output_dir: Path,
    media_type: str = 'all',
    batch_size: Optional[int] = None,
    batch_number: int = 1,
    filter_junk: bool = True,
    organize_by_date: bool = True,
    dry_run: bool = False
) -> Dict:
    """Extract media files from backup"""

    manifest_db = backup_path / "Manifest.db"
    if not manifest_db.exists():
        print_error(f"Manifest.db not found in {backup_path}")
        return {'extracted': 0, 'skipped': 0, 'junk': 0}

    # Check encryption
    info = get_backup_info(backup_path)
    if info['encrypted']:
        print_error("Backup is encrypted. Cannot extract without password.")
        print_info("To create unencrypted backup: iTunes/Finder → uncheck 'Encrypt local backup'")
        return {'extracted': 0, 'skipped': 0, 'junk': 0}

    # Determine which extensions to use
    if media_type == 'photos':
        extensions = PHOTO_EXTENSIONS
    elif media_type == 'videos':
        extensions = VIDEO_EXTENSIONS
    else:
        extensions = ALL_EXTENSIONS

    conn = sqlite3.connect(manifest_db)
    cursor = conn.cursor()

    query = """
        SELECT fileID, domain, relativePath FROM Files
        WHERE (domain LIKE '%CameraRoll%' OR domain LIKE '%Media%' OR relativePath LIKE '%DCIM%')
        AND flags = 1
    """

    cursor.execute(query)
    all_files = cursor.fetchall()
    conn.close()

    # Filter files
    files_to_extract = []
    for file_id, domain, rel_path in all_files:
        if not rel_path:
            continue

        ext = Path(rel_path).suffix.lower()
        if ext not in extensions:
            continue

        source = backup_path / file_id[:2] / file_id
        if not source.exists():
            continue

        files_to_extract.append((file_id, rel_path, source))

    # Apply batch if specified
    total_files = len(files_to_extract)
    if batch_size:
        start_idx = (batch_number - 1) * batch_size
        end_idx = start_idx + batch_size
        files_to_extract = files_to_extract[start_idx:end_idx]
        total_batches = (total_files + batch_size - 1) // batch_size
        print_info(f"Batch {batch_number}/{total_batches} ({len(files_to_extract)} files)")

    if dry_run:
        print_info(f"[DRY RUN] Would extract {len(files_to_extract)} files")
        return {'extracted': len(files_to_extract), 'skipped': 0, 'junk': 0}

    output_dir.mkdir(parents=True, exist_ok=True)

    extracted = 0
    skipped = 0
    junk = 0

    for file_id, rel_path, source in files_to_extract:
        original_name = Path(rel_path).name
        size = source.stat().st_size

        # Filter junk
        if filter_junk and is_junk_file(original_name, size):
            junk += 1
            continue

        # Determine destination
        if organize_by_date:
            try:
                mtime = source.stat().st_mtime
                date = datetime.fromtimestamp(mtime)
                date_folder = date.strftime("%Y-%m")
                dest_dir = output_dir / date_folder
            except Exception:
                dest_dir = output_dir / "Unknown"
        else:
            dest_dir = output_dir

        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / original_name

        # Handle duplicates
        counter = 1
        while dest.exists():
            stem = Path(original_name).stem
            suffix = Path(original_name).suffix
            dest = dest_dir / f"{stem}_{counter}{suffix}"
            counter += 1

        try:
            shutil.copy2(source, dest)
            extracted += 1

            if extracted % 100 == 0:
                print(f"  Extracted {extracted} files...")
        except OSError as e:
            if e.errno == 28:  # No space left
                print_error(f"Disk full after {extracted} files")
                break
            skipped += 1

    return {'extracted': extracted, 'skipped': skipped, 'junk': junk}


def cmd_list(args):
    """List available backups"""
    backups = find_backups()

    if not backups:
        print_warning("No iOS backups found")
        print_info("Default locations checked:")
        for path in get_backup_paths():
            print(f"  {path}")
        return 1

    print(f"\n{Colors.BOLD}Found {len(backups)} backup(s):{Colors.END}\n")

    for i, backup in enumerate(backups, 1):
        info = get_backup_info(backup)
        media = count_media_files(backup)

        status = f"{Colors.RED}🔒 Encrypted{Colors.END}" if info['encrypted'] else f"{Colors.GREEN}✓ Unencrypted{Colors.END}"
        date_str = info['date'].strftime("%Y-%m-%d %H:%M") if info['date'] else "Unknown"

        print(f"  {Colors.BOLD}[{i}]{Colors.END} {info['name']}")
        print(f"      iOS {info['ios_version']} | {date_str}")
        print(f"      {status} | {format_size(info['size'])}")
        print(f"      📷 {media['photos']} photos | 🎬 {media['videos']} videos")
        print(f"      {Colors.CYAN}{backup}{Colors.END}")
        print()

    return 0


def cmd_info(args):
    """Show detailed backup info"""
    backups = find_backups()

    if args.backup:
        backup_path = Path(args.backup).expanduser()
        if not backup_path.exists():
            print_error(f"Backup not found: {backup_path}")
            return 1
    else:
        if not backups:
            print_error("No backups found")
            return 1
        backup_path = backups[0]
        print_info(f"Using most recent backup: {backup_path.name}")

    info = get_backup_info(backup_path)
    media = count_media_files(backup_path)

    print(f"\n{Colors.BOLD}Backup Information{Colors.END}")
    print(f"{'─' * 40}")
    print(f"Device:      {info['name']}")
    print(f"iOS:         {info['ios_version']}")
    print(f"Date:        {info['date'].strftime('%Y-%m-%d %H:%M:%S') if info['date'] else 'Unknown'}")
    print(f"Encrypted:   {'Yes' if info['encrypted'] else 'No'}")
    print(f"Size:        {format_size(info['size'])}")
    print(f"UDID:        {info['udid']}")
    print(f"{'─' * 40}")
    print(f"Photos:      {media['photos']}")
    print(f"Videos:      {media['videos']}")
    print(f"Total:       {media['photos'] + media['videos']}")
    print()

    return 0


def cmd_extract(args):
    """Extract media from backup"""
    backups = find_backups()

    if args.backup:
        backup_path = Path(args.backup).expanduser()
        if not backup_path.exists():
            print_error(f"Backup not found: {backup_path}")
            return 1
    else:
        if not backups:
            print_error("No backups found")
            return 1
        backup_path = backups[0]
        print_info(f"Using most recent backup")

    # Check encryption
    info = get_backup_info(backup_path)
    if info['encrypted']:
        print_error("Backup is encrypted")
        return 1

    # Determine output directory
    if args.output:
        output_dir = Path(args.output).expanduser()
    else:
        media_type = args.type.capitalize()
        output_dir = Path.home() / "Desktop" / f"iOS_{media_type}_Extracted"

    print(f"\n{Colors.BOLD}Extracting {args.type}{Colors.END}")
    print(f"From:   {backup_path}")
    print(f"To:     {output_dir}")
    print(f"Filter: {'On' if not args.no_filter else 'Off'}")
    if args.batch_size:
        print(f"Batch:  {args.batch_size} files (batch #{args.batch})")
    print()

    result = extract_media(
        backup_path=backup_path,
        output_dir=output_dir,
        media_type=args.type,
        batch_size=args.batch_size,
        batch_number=args.batch,
        filter_junk=not args.no_filter,
        organize_by_date=not args.flat,
        dry_run=args.dry_run
    )

    print()
    print_success(f"Extracted: {result['extracted']} files")
    if result['junk']:
        print_info(f"Filtered:  {result['junk']} junk files")
    if result['skipped']:
        print_warning(f"Skipped:   {result['skipped']} files")
    print(f"Location:  {output_dir}")

    return 0


def main():
    parser = argparse.ArgumentParser(
        prog='ios-backup-extractor',
        description='Extract photos and videos from iOS backups',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s list                          List all backups
  %(prog)s info                          Show backup details
  %(prog)s extract photos                Extract all photos
  %(prog)s extract videos --batch-size 100   Extract videos in batches
  %(prog)s extract all --no-filter       Extract everything including thumbnails
        """
    )

    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    parser.add_argument('--no-color', action='store_true', help='Disable colored output')

    subparsers = parser.add_subparsers(dest='command', help='Commands')

    # List command
    list_parser = subparsers.add_parser('list', help='List available backups')
    list_parser.set_defaults(func=cmd_list)

    # Info command
    info_parser = subparsers.add_parser('info', help='Show backup information')
    info_parser.add_argument('--backup', '-b', help='Path to backup (default: most recent)')
    info_parser.set_defaults(func=cmd_info)

    # Extract command
    extract_parser = subparsers.add_parser('extract', help='Extract media files')
    extract_parser.add_argument('type', choices=['photos', 'videos', 'all'], help='Type of media to extract')
    extract_parser.add_argument('--backup', '-b', help='Path to backup (default: most recent)')
    extract_parser.add_argument('--output', '-o', help='Output directory')
    extract_parser.add_argument('--batch-size', type=int, help='Extract in batches of N files')
    extract_parser.add_argument('--batch', type=int, default=1, help='Batch number to extract (default: 1)')
    extract_parser.add_argument('--no-filter', action='store_true', help='Don\'t filter junk files')
    extract_parser.add_argument('--flat', action='store_true', help='Don\'t organize by date')
    extract_parser.add_argument('--dry-run', action='store_true', help='Show what would be extracted')
    extract_parser.set_defaults(func=cmd_extract)

    args = parser.parse_args()

    if args.no_color:
        Colors.disable()

    if not args.command:
        parser.print_help()
        return 1

    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
