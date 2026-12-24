import json
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recipe_scaler as rs


class ParseTests(unittest.TestCase):
    def test_grams(self):
        i = rs.parse_ingredient_line("200 g flour")
        self.assertEqual((i.quantity, i.unit, i.name), (Fraction(200), "g", "flour"))

    def test_mixed_fraction_cups(self):
        i = rs.parse_ingredient_line("1 1/2 cups milk")
        self.assertEqual((i.quantity, i.unit), (Fraction(3, 2), "cup"))

    def test_unicode_fraction(self):
        self.assertEqual(rs.parse_ingredient_line("½ tsp salt").quantity, Fraction(1, 2))

    def test_count_no_unit(self):
        i = rs.parse_ingredient_line("2 eggs")
        self.assertEqual((i.quantity, i.unit, i.name), (Fraction(2), "", "eggs"))

    def test_no_quantity(self):
        i = rs.parse_ingredient_line("salt to taste")
        self.assertIsNone(i.quantity)

    def test_note_after_comma(self):
        i = rs.parse_ingredient_line("50 g butter, melted")
        self.assertEqual(i.note, "melted")

    def test_decimal_comma(self):
        self.assertEqual(rs.parse_quantity("1,5"), Fraction(3, 2))

    def test_bad_quantity(self):
        with self.assertRaises(rs.RecipeError):
            rs.parse_quantity("abc")


class ConvertTests(unittest.TestCase):
    def test_kg_to_g(self):
        i = rs.convert(rs.parse_ingredient_line("1.5 kg flour"), "g")
        self.assertEqual(i.quantity, Fraction(1500))

    def test_cup_flour_to_grams_uses_density(self):
        i = rs.convert(rs.parse_ingredient_line("1 cup flour"), "g")
        self.assertAlmostEqual(float(i.quantity), 127.2, places=1)

    def test_grams_sugar_to_cup(self):
        i = rs.convert(rs.parse_ingredient_line("204 g sugar"), "cup")
        self.assertAlmostEqual(float(i.quantity), 1.0, places=2)

    def test_unknown_density_rejected(self):
        with self.assertRaises(rs.RecipeError):
            rs.convert(rs.parse_ingredient_line("1 cup quinoa"), "g")

    def test_count_to_mass_rejected(self):
        with self.assertRaises(rs.RecipeError):
            rs.convert(rs.parse_ingredient_line("2 cloves garlic"), "g")

    def test_metric_system(self):
        i = rs.to_system(rs.parse_ingredient_line("1 cup milk"), "metric")
        self.assertEqual((i.quantity, i.unit), (Fraction(240), "ml"))

    def test_imperial_system(self):
        i = rs.to_system(rs.parse_ingredient_line("500 g flour"), "imperial")
        self.assertEqual(i.unit, "lb")  # 500 g is over 16 oz


class ScaleAndMergeTests(unittest.TestCase):
    def recipe(self):
        return rs.Recipe("Test", Fraction(4),
                         [rs.parse_ingredient_line("200 g flour"),
                          rs.parse_ingredient_line("2 eggs"),
                          rs.parse_ingredient_line("salt to taste")])

    def test_scale_double(self):
        r = rs.scale_recipe(self.recipe(), Fraction(8))
        self.assertEqual(r.ingredients[0].quantity, Fraction(400))
        self.assertEqual(r.ingredients[1].quantity, Fraction(4))
        self.assertIsNone(r.ingredients[2].quantity)

    def test_scale_half_fraction_format(self):
        r = rs.scale_recipe(self.recipe(), Fraction(2))
        self.assertEqual(rs.format_ingredient(r.ingredients[1]), "1 eggs")

    def test_zero_servings_rejected(self):
        with self.assertRaises(rs.RecipeError):
            rs.scale_recipe(self.recipe(), Fraction(0))

    def test_merge_sums_base_units(self):
        a = rs.Recipe("A", Fraction(1), [rs.parse_ingredient_line("500 g flour")])
        b = rs.Recipe("B", Fraction(1), [rs.parse_ingredient_line("1 kg flour"),
                                         rs.parse_ingredient_line("300 ml milk"),
                                         rs.parse_ingredient_line("1 cup milk")])
        merged = {i.name: i for i in rs.merge_shopping([a, b])}
        self.assertEqual((merged["flour"].quantity, merged["flour"].unit), (Fraction(3, 2), "kg"))
        self.assertEqual((merged["milk"].quantity, merged["milk"].unit), (Fraction(540), "ml"))

    def test_format_quantity_fraction(self):
        self.assertEqual(rs.format_quantity(Fraction(3, 2)), "1 1/2")
        self.assertEqual(rs.format_quantity(Fraction(1, 3)), "1/3")


class FileAndCostTests(unittest.TestCase):
    def test_load_json_and_text_examples(self):
        base = Path(__file__).resolve().parents[1] / "examples"
        pancakes = rs.load_recipe(base / "pancakes.json")
        soup = rs.load_recipe(base / "tomato-soup.txt")
        self.assertEqual(pancakes.servings, Fraction(4))
        self.assertEqual(soup.title, "Tomato Soup")
        self.assertEqual(len(soup.ingredients), 6)

    def test_cost_estimate(self):
        base = Path(__file__).resolve().parents[1] / "examples"
        recipe = rs.load_recipe(base / "pancakes.json")
        prices = rs.load_prices(base / "prices.csv")
        total, missing = rs.estimate_cost(recipe, prices)
        self.assertEqual(missing, [])
        self.assertGreater(float(total), 1.0)
        self.assertLess(float(total), 3.0)

    def test_markdown_and_html_escape(self):
        r = rs.Recipe("A <B>", Fraction(2), [rs.parse_ingredient_line("1 g salt")])
        self.assertIn("# A <B>", rs.render_markdown(r))
        self.assertIn("A &lt;B&gt;", rs.render_html(r))

    def test_cli_scale_json(self):
        base = Path(__file__).resolve().parents[1] / "examples"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.json"
            code = rs.main(["scale", str(base / "pancakes.json"),
                            "--servings", "8", "--format", "json", "--out", str(out)])
            self.assertEqual(code, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["ingredients"][0]["quantity"], "500")

    def test_cli_refuses_overwrite(self):
        base = Path(__file__).resolve().parents[1] / "examples"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.md"
            out.write_text("keep", encoding="utf-8")
            code = rs.main(["scale", str(base / "pancakes.json"),
                            "--servings", "8", "--out", str(out)])
            self.assertEqual(code, 1)
            self.assertEqual(out.read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
