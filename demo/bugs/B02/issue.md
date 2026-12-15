# CSV export breaks on product names with commas
The finance team opens the orders export in a spreadsheet every Monday. This week the columns were shifted for some rows.

The broken rows all have a comma in the product name, for example "Pens, blue". In the spreadsheet "Pens" ends up in the product column, " blue" in the qty column and everything after it moves one column to the right.

Expected: product names with commas (or quotes) should stay in one column, like any normal CSV file.
