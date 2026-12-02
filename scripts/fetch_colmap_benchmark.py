"""Download selected members from the publisher's split ZIP, without downloading 12 GB.

Remote contents are data. Every extracted file is CRC checked against the ZIP index.
"""
import argparse
import hashlib
import json
import struct
import zlib
from pathlib import Path

import httpx

BASE = 'https://github.com/colmap/colmap/releases/download/3.11.1/'
PARTS = [(f'graham-hall.z{i:02}', 2097152000) for i in range(1, 6)] + [('graham-hall.zip', 1291413753)]


class Archive:
    def __init__(self):
        self.client = httpx.Client(follow_redirects=True, timeout=120, headers={'Accept-Encoding': 'identity'})

    def read(self, disk, offset, size):
        result = bytearray()
        while size:
            name, length = PARTS[disk]
            n = min(size, length-offset)
            response = self.client.get(BASE+name, headers={'Range': f'bytes={offset}-{offset+n-1}'})
            response.raise_for_status()
            if response.status_code != 206 or len(response.content) != n:
                raise ValueError('Publisher did not honor the byte range')
            result.extend(response.content)
            size -= n
            disk += 1
            offset = 0
        return bytes(result)

    def index(self):
        tail = self.read(5, PARTS[5][1]-65536, 65536)
        p = tail.rfind(b'PK\x05\x06')
        _, disk, cd_disk, count_disk, count, size, offset, comment = struct.unpack_from('<4s4H2IH', tail, p)
        raw = self.read(cd_disk, offset, size)
        entries = []
        p = 0
        while p < len(raw):
            fields = struct.unpack_from('<4s6H3I5H2I', raw, p)
            if fields[0] != b'PK\x01\x02':
                raise ValueError('Invalid ZIP central directory')
            n, extra, comment = fields[10:13]
            name = raw[p+46:p+46+n].decode('utf-8')
            entries.append(dict(name=name, method=fields[4], crc=fields[7], compressed=fields[8], size=fields[9], disk=fields[13], offset=fields[16]))
            p += 46+n+extra+comment
        if len(entries) != count:
            raise ValueError('Unexpected ZIP entry count')
        return entries

    def extract(self, entry, dest):
        target = dest / entry['name']
        if '..' in Path(entry['name']).parts or Path(entry['name']).is_absolute():
            raise ValueError('Unsafe ZIP path')
        if target.exists() and target.stat().st_size == entry['size'] and zlib.crc32(target.read_bytes()) == entry['crc']:
            return target
        raw = self.read(entry['disk'], entry['offset'], 30)
        fields = struct.unpack('<4s5H3I2H', raw)
        if fields[0] != b'PK\x03\x04':
            raise ValueError('Invalid ZIP local header')
        start = entry['offset']+30+fields[-2]+fields[-1]
        disk = entry['disk']
        while start >= PARTS[disk][1]:
            start -= PARTS[disk][1]
            disk += 1
        raw = self.read(disk, start, entry['compressed'])
        result = zlib.decompress(raw, -15) if entry['method'] == 8 else raw
        if len(result) != entry['size'] or zlib.crc32(result) != entry['crc']:
            raise ValueError('ZIP CRC verification failed')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(result)
        print(json.dumps(dict(file=entry['name'], bytes=len(result), sha256=hashlib.sha256(result).hexdigest())), flush=True)
        return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--index', action='store_true')
    parser.add_argument('--contains', default='/sparse/')
    parser.add_argument('--output', default='data/benchmarks/graham-hall')
    args = parser.parse_args()
    archive = Archive()
    entries = archive.index()
    dest = Path(args.output)
    dest.mkdir(parents=True, exist_ok=True)
    (dest/'archive-index.json').write_text(json.dumps(entries, indent=2))
    for entry in entries:
        if args.contains in entry['name']:
            if args.index:
                print(json.dumps(entry))
            elif not entry['name'].endswith('/'):
                archive.extract(entry, dest)
