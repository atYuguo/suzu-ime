"""Derive the private, full-pinyin search dictionary from Wanxiang's public tables."""
import argparse
import os
from pathlib import Path
import re
import tempfile

TONES = str.maketrans({
    ch: vowel
    for vowel, variants in zip("aeiouv", ("āáǎà", "ēéěè", "īíǐì", "ōóǒò", "ūúǔù", "üǖǘǚǜ"))
    for ch in variants
})
HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]{1,8}")
PINYIN = re.compile(r"[a-z]{1,6}(?: [a-z]{1,6}){0,7}")


def derive(source, output):
    count = 0
    with source.open(encoding="utf-8") as rows:
        for line in rows:
            if line.strip() == "...":
                break
        for line in rows:
            fields = line.rstrip().split("\t")
            if len(fields) != 3 or not HAN.fullmatch(fields[0]):
                continue
            text, reading, weight = fields
            code = reading.translate(TONES)
            if not PINYIN.fullmatch(code) or len(text) != code.count(" ") + 1:
                continue
            if not weight.isascii() or not weight.isdigit() or int(weight) > 2147483647:
                continue
            output.write(f"{text}\t{code}\t{weight}\n")
            count += 1
    if not count:
        raise ValueError(f"Missing dictionary entries in {source}")
    print(source.name, count)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dicts", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        path = Path(tmp) / "wanxiang.lex"
        with path.open("x", encoding="utf-8") as output:
            output.write("---\nname: wanxiang\n...\n")
            for name in ("zi", "jichu", "duoyin"):
                derive(args.dicts / f"{name}.dict.yaml", output)
        path.chmod(0o400)
        os.replace(path, args.output)


if __name__ == "__main__":
    main()
