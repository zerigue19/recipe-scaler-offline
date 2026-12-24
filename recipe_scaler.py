#!/usr/bin/env python3
"""Recipe Scaler Offline - scale recipes and build shopping lists locally.

Developer: Zeraig Amine
Python 3 standard library only. No network, no account, no upload.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

VERSION = "1.0.0"
MAX_FILE_BYTES = 2_000_000

# unit -> (dimension, factor to base unit). Base units: g, ml, piece.
UNITS: dict[str, tuple[str, Fraction]] = {
    "g": ("mass", Fraction(1)), "gram": ("mass", Fraction(1)), "grams": ("mass", Fraction(1)),
    "kg": ("mass", Fraction(1000)), "kilogram": ("mass", Fraction(1000)), "kilograms": ("mass", Fraction(1000)),
    "oz": ("mass", Fraction(28349523125, 1_000_000_000)), "ounce": ("mass", Fraction(28349523125, 1_000_000_000)),
    "ounces": ("mass", Fraction(28349523125, 1_000_000_000)),
    "lb": ("mass", Fraction(45359237, 100000)), "lbs": ("mass", Fraction(45359237, 100000)),
    "pound": ("mass", Fraction(45359237, 100000)), "pounds": ("mass", Fraction(45359237, 100000)),
    "ml": ("volume", Fraction(1)), "milliliter": ("volume", Fraction(1)), "milliliters": ("volume", Fraction(1)),
    "l": ("volume", Fraction(1000)), "liter": ("volume", Fraction(1000)), "liters": ("volume", Fraction(1000)),
    "litre": ("volume", Fraction(1000)), "litres": ("volume", Fraction(1000)),
    "tsp": ("volume", Fraction(5)), "teaspoon": ("volume", Fraction(5)), "teaspoons": ("volume", Fraction(5)),
    "tbsp": ("volume", Fraction(15)), "tablespoon": ("volume", Fraction(15)), "tablespoons": ("volume", Fraction(15)),
    "cup": ("volume", Fraction(240)), "cups": ("volume", Fraction(240)),
    "floz": ("volume", Fraction(295735295625, 10_000_000_000)),
    "piece": ("count", Fraction(1)), "pieces": ("count", Fraction(1)),
    "pc": ("count", Fraction(1)), "pcs": ("count", Fraction(1)),
    "clove": ("count", Fraction(1)), "cloves": ("count", Fraction(1)),
    "can": ("count", Fraction(1)), "cans": ("count", Fraction(1)),
    "pinch": ("count", Fraction(1)), "pinches": ("count", Fraction(1)),
}
CANONICAL = {"grams": "g", "gram": "g", "kilograms": "kg", "kilogram": "kg",
             "ounces": "oz", "ounce": "oz", "pounds": "lb", "lbs": "lb", "pound": "lb",
             "milliliters": "ml", "milliliter": "ml", "liters": "l", "liter": "l",
             "litres": "l", "litre": "l", "teaspoons": "tsp", "teaspoon": "tsp",
             "tablespoons": "tbsp", "tablespoon": "tbsp", "cups": "cup",
             "pieces": "piece", "pcs": "pc", "cloves": "clove", "cans": "can", "pinches": "pinch"}

# Approximate densities in g per ml for common ingredients (kitchen values).
DENSITIES: dict[str, Fraction] = {
    "flour": Fraction(53, 100), "all-purpose flour": Fraction(53, 100),
    "sugar": Fraction(85, 100), "brown sugar": Fraction(85, 100),
    "powdered sugar": Fraction(50, 100), "cocoa powder": Fraction(50, 100),
    "butter": Fraction(96, 100), "milk": Fraction(103, 100), "water": Fraction(1),
    "oil": Fraction(92, 100), "olive oil": Fraction(91, 100), "honey": Fraction(142, 100),
    "rice": Fraction(85, 100), "oats": Fraction(40, 100), "salt": Fraction(120, 100),
    "cornstarch": Fraction(54, 100), "yogurt": Fraction(103, 100), "cream": Fraction(101, 100),
}

UNICODE_FRACTIONS = {"½": Fraction(1, 2), "¼": Fraction(1, 4), "¾": Fraction(3, 4),
                     "⅓": Fraction(1, 3), "⅔": Fraction(2, 3), "⅛": Fraction(1, 8)}


class RecipeError(ValueError):
    pass


@dataclass
class Ingredient:
    name: str
    quantity: Fraction | None = None
    unit: str = ""
    note: str = ""

    def scaled(self, factor: Fraction) -> "Ingredient":
        q = None if self.quantity is None else self.quantity * factor
        return Ingredient(self.name, q, self.unit, self.note)


@dataclass
class Recipe:
    title: str
    servings: Fraction
    ingredients: list[Ingredient] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)


def parse_quantity(text: str) -> Fraction:
    text = text.strip()
    if text in UNICODE_FRACTIONS:
        return UNICODE_FRACTIONS[text]
    parts = text.split()
    if len(parts) == 2:  # mixed number "1 1/2" or "1 ½"
        whole = Fraction(parts[0])
        frac = UNICODE_FRACTIONS.get(parts[1]) or Fraction(parts[1])
        if whole < 0 or frac < 0 or frac >= 1:
            raise RecipeError(f"invalid quantity: {text!r}")
        return whole + frac
    if len(parts) != 1:
        raise RecipeError(f"invalid quantity: {text!r}")
    try:
        return Fraction(parts[0].replace(",", "."))
    except (ValueError, ZeroDivisionError) as exc:
        raise RecipeError(f"invalid quantity: {text!r}") from exc


_QTY = r"(?:\d+\s+\d+/\d+|\d+\s*[½¼¾⅓⅔⅛]|\d+/\d+|\d+(?:[.,]\d+)?|[½¼¾⅓⅔⅛])"
_LINE_RE = re.compile(rf"^\s*({_QTY})\s*([A-Za-z]+)?\s+(.+?)\s*$")
_LINE_NO_UNIT_RE = re.compile(rf"^\s*({_QTY})\s+(.+?)\s*$")


def parse_ingredient_line(line: str) -> Ingredient:
    """Parse '200 g flour', '1 1/2 cups milk', '2 eggs', 'salt to taste'."""
    raw = line.strip()
    if not raw:
        raise RecipeError("empty ingredient line")
    note = ""
    if "," in raw:
        raw, note = (p.strip() for p in raw.split(",", 1))
    m = _LINE_RE.match(raw)
    if m:
        qty_text, unit_text, rest = m.group(1), (m.group(2) or "").lower(), m.group(3).strip()
        if unit_text and unit_text in UNITS:
            return Ingredient(rest, parse_quantity(qty_text), CANONICAL.get(unit_text, unit_text), note)
        # Unknown word after quantity is part of the name ("2 large eggs").
        name = f"{unit_text} {rest}".strip() if unit_text else rest
        return Ingredient(name, parse_quantity(qty_text), "", note)
    m = _LINE_NO_UNIT_RE.match(raw)
    if m:
        return Ingredient(m.group(2).strip(), parse_quantity(m.group(1)), "", note)
    return Ingredient(raw, None, "", note)


def format_quantity(q: Fraction) -> str:
    if q.denominator == 1:
        return str(q.numerator)
    whole, rem = divmod(q.numerator, q.denominator)
    frac = Fraction(rem, q.denominator)
    # Prefer a tidy fraction for common denominators, else 2 decimals.
    if frac.denominator in (2, 3, 4, 8):
        return f"{whole} {frac.numerator}/{frac.denominator}" if whole else f"{frac.numerator}/{frac.denominator}"
    value = round(float(q), 2)
    return f"{value:g}"


def format_ingredient(ing: Ingredient) -> str:
    if ing.quantity is None:
        text = ing.name
    else:
        parts = [format_quantity(ing.quantity)]
        if ing.unit:
            parts.append(ing.unit)
        parts.append(ing.name)
        text = " ".join(parts)
    return f"{text}, {ing.note}" if ing.note else text


def density_for(name: str) -> Fraction | None:
    key = name.strip().lower()
    if key in DENSITIES:
        return DENSITIES[key]
    for known, density in DENSITIES.items():
        if key.endswith(" " + known) or known in key:
            return density
    return None


def convert(ing: Ingredient, target_unit: str) -> Ingredient:
    """Convert an ingredient quantity to target_unit (mass/volume/count)."""
    target = CANONICAL.get(target_unit.lower(), target_unit.lower())
    if target not in UNITS:
        raise RecipeError(f"unknown unit: {target_unit!r}")
    if ing.quantity is None:
        raise RecipeError(f"no quantity to convert for {ing.name!r}")
    if not ing.unit:
        raise RecipeError(f"{ing.name!r} has no unit; cannot convert to {target}")
    src_dim, src_factor = UNITS[ing.unit]
    dst_dim, dst_factor = UNITS[target]
    base = ing.quantity * src_factor
    if src_dim == dst_dim:
        return Ingredient(ing.name, base / dst_factor, target, ing.note)
    if {src_dim, dst_dim} == {"mass", "volume"}:
        density = density_for(ing.name)
        if density is None:
            raise RecipeError(
                f"no known density for {ing.name!r}; cannot convert {ing.unit} to {target}")
        grams = base if src_dim == "mass" else base * density
        result_base = grams if dst_dim == "mass" else grams / density
        return Ingredient(ing.name, result_base / dst_factor, target, ing.note)
    raise RecipeError(f"cannot convert {ing.unit} ({src_dim}) to {target} ({dst_dim})")


def to_system(ing: Ingredient, system: str) -> Ingredient:
    """Convert to metric (g/ml) or imperial (oz/cup) display units."""
    if ing.quantity is None or not ing.unit:
        return ing
    dim = UNITS[ing.unit][0]
    if dim == "count":
        return ing
    if system == "metric":
        base = ing.quantity * UNITS[ing.unit][1]
        if dim == "mass":
            return Ingredient(ing.name, base / 1000 if base >= 1000 else base,
                              "kg" if base >= 1000 else "g", ing.note)
        return Ingredient(ing.name, base / 1000 if base >= 1000 else base,
                          "l" if base >= 1000 else "ml", ing.note)
    if system == "imperial":
        if dim == "mass":
            oz = convert(ing, "oz")
            if oz.quantity is not None and oz.quantity >= 16:
                return convert(ing, "lb")
            return oz
        ml = ing.quantity * UNITS[ing.unit][1]
        if ml >= 60:
            return convert(ing, "cup")
        if ml >= 15:
            return convert(ing, "tbsp")
        return convert(ing, "tsp")
    raise RecipeError(f"unknown system: {system!r} (use metric or imperial)")


def scale_recipe(recipe: Recipe, target_servings: Fraction) -> Recipe:
    if recipe.servings <= 0 or target_servings <= 0:
        raise RecipeError("servings must be positive")
    factor = target_servings / recipe.servings
    return Recipe(recipe.title, target_servings,
                  [i.scaled(factor) for i in recipe.ingredients], list(recipe.steps))


def merge_shopping(recipes: list[Recipe]) -> list[Ingredient]:
    """Merge ingredients across recipes, summing in base units (g/ml/count)."""
    totals: dict[tuple[str, str], Fraction] = {}
    order: list[tuple[str, str]] = []
    extras: list[Ingredient] = []
    for recipe in recipes:
        for ing in recipe.ingredients:
            if ing.quantity is None:
                extras.append(ing)
                continue
            if ing.unit:
                dim, factor = UNITS[ing.unit]
                if dim == "count":
                    dim = f"count:{ing.unit}"
                key = (ing.name.strip().lower(), dim)
                amount = ing.quantity * factor
            else:
                key = (ing.name.strip().lower(), "count")
                amount = ing.quantity
            if key not in totals:
                totals[key] = Fraction(0)
                order.append(key)
            totals[key] += amount
    merged: list[Ingredient] = []
    for name, dim in order:
        amount = totals[(name, dim)]
        if dim == "mass":
            merged.append(Ingredient(name, amount / 1000 if amount >= 1000 else amount,
                                     "kg" if amount >= 1000 else "g"))
        elif dim == "volume":
            merged.append(Ingredient(name, amount / 1000 if amount >= 1000 else amount,
                                     "l" if amount >= 1000 else "ml"))
        else:
            unit = dim.split(":", 1)[1] if dim.startswith("count:") else ""
            merged.append(Ingredient(name, amount, unit))
    merged.extend(extras)
    return merged


def load_recipe(path: Path) -> Recipe:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise RecipeError(f"{path} is larger than {MAX_FILE_BYTES} bytes")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
        if not isinstance(data, dict) or "ingredients" not in data:
            raise RecipeError(f"{path}: JSON recipe needs an 'ingredients' list")
        ingredients = []
        for item in data["ingredients"]:
            if isinstance(item, str):
                ingredients.append(parse_ingredient_line(item))
            elif isinstance(item, dict) and "name" in item:
                qty = item.get("quantity")
                unit = str(item.get("unit", "")).lower()
                if unit and unit not in UNITS:
                    raise RecipeError(f"{path}: unknown unit {unit!r}")
                ingredients.append(Ingredient(
                    str(item["name"]),
                    None if qty is None else parse_quantity(str(qty)),
                    CANONICAL.get(unit, unit), str(item.get("note", ""))))
            else:
                raise RecipeError(f"{path}: bad ingredient entry {item!r}")
        return Recipe(str(data.get("title", path.stem)),
                      parse_quantity(str(data.get("servings", 1))),
                      ingredients, [str(s) for s in data.get("steps", [])])
    # Plain text: first '# ' line is the title, 'servings: N', '- ' ingredients.
    title, servings, ingredients, steps = path.stem, Fraction(1), [], []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("# "):
            title = line[2:].strip()
        elif line.lower().startswith("servings:"):
            servings = parse_quantity(line.split(":", 1)[1])
        elif line.startswith("- "):
            ingredients.append(parse_ingredient_line(line[2:]))
        elif line:
            steps.append(line)
    if not ingredients:
        raise RecipeError(f"{path}: no '- ingredient' lines found")
    return Recipe(title, servings, ingredients, steps)


def recipe_to_dict(recipe: Recipe) -> dict:
    return {
        "title": recipe.title,
        "servings": format_quantity(recipe.servings),
        "ingredients": [
            {"name": i.name,
             "quantity": None if i.quantity is None else format_quantity(i.quantity),
             "unit": i.unit, "note": i.note} for i in recipe.ingredients],
        "steps": recipe.steps,
    }


def render_markdown(recipe: Recipe) -> str:
    lines = [f"# {recipe.title}", "", f"Servings: {format_quantity(recipe.servings)}", "",
             "## Ingredients", ""]
    lines += [f"- {format_ingredient(i)}" for i in recipe.ingredients]
    if recipe.steps:
        lines += ["", "## Steps", ""]
        lines += [f"{n}. {s}" for n, s in enumerate(recipe.steps, 1)]
    lines += ["", "Generated offline by Recipe Scaler Offline - Zeraig Amine"]
    return "\n".join(lines) + "\n"


def render_html(recipe: Recipe) -> str:
    items = "\n".join(f"<li>{html.escape(format_ingredient(i))}</li>" for i in recipe.ingredients)
    steps = ""
    if recipe.steps:
        steps = "<h2>Steps</h2><ol>" + "".join(
            f"<li>{html.escape(s)}</li>" for s in recipe.steps) + "</ol>"
    return ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(recipe.title)}</title>"
            "<style>body{font-family:sans-serif;max-width:640px;margin:2em auto}</style></head>"
            f"<body><h1>{html.escape(recipe.title)}</h1>"
            f"<p>Servings: {format_quantity(recipe.servings)}</p>"
            f"<h2>Ingredients</h2><ul>{items}</ul>{steps}"
            "<p><small>Generated offline by Recipe Scaler Offline - Zeraig Amine</small></p>"
            "</body></html>\n")


def estimate_cost(recipe: Recipe, prices: dict[str, tuple[Fraction, str]]) -> tuple[Fraction, list[str]]:
    """prices: name -> (price per base unit, currency). Returns (total, missing)."""
    total, missing = Fraction(0), []
    for ing in recipe.ingredients:
        if ing.quantity is None:
            continue
        entry = prices.get(ing.name.strip().lower())
        if entry is None:
            missing.append(ing.name)
            continue
        price_per_base, _currency = entry
        factor = UNITS[ing.unit][1] if ing.unit else Fraction(1)
        total += ing.quantity * factor * price_per_base
    return total, missing


def load_prices(path: Path) -> dict[str, tuple[Fraction, str]]:
    """CSV columns: name,price,per  (per = kg, l, piece, g, ml...)."""
    prices: dict[str, tuple[Fraction, str]] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            name = (row.get("name") or "").strip().lower()
            per = (row.get("per") or "piece").strip().lower()
            if not name:
                continue
            if per not in UNITS:
                raise RecipeError(f"unknown price unit {per!r} for {name!r}")
            price = parse_quantity(str(row.get("price", "0")))
            prices[name] = (price / UNITS[per][1], (row.get("currency") or "").strip())
    return prices


def _write_out(text: str, out: str | None) -> None:
    if not out:
        sys.stdout.write(text)
        return
    target = Path(out)
    if target.exists():
        raise RecipeError(f"{target} already exists; refusing to overwrite")
    target.write_text(text, encoding="utf-8")
    print(f"Wrote {target}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="recipe_scaler.py",
        description="Scale recipes and build shopping lists offline. By Zeraig Amine.")
    p.add_argument("--version", action="version", version=f"Recipe Scaler Offline {VERSION} - Zeraig Amine")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("scale", help="scale a recipe to a new serving count")
    s.add_argument("recipe")
    s.add_argument("--servings", required=True, help="target servings, e.g. 8 or 1/2")
    s.add_argument("--to", choices=["metric", "imperial"], help="convert display units")
    s.add_argument("--format", choices=["md", "json", "html"], default="md")
    s.add_argument("--out", help="write to this new file instead of stdout")

    sh = sub.add_parser("shopping", help="merge several recipes into one shopping list")
    sh.add_argument("recipes", nargs="+")
    sh.add_argument("--servings", help="scale every recipe to this serving count first")
    sh.add_argument("--out")

    c = sub.add_parser("convert", help="convert one ingredient line, e.g. '1 cup flour' --to g")
    c.add_argument("line")
    c.add_argument("--to", required=True)

    co = sub.add_parser("cost", help="estimate recipe cost from a prices CSV")
    co.add_argument("recipe")
    co.add_argument("prices")
    co.add_argument("--servings", help="scale first, then cost")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "scale":
            recipe = scale_recipe(load_recipe(Path(args.recipe)), parse_quantity(args.servings))
            if args.to:
                recipe.ingredients = [to_system(i, args.to) for i in recipe.ingredients]
            text = {"md": render_markdown, "html": render_html}.get(args.format)
            _write_out(text(recipe) if text else json.dumps(recipe_to_dict(recipe), indent=2) + "\n",
                       args.out)
        elif args.command == "shopping":
            recipes = [load_recipe(Path(r)) for r in args.recipes]
            if args.servings:
                target = parse_quantity(args.servings)
                recipes = [scale_recipe(r, target) for r in recipes]
            lines = ["# Shopping list", ""]
            lines += [f"- {format_ingredient(i)}" for i in merge_shopping(recipes)]
            lines += ["", "Generated offline by Recipe Scaler Offline - Zeraig Amine"]
            _write_out("\n".join(lines) + "\n", args.out)
        elif args.command == "convert":
            ing = convert(parse_ingredient_line(args.line), args.to)
            print(format_ingredient(ing))
        elif args.command == "cost":
            recipe = load_recipe(Path(args.recipe))
            if args.servings:
                recipe = scale_recipe(recipe, parse_quantity(args.servings))
            prices = load_prices(Path(args.prices))
            total, missing = estimate_cost(recipe, prices)
            currency = next((cur for _p, cur in prices.values() if cur), "")
            per = total / recipe.servings if recipe.servings else Fraction(0)
            print(f"{recipe.title}: total {float(total):.2f} {currency} "
                  f"for {format_quantity(recipe.servings)} servings "
                  f"({float(per):.2f} {currency} per serving)")
            if missing:
                print("No price for: " + ", ".join(missing))
    except (RecipeError, OSError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
