# Low-stock report misses items exactly at the threshold
The warehouse ran out of mugs last week even though we check the low-stock report every morning.

Mugs were at exactly 5 units, and our threshold is 5. The report did not list them, so nobody reordered. Items at 4 or below show up fine.

Expected: anything at or below the threshold appears in the report (that's what the docs for the report say too).
