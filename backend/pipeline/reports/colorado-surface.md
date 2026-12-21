# Colorado surface evaluation

Lengths are P1 EPSG:3857 projected km on pipeline-kept named/ref roads.

| Highway class | Kept km | Hidden km | Hidden share | Surface-untagged km |
| --- | ---: | ---: | ---: | ---: |
| motorway | 4862.10 | 0.00 | 0.00% | 656.56 |
| primary | 10297.85 | 66.44 | 0.65% | 925.19 |
| residential | 79856.01 | 61040.90 | 76.44% | 37458.47 |
| secondary | 11745.09 | 1031.94 | 8.79% | 859.23 |
| tertiary | 35645.36 | 23873.58 | 66.98% | 4015.65 |
| trunk | 6937.36 | 6.49 | 0.09% | 480.15 |
| unclassified | 55345.43 | 53293.91 | 96.29% | 4219.60 |

Residential remains conservative: untagged residential is unknown.
Tertiary prior is disabled. Rule 5 and inheritance ship off after failing
their separate 5% leave-one-way-out gates. Explicit dirt/roughness wins
over the motorway/trunk/primary/secondary class prior, including links.

See the sibling JSON report for denominators, per-highway addition
results, paved loss to unknown, named-road gates and source hash.
These hold-out measurements are not live-app leakage estimates.
