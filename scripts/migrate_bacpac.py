"""Import the supported BACPAC table format into an empty PostgreSQL database."""

import argparse
import datetime
import hashlib
import os
import re
import struct
import subprocess
import xml.etree.ElementTree as ET
import zipfile


NS = "{http://schemas.microsoft.com/sqlserver/dac/Serialization/2012/02}"
TYPES = {
    "int": "integer",
    "smallint": "smallint",
    "date": "date",
    "smalldatetime": "timestamp without time zone",
    "varchar": "varchar",
    "nvarchar": "varchar",
    "char": "char",
    "nchar": "char",
}


def identifier(name):
    return '"' + name.replace('"', '""') + '"'


def schema_from_backup(archive):
    root = ET.fromstring(archive.read("model.xml"))
    model = root.find(NS + "Model")
    tables = {}
    for table in model.findall(NS + "Element"):
        if table.get("Type") != "SqlTable":
            continue
        parts = re.findall(r"\[([^]]+)\]", table.get("Name"))
        if len(parts) != 2 or parts[0] != "wiki":
            raise ValueError("Unsupported table name: " + table.get("Name"))
        if parts[1] in tables:
            raise ValueError("Duplicate table: " + parts[1])
        columns = []
        rel = table.find(NS + 'Relationship[@Name="Columns"]')
        for column in rel.findall(NS + "Entry/" + NS + "Element"):
            name = re.findall(r"\[([^]]+)\]", column.get("Name"))[-1]
            ref = column.find(".//" + NS + 'References[@ExternalSource="BuiltIns"]')
            kind = ref.get("Name").strip("[]")
            if kind not in TYPES:
                raise ValueError("Unsupported SQL Server type: " + kind)
            nullable = column.find(NS + 'Property[@Name="IsNullable"]')
            length = column.find(".//" + NS + 'Property[@Name="Length"]')
            is_max = column.find(".//" + NS + 'Property[@Name="IsMax"]')
            is_nullable = nullable is None or nullable.get("Value") != "False"
            width = (-1 if is_max is not None and is_max.get("Value") == "True"
                     else int(length.get("Value")) if length is not None else None)
            if kind in ("char", "nchar") and (is_nullable or width is None or width < 1):
                raise ValueError("Unsupported fixed-length character column: " + name)
            if kind in ("varchar", "nvarchar") and (width is None or width == 0 or width < -1):
                raise ValueError("Unsupported variable-length character column: " + name)
            columns.append((name, kind, is_nullable, width))
        tables[parts[1]] = columns
    if set(tables) != {"article", "category", "item", "language", "title"}:
        raise ValueError("Unexpected table set: " + repr(sorted(tables)))
    return tables


