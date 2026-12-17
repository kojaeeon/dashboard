"""Import receipt metadata from the local PicoLink spool without running scripts."""
import json
import os
from pathlib import Path
import re
import stat

ID = re.compile(r'sig-[0-9]{1,20}-[0-9]{1,20}\Z')
KIND = re.compile(r'[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*\Z')
MAX_RECEIPT = 1024
MAX_FILES = 10_000


def _not_reparse(info):
    return not (stat.S_ISLNK(info.st_mode) or
                getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400))


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate receipt key')
        result[key] = value
    return result


class ReceiptImporter:
    def __init__(self, store, directory=None):
        self.store = store
        appdata = os.environ.get('LOCALAPPDATA') if os.name == 'nt' else None
        self.directory = (Path(directory) if directory is not None else
                          Path(appdata) / 'PicoLink' / 'script-signals' if appdata else None)
        self.seen = set()

    def poll(self):
        folder = self.directory
        if folder is None:
            return 0
        added = 0
        try:
            info = folder.lstat()
            if not stat.S_ISDIR(info.st_mode) or not _not_reparse(info):
                return 0
            with os.scandir(folder) as files:
                for i, entry in enumerate(files):
                    if i >= MAX_FILES:
                        break
                    ident, suffix = os.path.splitext(entry.name)
                    if suffix != '.json' or ident in self.seen or not ID.fullmatch(ident):
                        continue
                    try:
                        meta = entry.stat(follow_symlinks=False)
                        if (not stat.S_ISREG(meta.st_mode) or not _not_reparse(meta)
                                or not 1 <= meta.st_size <= MAX_RECEIPT):
                            continue
                        with open(entry.path, 'rb') as stream:
                            chunk = stream.read(MAX_RECEIPT + 1)
                        if len(chunk) > MAX_RECEIPT:
                            continue
                        data = json.loads(chunk.decode('utf-8'), object_pairs_hook=_pairs)
                        if not isinstance(data, dict) or set(data) != {'id', 'kind'} or data['id'] != ident:
                            continue
                        key = data['kind']
                        if not isinstance(key, str) or not 1 <= len(key) <= 48 or not KIND.fullmatch(key):
                            continue
                    except (OSError, ValueError, RecursionError):
                        continue
                    self.store.enqueue('picolink', key, ident)
                    self.seen.add(ident)
                    added += 1
        except OSError:
            return added
        return added
