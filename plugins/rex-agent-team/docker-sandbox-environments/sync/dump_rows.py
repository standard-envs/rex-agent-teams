"""A lane's rows out of its saved board.sql (pg_dump's plain text), as lane.sql prints them: table, key, row. For mac.sql.

The dump comes from the lane, so it is read as text here and never run: psql would obey a `\\!` in it.
"""

import json
import re
import sys

# The key of each table's rows, as lane.sql makes it.
KEYS = {"runs": ("id",), "seats": ("team", "tab"), "notes": ("team", "key"), "sessions": ("team", "seat", "session_id"),
        "grades": ("team", "ticket")} | dict.fromkeys(["events", "ledger", "messages", "logbook", "comments"], ("n",))  # fmt: skip
# All that COPY TO escapes: it reads octal and hex escapes, and never writes one.
ESCAPED = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}


def value(text: str, kind: str) -> object:
    """One field of a COPY line, as to_jsonb gives it."""
    if text == r"\N":
        return None
    text = re.sub(r"\\(.)", lambda m: ESCAPED.get(m[1], m[1]), text)
    if kind.startswith(("json", "integer", "bigint", "smallint", "numeric", "double", "real")):
        return json.loads(text)
    if kind.startswith("boolean"):
        return text == "t"
    if kind.startswith("timestamp"):
        return re.sub(r"([+-]\d\d)$", r"\1:00", text.replace(" ", "T"))
    return text


def rows(dump):
    """(table, key, row) of each row the dump holds of a table the Mac keeps."""
    kinds, table, names = {}, None, []
    for line in dump:
        line = line.rstrip("\n")
        if names:
            if line == r"\.":
                names = []
            elif table in KEYS:
                row = {n: value(v, kinds[table][n]) for n, v in zip(names, line.split("\t"), strict=True)}
                yield table, "/".join(str(row[k]) for k in KEYS[table]), row
        elif m := re.match(r"CREATE TABLE public\.(\w+) \($", line):
            table = m[1]
            kinds[table] = {}
        elif m := re.match(r"COPY public\.(\w+) \((.*)\) FROM stdin;$", line):
            table, names = m[1], [n.strip('"') for n in m[2].split(", ")]
        elif table and (m := re.match(r'    "?(\w+)"? (.+?),?$', line)):
            kinds[table][m[1]] = m[2]


def main() -> None:
    with open(sys.argv[1], encoding="utf-8", newline="\n") as dump:
        for table, key, row in rows(dump):
            fields = (table, key, json.dumps(row, ensure_ascii=False))
            print(*(f.replace("\\", r"\\").replace("\t", r"\t").replace("\n", r"\n").replace("\r", r"\r") for f in fields), sep="\t")
    print("end", 0, "{}", sep="\t")


if __name__ == "__main__":
    main()
