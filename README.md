# Recipe Scaler Offline

Scale recipes to any serving count, convert metric/imperial units, merge
several recipes into one shopping list, and estimate ingredient cost -
completely offline, with no account and no upload.

**Developer: Zeraig Amine** · Python 3 standard library only, zero dependencies.

## Why

Recipe sites and apps want an account, show ads, or send your notes to a
server just to double a pancake recipe. This tool does the arithmetic on
your own machine: fractions stay exact (`1 1/2 cups` scaled by 3 is
`4 1/2 cups`, not `4.499999`), and cup-to-gram conversion uses a built-in
density table for common ingredients instead of pretending a cup of flour
weighs the same as a cup of honey.

## Quick start

```bash
python recipe_scaler.py scale examples/pancakes.json --servings 8
python recipe_scaler.py convert "1 cup flour" --to g
python recipe_scaler.py shopping examples/pancakes.json examples/tomato-soup.txt
python recipe_scaler.py cost examples/pancakes.json examples/prices.csv
```

Real output of the first command (tested):

```text
# Weekend Pancakes

Servings: 8

## Ingredients

- 500 g flour
- 4 tbsp sugar
- 1 tsp salt
- 600 ml milk
- 4 eggs
- 100 g butter, melted
```

And the conversions/cost commands print:

```text
127.2 g flour
Weekend Pancakes: total 1.68 USD for 4 servings (0.42 USD per serving)
```

## Features

- **Scale** any recipe up or down by servings, with exact fraction math.
  Output as Markdown, JSON, or printable HTML (`--format`, `--out`).
- **Convert units**: g/kg/oz/lb, ml/l/tsp/tbsp/cup, plus mass <-> volume
  through densities for flour, sugar, butter, milk, honey, rice, oats and
  more. Unknown densities are refused with a clear error, never guessed.
- **Metric/imperial display**: `--to metric` or `--to imperial` on scale.
- **Shopping list**: merge several recipes, summing the same ingredient in
  base units (500 g + 1 kg flour becomes 1 1/2 kg).
- **Cost estimate**: a small prices CSV (`name,price,per,currency`) gives
  total and per-serving cost; ingredients without a price are listed.
- **Two input formats**: JSON, or plain text with a `# Title`,
  `servings: N` and `- ingredient` lines (see `examples/`).
- Ingredient lines understand `200 g flour`, `1 1/2 cups milk`, `½ tsp salt`,
  `2 eggs`, `50 g butter, melted`, and `salt to taste`.

## Safety

- No network, no account, nothing uploaded.
- Output files are never overwritten; an existing `--out` path is refused.
- Input files are size-capped (2 MB) and parsed, never executed.

## Tests

```bash
python -m unittest discover -s tests
```

25 tests, all passing: parsing (fractions, unicode, notes), density
conversion and its refusals, scaling, shopping-list merging, cost
estimation, HTML escaping, and overwrite protection.

## Limits

- Densities are standard kitchen approximations; brands and packing vary.
- The density table covers common staples only - anything else must be
  converted within its own dimension (grams to ounces, cups to ml).
- Count ingredients (eggs, cloves) scale fractionally; round to whole
  pieces yourself when a recipe needs it.

## License

MIT - see [LICENSE](LICENSE). Developer: **Zeraig Amine**.
