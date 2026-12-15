"""Regenerate every demo bug.patch from the clean shop: `uv run python demo/make_patches.py [B01 ...]`.

Each bug is a list of exact (old, new) replacements in one file of demo/clean. The patch is the
git diff of those replacements, so patches always match the current clean code.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLEAN = HERE / "clean"
BUGS = HERE / "bugs"

EDITS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "B01": ("shop/cart.py", [(
        "        for line in self.lines:\n            if not line.is_bundle:\n                total -= line.discount()\n",
        "        for line in self.lines:\n            total -= line.discount()\n")]),
    "B02": ("shop/export.py", [
        ("import csv\nimport io\nimport json\n", "import json\n"),
        ("    buf = io.StringIO()\n    writer = csv.writer(buf, lineterminator=\"\\n\")\n    writer.writerow(HEADER)\n"
         "    for o in orders:\n        writer.writerow([o.order_id, o.product, o.qty, f\"{o.total:.2f}\"])\n"
         "    return buf.getvalue()\n",
         "    rows = [\",\".join(HEADER)]\n    for o in orders:\n"
         "        rows.append(\",\".join([o.order_id, o.product, str(o.qty), f\"{o.total:.2f}\"]))\n"
         "    return \"\\n\".join(rows) + \"\\n\"\n")]),
    "B03": ("shop/tax.py", [
        ("from decimal import ROUND_HALF_UP, Decimal\n", "from decimal import Decimal\n"),
        ("    return (amount * rate).quantize(Decimal(\"0.01\"), rounding=ROUND_HALF_UP)\n",
         "    return Decimal(str(round(float(amount * rate), 2)))\n")]),
    "B04": ("shop/inventory.py", [("if qty <= threshold)", "if qty < threshold)")]),
    "B05": ("shop/reports.py", [
        ("from zoneinfo import ZoneInfo\n", ""),
        ("    zone = ZoneInfo(tz)\n", ""),
        ("        day = o.created_at.astimezone(zone).date()\n", "        day = o.created_at.date()\n")]),
    "B06": ("shop/shipping.py", [("    for max_kg, price in RATES:\n", "    for max_kg, price in sorted(RATES, reverse=True):\n")]),
    "B07": ("shop/coupons.py", [("    if today > coupon.expires:\n", "    if today >= coupon.expires:\n")]),
    "B08": ("shop/coupons.py", [
        ("    key = code.strip().upper()\n", "    key = code\n"),
        ("        if coupon.code.upper() == key:\n", "        if coupon.code == key:\n")]),
    "B09": ("shop/loyalty.py", [("    return int(total // SPEND_PER_POINT)\n", "    return int(round(total / SPEND_PER_POINT))\n")]),
    "B10": ("shop/loyalty.py", [("        if points > self.points:\n            raise ValueError(f\"only {self.points} points available\")\n", "")]),
    "B11": ("shop/returns.py", [("    return (today - order.delivered_on).days <= window_days\n",
                                 "    return (today - order.created_at.date()).days <= window_days\n")]),
    "B12": ("shop/customers.py", [("    return email.strip().lower()\n", "    return email.lower()\n")]),
    "B13": ("shop/customers.py", [('    return " ".join(part for part in (first, middle, last) if part)\n',
                                   '    return f"{first} {middle} {last}" if middle != "" else f"{first} {last}"\n')]),
    "B14": ("shop/search.py", [
        ("    q = query.strip().lower()\n", "    q = query.strip()\n"),
        ("if q in p.name.lower()), key", "if q in p.name), key")]),
    "B15": ("shop/search.py", [("    start = (page - 1) * per_page\n", "    start = page * per_page\n")]),
    "B16": ("shop/money.py", [('{abs(q):,.2f}', '{abs(q):.2f}')]),
    "B17": ("shop/money.py", [(
        "    cents = int((total * 100).to_integral_value(rounding=ROUND_HALF_UP))\n    base, extra = divmod(cents, parts)\n"
        "    return [(Decimal(base + (1 if i < extra else 0)) / 100).quantize(CENT) for i in range(parts)]\n",
        "    share = (total / parts).quantize(CENT, rounding=ROUND_HALF_UP)\n    return [share] * parts\n")]),
    "B18": ("shop/inventory.py", [("    def ship(self, sku: str, qty: int) -> None:\n        if qty <= 0:\n",
                                   "    def ship(self, sku: str, qty: int) -> None:\n        if not qty:\n")]),
    "B19": ("shop/units.py", [('LB_PER_KG = Decimal("2.20462")', 'LB_PER_KG = Decimal("2.2")')]),
    "B20": ("shop/reports.py", [("ranked[:n]]", "ranked[:n + 1]]")]),
    "B21": ("shop/cart.py", [("        return sum(line.qty for line in self.lines)\n", "        return len(self.lines)\n")]),
    "B22": ("shop/export.py", [('"qty": o.qty, "total": f"{o.total:.2f}"}', '"qty": o.qty, "total": float(o.total)}')]),
}


def make_patch(bug: str) -> str:
    rel, edits = EDITS[bug]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "w"
        shutil.copytree(CLEAN, work, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        subprocess.run(["git", "init", "-q"], cwd=work, check=True)
        subprocess.run(["git", "add", "-A"], cwd=work, check=True)
        f = work / rel
        text = f.read_text()
        for old, new in edits:
            if text.count(old) != 1:
                raise SystemExit(f"{bug}: expected exactly one match in {rel} for {old!r}")
            text = text.replace(old, new)
        f.write_text(text)
        return subprocess.run(["git", "diff"], cwd=work, capture_output=True, text=True, check=True).stdout


if __name__ == "__main__":
    for bug in sys.argv[1:] or sorted(EDITS):
        out = BUGS / bug
        out.mkdir(parents=True, exist_ok=True)
        (out / "bug.patch").write_text(make_patch(bug))
        print(bug)