def read_exact(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("Truncated BCP data")
    return data


def read_value(stream, column, first=None):
    _, kind, nullable, length = column
    if kind in ("varchar", "nvarchar"):
        prefix_size = 8 if length == -1 else 2
        prefix = (first if first is not None else read_exact(stream, 1)) + read_exact(stream, prefix_size - 1)
        size = int.from_bytes(prefix, "little")
        if size == (1 << (prefix_size * 8)) - 1:
            if not nullable:
                raise ValueError("NULL in non-null column")
            return None
        if size % 2:
            raise ValueError("Invalid UTF-16 length")
        return read_exact(stream, size).decode("utf-16le")
    if kind in ("char", "nchar"):
        data = (first or b"") + read_exact(stream, length * 2 - len(first or b""))
        return data.decode("utf-16le")
    size = {"int": 4, "smallint": 2, "smalldatetime": 4, "date": 3}[kind]
    if nullable or kind == "date":
        prefix = first if first is not None else read_exact(stream, 1)
        actual = prefix[0]
        if actual == 255:
            if not nullable:
                raise ValueError("NULL in non-null column")
            return None
        if actual != size:
            raise ValueError("Unexpected length {} for {}".format(actual, kind))
        data = read_exact(stream, size)
    else:
        data = (first or b"") + read_exact(stream, size - len(first or b""))
    if kind == "int":
        return struct.unpack("<i", data)[0]
    if kind == "smallint":
        return struct.unpack("<h", data)[0]
    if kind == "date":
        return datetime.date(1, 1, 1) + datetime.timedelta(days=int.from_bytes(data, "little"))
    days, minutes = struct.unpack("<HH", data)
    return datetime.datetime(1900, 1, 1) + datetime.timedelta(days=days, minutes=minutes)


def rows(archive, table, columns):
    names = sorted(name for name in archive.namelist()
                   if name.startswith("Data/wiki." + table + "/") and name.endswith(".BCP"))
    if not names:
        raise ValueError("No BCP data for " + table)
    for name in names:
        with archive.open(name) as stream:
            row_number = 0
            while True:
                first = stream.read(1)
                if not first:
                    break
                row_number += 1
                try:
                    row = [read_value(stream, columns[0], first)]
                    row.extend(read_value(stream, col) for col in columns[1:])
                except (ValueError, UnicodeError, OverflowError) as exc:
                    raise ValueError("{} row {}: {}".format(name, row_number, exc)) from exc
                yield row


def copy_line(row):
    def field(value):
        if value is None:
            return r"\N"
        value = str(value)
        if "\0" in value:
            raise ValueError("PostgreSQL text cannot contain NUL")
        return (value.replace("\\", "\\\\").replace("\t", "\\t")
                .replace("\n", "\\n").replace("\r", "\\r")
                .replace("\b", "\\b").replace("\f", "\\f").replace("\v", "\\v"))
    return ("\t".join(field(value) for value in row) + "\n").encode("utf-8")


class Digest:
    def __init__(self):
        self.count = 0
        self.sum = 0
        self.xor = 0

    def add(self, data):
        value = int.from_bytes(hashlib.sha256(data).digest(), "big")
        self.count += 1
        self.sum = (self.sum + value) % (1 << 256)
        self.xor ^= value

    def result(self):
        return self.count, self.sum, self.xor


def create_table_sql(name, columns):
    fields = []
    for col, kind, nullable, length in columns:
        typ = TYPES[kind]
        if kind in ("char", "nchar", "varchar", "nvarchar") and length != -1:
            typ += "({})".format(length)
        fields.append("{} {}{}".format(identifier(col), typ, "" if nullable else " NOT NULL"))
    return "CREATE TABLE wiki.{} ({});\n".format(identifier(name), ", ".join(fields))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--load", action="store_true", help="Load into an empty database from libpq environment")
    mode.add_argument("--verify", action="store_true", help="Compare existing PostgreSQL rows with the backup")
    parser.add_argument("--psql", default="psql")
    args = parser.parse_args()
    psql_env = os.environ.copy()
    psql_env['PGCLIENTENCODING'] = 'UTF8'
    with zipfile.ZipFile(args.backup) as archive:
        tables = schema_from_backup(archive)
        process = None
        if args.load:
            process = subprocess.Popen([args.psql, "-X", "-w", "-v", "ON_ERROR_STOP=1"],
                                       stdin=subprocess.PIPE, env=psql_env)
        digests = {}
        try:
            if process:
                process.stdin.write(b"BEGIN;\nCREATE SCHEMA wiki;\n")
                for name, columns in tables.items():
                    process.stdin.write(create_table_sql(name, columns).encode())
            for name, columns in tables.items():
                digest = Digest()
                if process:
                    process.stdin.write(("\\copy wiki.{} FROM STDIN\n".format(identifier(name))).encode())
                for row in rows(archive, name, columns):
                    line = copy_line(row)
                    digest.add(line)
                    if process:
                        process.stdin.write(line)
                if process:
                    process.stdin.write(b"\\.\n")
                digests[name] = digest.result()
                print("{}: {} rows".format(name, digest.count), flush=True)
            if process:
                process.stdin.write(b"""
ALTER TABLE wiki.item ADD PRIMARY KEY (id);
ALTER TABLE wiki.article ADD PRIMARY KEY (item, language);
ALTER TABLE wiki.category ADD PRIMARY KEY (item);
ALTER TABLE wiki.language ADD UNIQUE (code);
ALTER TABLE wiki.title ADD PRIMARY KEY (wikidata);
ALTER TABLE wiki.item ADD FOREIGN KEY (hypernym) REFERENCES wiki.item(id);
ALTER TABLE wiki.category ADD FOREIGN KEY (hypernym) REFERENCES wiki.category(item);
CREATE INDEX article_language_soundexo_idx ON wiki.article (language, soundexo);
CREATE INDEX article_language_soundexr_idx ON wiki.article (language, soundexr);
CREATE INDEX item_lang_count_idx ON wiki.item (lang_count);
CREATE INDEX item_hypernym_idx ON wiki.item (hypernym, id);
COMMIT;
ANALYZE wiki.item;
ANALYZE wiki.article;
ANALYZE wiki.language;
ANALYZE wiki.category;
""")
                process.stdin.close()
                if process.wait():
                    raise RuntimeError("psql failed; migration transaction did not complete")
        except BaseException:
            if process and process.poll() is None:
                process.stdin.close()
                process.wait()
            raise
        if args.load or args.verify:
            for name, expected in digests.items():
                check = subprocess.Popen(
                    [args.psql, "-X", "-q", "-w", "-v", "ON_ERROR_STOP=1", "-c",
                     "SET datestyle TO 'ISO, YMD'; COPY wiki.{} TO STDOUT".format(identifier(name))],
                    stdout=subprocess.PIPE, env=psql_env,
                )
                actual = Digest()
                for line in check.stdout:
                    actual.add(line)
                check.stdout.close()
                if check.wait() or actual.result() != expected:
                    raise RuntimeError("Full-row verification failed for " + name)
                print("{}: full-row digest verified".format(name), flush=True)


if __name__ == "__main__":
    main()
