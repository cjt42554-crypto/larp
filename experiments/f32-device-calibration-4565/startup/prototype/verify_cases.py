import csv
from pathlib import Path


here = Path(__file__).resolve().parent
from fp_oracle import INF, MAGNITUDE, as_f32, finite


with (here / 'cases.tsv').open(encoding='ascii') as source:
    for row in csv.DictReader(source, delimiter='\t'):
        bits = {name: int(value, 16) for name, value in row.items() if name != 'case'}
        exact_product = finite(bits['a']) * finite(bits['b'])
        addend = finite(bits['c'])
        product = as_f32(exact_product)
        fused = as_f32(exact_product + addend)
        separate = product if product & MAGNITUDE == INF else as_f32(finite(product) + addend)
        actual = (fused, separate, product)
        assert actual == (bits['fused'], bits['separate'], bits['product']), row
        print(row['case'], *(f'{word:08x}' for word in actual))
