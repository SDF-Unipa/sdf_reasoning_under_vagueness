"""Application 2 - stress across land borders.

Question: to what degree is a territory bordered by an economically stressed territory, and
which are the most asymmetric borders?

The slice contains the complete 2021 snapshots, the 2021 snapshots of their neighbouring countries
(also the incomplete ones: their degrees are open-world lower bounds), all these countries (selected
explicitly, so that their object links are part of the slice) and the Distance individuals of the
subjects module between them. The analyst concept

    StressedNeighbourhood = some hasLocation (some borders (some isLocationOf (and Year2021 EconomicStress)))

chains the snapshot -> country -> bordering country -> its 2021 snapshot -> EconomicStress; with
crisp roles its degree is the maximum EconomicStress degree among the neighbouring 2021 snapshots
(existential restriction = supremum of a t-norm). The guard Year2021, a crisp concept defined as the
datatype restriction (= referenceYear 2021) on the reference year, is needed because isLocationOf
reaches every individual located in a country (the snapshots of all the years): without it, the
answer on the complete ontology would be the maximum over all the years. (Earlier releases of the
ontology left referenceYear undeclared in the schema module and Year2021 was asserted crisp on the
2021 snapshots; the data property is part of the schema since the index of 24 September 2026.)
Since the index of 24 September 2026 the subjects module contains a Distance individual for every
pair of countries (previously only the bordering pairs, flagged by hasDistanceValue = 0): the
analyst axioms assert the borders links only on the pairs that the crisp data property sharesBorder
flags as bordering, and the trapezoidal distance concepts (ShortDistance, MidDistance, LongDistance)
are queried through wrapper concepts, because instance queries do not accept concrete (fuzzy-datatype)
concepts directly. The reasoner also answers the crisp questions "do France and Italy share a border?"
and "which distance classes does Distance_France_Italy belong to?".
Output: results/app2.json and tables/app2.tex.
"""

import sdf_fuzzy as sf

YEAR = 2021
# Axioms for the application (defines the concepts used in the reasoning process)
AXIOMS = """
(symmetric borders)
(define-concept Year2021 (= referenceYear 2021))
(define-concept StressedNeighbourhood (some hasLocation (some borders (some isLocationOf (and Year2021 EconomicStress)))))
(define-concept BasicNeedsNeighbourhood (some hasLocation (some borders (some isLocationOf (and Year2021 BasicNeedsStress)))))
(define-concept LandReachableStress (some hasLocation (some hasDistance (some isLocationOf (and Year2021 EconomicStress)))))
(define-concept ShortDistanceCheck (some hasDistanceValue ShortDistance))
(define-concept MidDistanceCheck (some hasDistanceValue MidDistance))
(define-concept LongDistanceCheck (some hasDistanceValue LongDistance))
"""


def border_pairs(countries: set[str]) -> list[tuple[str, str, str]]:
    """
    (Distance local name, country A, country B) for the bordering pairs among ``countries``.

    Args:
        countries: A set of country names to consider for bordering pairs.

    Returns:
        A sorted list of tuples, each containing the local name of the Distance individual and the two countries it connects.
    """
    # Create an index for querying the RDF store.
    c = sf.index()
    # Keep only the bordering pairs: since the index of 24 September 2026 the subjects module
    # contains a Distance individual for every pair of countries, and the crisp data property
    # sharesBorder flags the bordering ones (previously the Distance individuals were only the
    # bordering pairs, marked by hasDistanceValue = 0).
    bordering = {
        s
        for (s,) in c.execute(
            "SELECT s FROM stmt WHERE p = ? AND lit = 'true'",
            (sf.BASE + "/data-property#sharesBorder",),
        )
    }
    ends = {}
    # Extract the distance information for each bordering Distance individual.
    for p in ("distanceFrom", "distanceTo"):
        for s, o in c.execute(
            "SELECT s, o FROM stmt WHERE p = ?", (sf.BASE + "/object-property#" + p,)
        ):
            if s not in bordering:
                continue
            # Store the local names of the countries connected by this Distance individual.
            ends.setdefault(s, {})[p] = o.rsplit("#")[-1]
    out = []
    # Filter the Distance individuals to include only those connecting countries in the given set.
    for d, e in ends.items():
        # Skip Distance individuals that do not have both distanceFrom and distanceTo information.
        a, b = e.get("distanceFrom"), e.get("distanceTo")
        if a in countries and b in countries:
            # Include this Distance individual as it connects two countries in the given set.
            out.append((d, a, b))
    # Return the sorted list of valid Distance individuals connecting countries in the given set.
    return sorted(out)


def snapshots_of_year(year: int) -> list[str]:
    """
    Local names of the country-level snapshots of ``year`` (complete or not; no sex-disaggregated variants).

    Args:
        year: The reference year.

    Returns:
        A sorted list of snapshot local names.
    """
    rows = sf.index().execute(
        "SELECT s FROM stmt WHERE p = ? AND lit = ? AND s LIKE ?",
        (
            sf.BASE + "/data-property#referenceYear",
            str(year),
            sf.NS["territories"] + "%",
        ),
    )
    return sorted(sf.local(s) for (s,) in rows if "__only" not in s)


def main():
    # The complete snapshots of the year (the rows of the table) and all the country-level snapshots.
    complete = sf.select_snapshots(YEAR)
    country = {s: s.rsplit("_", 1)[0] for s in snapshots_of_year(YEAR)}
    # Neighbours of the countries of the complete snapshots, among the countries with a snapshot of the year.
    nb = {}
    for _, a, b in border_pairs(set(country.values())):
        nb.setdefault(a, set()).add(b)
        nb.setdefault(b, set()).add(a)
    complete_countries = {country[s] for s in complete}
    neighbours = (
        set().union(*(nb.get(c, set()) for c in complete_countries))
        - complete_countries
    )
    # The slice: complete snapshots + (possibly incomplete) snapshots of the neighbouring countries.
    snapshots = complete + sorted(s for s, c in country.items() if c in neighbours)
    countries = {country[s] for s in snapshots}
    pairs = border_pairs(countries)
    # the countries are selected explicitly: only selected individuals keep their object links
    # (hasDistance, hasEconomy, ...); neighbours contribute their data values and degrees
    individuals = [sf.snapshot(s) for s in snapshots] + [
        sf.country(c) for c in sorted(countries)
    ]
    individuals += [d for d, _, _ in pairs]
    # Queries: own degrees and neighbourhood degrees of every snapshot of the slice.
    concepts = [
        "EconomicStress",
        "StressedNeighbourhood",
        "BasicNeedsNeighbourhood",
        "BasicNeedsStress",
    ]
    queries = [f"(min-instance? {s} {c})" for c in concepts for s in snapshots]
    queries += [
        "(min-instance? Armenia_2021 LandReachableStress)",
        "(min-instance? Italy_2021 LandReachableStress)",
        "(min-related? Italy France hasDistance)",
        "(min-instance? Distance_France_Italy BorderingDistance)",
        "(min-instance? Distance_France_Italy ShortDistanceCheck)",
        "(min-instance? Distance_France_Italy MidDistanceCheck)",
        "(min-instance? Distance_France_Italy LongDistanceCheck)",
    ]
    # Analyst axioms: one borders link per bordering pair (the year guard is defined in AXIOMS).
    axioms = AXIOMS
    axioms += "".join(f"(related {a} {b} borders 1.0)\n" for _, a, b in pairs)
    report = sf.run("app2", individuals, axioms, queries, prune=True)
    # Degrees by (concept, snapshot).
    n = len(snapshots)
    deg = {
        (c, s): sf.value(report["results"], k * n + i)
        for k, c in enumerate(concepts)
        for i, s in enumerate(snapshots)
    }
    snap_of = {country[s]: s for s in snapshots}

    def best(s, c):
        # neighbouring snapshot that attains the supremum of the neighbourhood concept
        cands = [
            (deg[(c, snap_of[x])], snap_of[x])
            for x in nb.get(country[s], ())
            if x in snap_of
        ]
        return max(cands) if cands and max(cands)[0] > 0 else (0.0, "-")

    rows = []
    for s in complete:
        own, ne, bn = (
            deg[("EconomicStress", s)],
            deg[("StressedNeighbourhood", s)],
            deg[("BasicNeedsNeighbourhood", s)],
        )
        via = best(s, "EconomicStress")[1]
        if via == "-" and best(s, "BasicNeedsStress")[1] != "-":
            via = best(s, "BasicNeedsStress")[1] + " (BNS)"
        rows.append((s, own, ne, bn, via.replace(f"_{YEAR}", ""), abs(ne - own)))
    # Sort the rows by neighbourhood stress (descending), then by the gap (descending), then by BNS and name.
    rows.sort(key=lambda r: (-r[2], -r[5], -r[3], r[0]))
    # Write the sorted data to a LaTeX table.
    with open(sf.TABLES / "app2.tex", "w") as f:
        f.write("\\begin{tabularx}{\\textwidth}{lCCCl}\n\\toprule\n")
        f.write(
            "\\textbf{Snapshot} & \\textbf{ES (own)} & \\textbf{ES (neighbourhood)} & \\textbf{BNS (neighbourhood)} & \\textbf{Most stressed neighbour}\\\\\n\\midrule\n"
        )
        for s, o, ne, bn, via, gap in rows:
            if ne > 0 or o > 0 or bn > 0:
                f.write(
                    f"{s.replace('_', ' ')} & {o:.3f} & {ne:.3f} & {bn:.3f} & {via.replace('_', ' ')}\\\\\n"
                )
        f.write("\\bottomrule\n\\end{tabularx}\n")
        crisp = report["results"][
            len(concepts) * n :
        ]  # LandReachableStress examples + crisp checks
        f.write(
            "% crisp checks: "
            + "; ".join(f"{r['query']} -> {r['value']}" for r in crisp)
            + "\n"
        )
    # Print the top rows and the crisp checks for quick inspection.
    for r in rows[:16]:
        print(
            f"{r[0]:28} own {r[1]:.3f}  neighbourhood {r[2]:.3f}  bns-neigh {r[3]:.3f}  via {r[4]}"
        )
    for r in report["results"][len(concepts) * n :]:
        print(r["query"], "->", r["value"])


if __name__ == "__main__":
    main()
