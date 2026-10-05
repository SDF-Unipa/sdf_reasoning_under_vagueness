"""Sensitivity of the paper's conclusions to the aggregation weights (Section 5.6), computed by the reasoner.

Each scenario gives new weights to the eight weight vectors of the applications: the weighted sums
BasicNeedsStress, EconomicStress, StructuralDevelopmentStress, GreenTransitionReadiness,
SustainableEconomicPerformance and InclusiveRebound, and the OWA operators BroadSocioEconomicStress and
SocialAlarm. The new weights are written into the definitions of these concepts in the fuzzyDL knowledge
base, the degrees of these concepts materialised in the ontology are removed (the reasoner would return
them as floors), and fuzzy-dl-owl2 computes the degrees with min-instance?. None of these concepts
traverses a role, so every snapshot is solved on its own single-snapshot slice (Section 4.3), where a
query takes a few hundredths of a second instead of half a second on the 31-snapshot slice.

Scenarios: the paper's weights w0 (baseline); 500 random weight vectors u for every vector, uniform over all
the vectors of non-negative weights summing to 1, and the scenarios w = (1 - lambda) w0 + lambda u that move
the paper's weights a fraction lambda = 0.25, 0.5 and 1 of the way towards u (lambda = 1 gives arbitrary
weights); one scenario for every component of a weighted sum set to 0 (leave-one-out); the weighted sums
replaced by w-sum-zero, Lukasiewicz and Goedel conjunctions. They are solved on the 31 complete 2021 snapshots (Applications 1, 3 and 4) and on the 39
snapshots of Application 5. The conclusions of the paper that depend on the weights are then tested on the
degrees returned by the reasoner, as properties of the baseline that each scenario must preserve.

Run from the repository root after the applications, with the fuzzy-dl-owl2 release of the paper and Gurobi:
    python sensitivity.py
Working files: work/sens/. Outputs: results/sensitivity.json, and in tables/ the bodies of Table
tab:sensitivity (sensitivity.tex) and Table tab:sensitivity_degrees (sensitivity_degrees.tex).
"""

import configparser
import importlib.metadata
import itertools
import json
import math
import multiprocessing
import pathlib
import re
import time

import numpy as np

import sdf_fuzzy as sf

# the repository root, where this script lives
REPO = pathlib.Path(__file__).resolve().parent

# seed of the random draws; fractions lambda of the way from the paper's weights w0 to a random weight
# vector u (w = (1 - lambda) w0 + lambda u; 1 gives arbitrary weights); random vectors u per weight vector;
# tolerance for ties and strict comparisons of degrees
SEED, LAMBDAS, N_DRAWS, EPS = 20260923, (0.25, 0.5, 1.0), 500, 1e-9
WORKERS = (
    8  # parallel processes, each solving all the scenarios of one snapshot at a time
)
WORK = REPO / "work" / "sens"  # single-snapshot slices and the KBs of their scenarios
# the eight weight vectors (short name -> concept of the ontology), in the order in which they are drawn:
# the order fixes the random stream, hence the scenarios
CONCEPTS = {
    "BNS": "BasicNeedsStress",
    "ES": "EconomicStress",
    "SDS": "StructuralDevelopmentStress",
    "GTR": "GreenTransitionReadiness",
    "SEP": "SustainableEconomicPerformance",
    "IR": "InclusiveRebound",
    "BSES": "BroadSocioEconomicStress",
    "SA": "SocialAlarm",
}
WSUMS = [
    "BNS",
    "ES",
    "SDS",
    "GTR",
    "SEP",
    "IR",
]  # the weighted sums (BSES and SA are OWA operators)
NAME = {
    **CONCEPTS,
    "Rec": "Recovery",
}  # Recovery = SEP and not ES, the analyst concept of Application 5
# concepts queried on each set of snapshots (the 2021 ones serve Applications 1, 3 and 4)
QUERIED = {"2021": list(CONCEPTS), "app5": ["ES", "SEP", "Rec"]}
TABLES = (
    REPO / "tables"
)  # LaTeX tables included by main.tex, with those of the applications
# symbols of the weights named in the "Fails when" column of Table tab:sensitivity
ABBR = {
    "TerritoryWithHighUnemployment": "HU",
    "TerritoryInEconomicDecline": "ED",
    "TerritoryWithHighCleanEnergyAccess": "HCEA",
    "TerritoryWithHighEconomicGrowth": "PG",
}
# concepts compared with the baseline in sensitivity_degrees.tex, in the order of its rows
REPORT = {
    "2021": ("BNS", "ES", "SDS", "BSES", "SA", "GTR", "SEP", "IR"),
    "app5": ("ES", "SEP", "Rec"),
}
LABEL = {  # LaTeX name of each concept in sensitivity_degrees.tex
    "BNS": "BNS",
    "ES": "ES",
    "SDS": "SDS",
    "BSES": "BSES (OWA)",
    "SA": "\\cpt{SocialAlarm} (OWA)",
    "GTR": "GTR",
    "SEP": "SEP",
    "IR": "\\cpt{InclusiveRebound}",
    "Rec": "\\cpt{Recovery}",
}


def results(app):
    """
    Read the answers of the reasoner saved by an application.

    Args:
        app: Name of the application, e.g. "app1".

    Returns:
        The records {"query", "value", "seconds"} of results/<app>.json, in the order of the queries;
        "value" is the degree returned by the reasoner (None for an inconsistent KB).
    """
    return json.loads((REPO / "results" / f"{app}.json").read_text())["results"]


def snapshots(app):
    """
    Snapshots queried by an application, read from its results.

    Args:
        app: "app1" for the 31 complete 2021 snapshots, "app5" for the 39 snapshots of Application 5.

    Returns:
        The sorted snapshot names, e.g. ["Armenia_2021", ...].
    """
    return sorted({r["query"].split()[1] for r in results(app)})


def analyst_axioms(key):
    """
    Analyst axioms to add to the single-snapshot slices of a set of snapshots.

    The 2021 slices need those of Application 4, which define InclusiveRebound and SocialAlarm; the slices
    of Application 5 need those of Application 5, which define Recovery.

    Args:
        key: "2021" or "app5".

    Returns:
        The axioms, as fuzzyDL text.
    """
    if key == "2021":
        from app4_analyst import AXIOMS
    else:
        from app5_trajectories import AXIOMS
    return AXIOMS


def parse_definitions(text):
    """
    Find the definitions of the eight concepts in a translated knowledge base.

    The translator stores, e.g., EconomicStress as an alias of an auxiliary class, ``(define-concept
    EconomicStress class__10)`` and ``(define-concept class__10 (w-sum (0.4 TerritoryInEconomicDecline)
    (0.35 TerritoryWithHighUnemployment) (0.25 TerritoryWithHighPoverty)))``; the analyst concepts keep
    their own name. In a weighted sum each weight comes paired with its component; in an OWA operator the
    weight vector applies to the components sorted by decreasing degree.

    Args:
        text: The fuzzyDL knowledge base.

    Returns:
        {short name: {"op", "components", "weights", "target", "line"}} for the concepts defined in the
        KB: operator ("w-sum" or "owa"), component concepts, paper's weights (numpy array), name of the
        class that carries the definition, and the definition line itself.
    """
    alias = dict(re.findall(r"^\(define-concept (\S+) (class__\d+)\)$", text, re.M))
    out = {}
    for k, name in CONCEPTS.items():
        target = alias.get(name, name)
        m = re.search(
            rf"^\(define-concept {re.escape(target)} \(((?:w-sum|owa) .*)\)\)$",
            text,
            re.M,
        )
        if m is None:  # InclusiveRebound and SocialAlarm only exist in the 2021 slices
            continue
        body = m.group(1)
        if body.startswith("w-sum"):
            w, comps = zip(*re.findall(r"\(([\d.]+) (\S+?)\)", body))
            op, comps = "w-sum", list(comps)
        else:
            w, comps = re.match(r"owa \(([^)]*)\) \(([^)]*)\)", body).groups()
            op, w, comps = "owa", w.split(), comps.split()
        out[k] = {
            "op": op,
            "components": comps,
            "weights": np.array(w, dtype=float),
            "target": target,
            "line": m.group(0),
        }
    return out


def written(w):
    """
    Write a weight vector as fuzzyDL decimals that the parser accepts and that keep the drawn values.

    fuzzy-dl-owl2 requires the weights of an OWA operator to sum to exactly 1 and those of a weighted sum
    to at most 1, checking the left-to-right sum of the parsed floats. Every weight but the last is written
    with the shortest decimal that reads back as the same float, and the last one as 1 minus their sum, so
    that the reasoner uses the drawn weights and their sum is exactly 1.

    Args:
        w: Weights summing to 1.

    Returns:
        The weights as decimal strings, e.g. ["0.4", "0.35", "0.25"].
    """
    head = [
        np.format_float_positional(x, unique=True, trim="0")
        for x in np.asarray(w, dtype=float)[:-1]
    ]
    last = 1.0 - sum(float(x) for x in head)
    out = head + [np.format_float_positional(last, unique=True, trim="0")]
    assert sum(float(x) for x in out) == 1.0, out
    return out


def strip_materialised(text, defs):
    """
    Remove from a knowledge base the degrees materialised for the concepts whose weights change.

    The ontology stores the degree of every composite concept of every snapshot as a graded assertion,
    e.g. ``(instance Greece_2021 EconomicStress 0.35)``, computed with the paper's weights. The reasoner
    returns the maximum of such an assertion and of the degree computed from the definition, so with new
    weights the assertion would act as a floor: it is removed, for the concept and for the auxiliary class
    that carries its definition. The degrees of the components (bridge classes) do not depend on the
    weights and stay.

    Args:
        text: The fuzzyDL knowledge base.
        defs: Definitions of the eight concepts in the KB, as returned by parse_definitions().

    Returns:
        The knowledge base without those assertions.
    """
    names = {CONCEPTS[k] for k in defs} | {d["target"] for d in defs.values()}
    return "\n".join(
        line
        for line in text.splitlines()
        if not (line.startswith("(instance ") and line.split()[2] in names)
    )


def scenario_kb(text, defs, scenario):
    """
    Knowledge base of a scenario: the definitions of the eight concepts rewritten with its weights.

    Args:
        text: The knowledge base without the materialised degrees (strip_materialised()).
        defs: Definitions of the eight concepts in the KB (parse_definitions()).
        scenario: {"weights": {short name: decimal strings}, "ops": {short name: operator}}. A weighted
            sum may be turned into "w-sum-zero" (same weights, 0 as soon as one component is 0) or into
            the Lukasiewicz ("l-and") or Goedel ("g-and") conjunction of its components, without weights.

    Returns:
        The fuzzyDL text of the scenario.
    """
    for k, d in defs.items():
        op, w, comps = (
            scenario["ops"].get(k, d["op"]),
            scenario["weights"][k],
            d["components"],
        )
        if op in ("l-and", "g-and"):
            new = f"(define-concept {d['target']} ({op} {' '.join(comps)}))"
        elif op == "owa":
            new = f"(define-concept {d['target']} (owa ({' '.join(w)}) ({' '.join(comps)})))"
        else:  # w-sum or w-sum-zero
            pairs = " ".join(f"({x} {c})" for x, c in zip(w, comps))
            new = f"(define-concept {d['target']} ({op} {pairs}))"
        text = text.replace(d["line"], new)
    return text


def solve_snapshot(task):
    """
    Solve every scenario on the single-snapshot slice of one snapshot (run in a worker process).

    The slice is extracted and translated by the pipeline (sdf_fuzzy.build_kb) with the analyst axioms
    of its applications. The degrees of the components (bridge classes) are first asked to the reasoner on
    the KB as it is; then, for every scenario, the KB with the scenario's weights is written and solved
    with sdf_fuzzy.solve, which answers all the queries of the snapshot in one batch.

    Args:
        task: (key, snapshot, scenarios): "2021" or "app5", the snapshot name, and the list of scenarios
            (see scenario_kb()).

    Returns:
        (key, snapshot, bridge degrees {bridge class: degree}, degrees): the degrees are one list per
        scenario with the answers to the queries of QUERIED[key], None where the KB was inconsistent.
    """
    key, name, scenarios = task
    wd = WORK / key / name
    kb_path, _ = sf.build_kb([sf.snapshot(name)], wd, analyst_axioms(key))
    base = kb_path.read_text()
    defs = parse_definitions(base)
    bridges = sorted(
        {
            c
            for d in defs.values()
            for c in d["components"]
            if c not in CONCEPTS.values()
        }
    )
    res, _ = sf.solve(kb_path, [f"(min-instance? {name} {b})" for b in bridges], wd)
    mu = {b: r["value"] or 0.0 for b, r in zip(bridges, res)}
    stripped = strip_materialised(base, defs)
    queries = [f"(min-instance? {name} {NAME[k]})" for k in QUERIED[key]]
    scenario_path = wd / "results" / "kb_scenario.fdl"
    degrees = []
    for scenario in scenarios:
        scenario_path.write_text(scenario_kb(stripped, defs, scenario))
        res, _ = sf.solve(scenario_path, queries, wd)
        degrees.append([r["value"] for r in res])
    return key, name, mu, degrees


def groups(n21):
    """
    The three economic groups of Application 3, as rows of the 2021 snapshots.

    Group membership is crisp; it is read from the answers of the reasoner in Application 3 (degree 1 or
    0). "Other high income" is the high-income group without the euro area, as in the paper.

    Args:
        n21: Names of the 31 complete 2021 snapshots, in the order of the rows.

    Returns:
        {"euro area" | "other high income" | "middle income": list of row indices}.
    """
    g = {}
    for r in results("app3"):
        q = r["query"].split()
        if q[4] in (
            "EuroAreaTerritory",
            "HighIncomeTerritory",
            "MiddleIncomeTerritory",
        ):
            g.setdefault(q[4], set())
            if (r["value"] or 0.0) > 0.5:
                g[q[4]].add(q[1])
    out = {
        "euro area": g["EuroAreaTerritory"],
        "other high income": g["HighIncomeTerritory"] - g["EuroAreaTerritory"],
        "middle income": g["MiddleIncomeTerritory"],
    }
    return {k: [n21.index(n) for n in sorted(v)] for k, v in out.items()}


def countries(names):
    """
    Group snapshots by country.

    Args:
        names: Snapshot names of the form <Country>_<year>, e.g. "Portugal_2020".

    Returns:
        {country: list of the row indices of its snapshots, in the order of names}.
    """
    out = {}
    for i, n in enumerate(names):
        out.setdefault(n.rsplit("_", 1)[0], []).append(i)
    return out


def top_kept(base, X):
    """
    Test, scenario by scenario, whether the top of a ranking is preserved.

    The top is the set of snapshots that reach the highest degree with the paper's weights (degrees within
    EPS count as tied): e.g. Greece and Serbia for EconomicStress in 2021, or the peak year of a country in
    Application 5. A scenario preserves it when every top snapshot still reaches the highest degree and
    every other snapshot stays strictly below it.

    Args:
        base: Degrees with the paper's weights, shape (n_snapshots,).
        X: Degrees in the scenarios, shape (n_snapshots, n_scenarios).

    Returns:
        Boolean array (n_scenarios,): True where the top is preserved.
    """
    top = base >= base.max() - EPS
    mx = X.max(0)
    return np.all(X[top] >= mx - EPS, axis=0) & (
        X[~top].max(0, initial=-np.inf) < mx - EPS
    )


def lowest_kept(base, X):
    """
    Test, scenario by scenario, whether the order of the group means is preserved.

    With the paper's weights one group has the lowest mean (the middle-income group of Application 3) and
    some groups may be tied (the euro area and the other high-income countries for
    GreenTransitionReadiness). A scenario preserves the order when the lowest group stays strictly below
    all the others and the groups tied at baseline stay tied.

    Args:
        base: Group means with the paper's weights, shape (n_groups,).
        X: Group means in the scenarios, shape (n_groups, n_scenarios).

    Returns:
        Boolean array (n_scenarios,): True where the order is preserved.
    """
    low = int(np.argmin(base))
    ok = X[low] < np.delete(X, low, axis=0).min(0) - EPS
    for i, j in itertools.combinations(range(len(base)), 2):
        if abs(base[i] - base[j]) <= EPS:
            ok &= np.abs(X[i] - X[j]) <= EPS
    return ok


def reversed_pairs(base, X):
    """
    Share of the pairs of snapshots that a scenario orders the other way round than the baseline.

    Only the pairs with different degrees at baseline count, and a pair is reversed only when the scenario
    orders it strictly the other way (the normalised Kendall distance between the two rankings). A pair
    that becomes tied is not reversed: the reasoner answers with a fixed number of decimals (4 here, see
    main()), so with very small weights different degrees can come out equal, whereas rounding never
    reverses an order. 0 means that the ranking is never reversed. The degrees are rounded to 12 decimals
    so that floating-point noise does not create spurious ties or reversals.

    Args:
        base: Degrees with the paper's weights, shape (n_snapshots,).
        X: Degrees in the scenarios, shape (n_snapshots, n_scenarios).

    Returns:
        Array (n_scenarios,) of shares in [0, 1]; NaN if every degree is equal at baseline.
    """
    i, j = np.triu_indices(len(base), 1)
    sb = np.sign(np.round(base[i], 12) - np.round(base[j], 12))
    sx = np.sign(np.round(X[i], 12) - np.round(X[j], 12))
    with np.errstate(invalid="ignore", divide="ignore"):
        return (sx * sb[:, None] < 0).sum(0) / np.abs(sb).sum()


def conclusions(b, d, grp, n5):
    """
    Test, scenario by scenario, the conclusions of the paper that depend on the weights.

    These are the rows of Table tab:sensitivity. Each conclusion is stated as a property of the baseline
    (the paper's weights) that a scenario must preserve, without naming territories, so that the code
    follows the data:
    - App1, EconomicStress: the territories of highest degree in 2021 remain the only ones at the top
      (Greece and Serbia);
    - App1: BroadSocioEconomicStress >= EconomicStress for every 2021 territory;
    - App3, GreenTransitionReadiness and SustainableEconomicPerformance: the order of the means of the three
      economic groups (lowest group, ties) is preserved;
    - App5, EconomicStress: every country keeps its peak year (2020 for the four countries that have a
      single peak);
    - App5, Recovery: the snapshots of highest degree remain the only ones at the top (Italy and Portugal,
      2021-2022).

    Args:
        b: Degrees with the paper's weights, {"2021" | "app5": {short name: array (n_snapshots, 1)}}.
        d: Degrees in the scenarios, same structure with one column per scenario.
        grp: Economic groups, as returned by groups().
        n5: Names of the snapshots of Application 5.

    Returns:
        {conclusion: boolean array (n_scenarios,)}: True where the conclusion holds.
    """

    def means(x):
        """
        Mean degree of every economic group.

        Args:
            x: Degrees of the 2021 snapshots, shape (n_snapshots, n_scenarios).

        Returns:
            Array (n_groups, n_scenarios), groups in the order of grp.
        """
        return np.array([x[g].mean(0) for g in grp.values()])

    return {
        "App1 ES: territories of highest degree": top_kept(
            b["2021"]["ES"][:, 0], d["2021"]["ES"]
        ),
        "App1 BSES >= ES on every territory": np.all(
            d["2021"]["BSES"] >= d["2021"]["ES"] - EPS, axis=0
        ),
        "App3 GTR: order of the group means": lowest_kept(
            means(b["2021"]["GTR"])[:, 0], means(d["2021"]["GTR"])
        ),
        "App3 SEP: order of the group means": lowest_kept(
            means(b["2021"]["SEP"])[:, 0], means(d["2021"]["SEP"])
        ),
        "App5 ES: peak year of every country": np.all(
            [
                top_kept(b["app5"]["ES"][i, 0], d["app5"]["ES"][i])
                for i in countries(n5).values()
            ],
            axis=0,
        ),
        "App5 Recovery: snapshots of highest degree": top_kept(
            b["app5"]["Rec"][:, 0], d["app5"]["Rec"]
        ),
    }


def peak_thresholds(mu5, n5, es):
    """
    Derive from the data when the EconomicStress peak of a country moves to another year.

    For a country with a single peak year p, another year y overtakes it when
    sum_c w_c (mu_c(p) - mu_c(y)) <= 0, with c the components of EconomicStress and mu_c their degrees
    (returned by the reasoner). When the peak year is higher in exactly one component a and lower in
    exactly one component b, the condition reads w_a / w_b <= t, with
    t = (mu_b(y) - mu_b(p)) / (mu_a(p) - mu_a(y)). For example, in Portugal 2020 has full economic decline
    but an unemployment degree of 0.22, while 2015 has full unemployment and no decline: 2020 stays the
    peak only while w_EconomicDecline / w_HighUnemployment > 0.78. Years that are not higher than the peak
    in any component can never overtake it and are skipped; a pair of any other kind would fail the
    unpacking, so that a new case cannot go unnoticed.

    Args:
        mu5: Degrees of the bridge classes of the snapshots of Application 5, {bridge: array}.
        n5: Names of these snapshots.
        es: Definition of EconomicStress (parse_definitions()).

    Returns:
        {"a / b": (t, "peak vs year")}: for every ratio of two weights, the largest threshold over all
        countries and years (the binding one) and the pair of snapshots that gives it.
    """
    comps, w0 = es["components"], es["weights"]
    X = np.column_stack([mu5[c] for c in comps])
    out = {}
    for idx in countries(n5).values():
        v = X[idx] @ w0
        if (
            np.sum(v >= v.max() - EPS) > 1
        ):  # no single peak year (e.g. ES = 0 in every year)
            continue
        p = idx[int(np.argmax(v))]
        for i in idx:
            dx = X[p] - X[i]
            if (dx < -EPS).any():
                (a,), (b,) = np.flatnonzero(dx > EPS), np.flatnonzero(dx < -EPS)
                key, t = f"{comps[a]} / {comps[b]}", -dx[b] / dx[a]
                if t > out.get(key, (-1.0,))[0]:
                    out[key] = (t, f"{n5[p]} vs {n5[i]}")
    return out


def country(n):
    """
    Country of a snapshot, as written in the tables.

    Args:
        n: Snapshot name <Country>_<year>, e.g. "Republic_of_Moldova_2021".

    Returns:
        The country with spaces, e.g. "Republic of Moldova".
    """
    return n.rsplit("_", 1)[0].replace("_", " ")


def and_list(xs):
    """
    Join names into an English list, as written in the tables.

    Args:
        xs: Names; repeated names are dropped and the first occurrence fixes the order.

    Returns:
        "A", "A and B" or "A, B and C".
    """
    xs = list(dict.fromkeys(xs))
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def pct(v):
    """
    Format the share of scenarios in which a conclusion holds, as written in Table tab:sensitivity.

    Args:
        v: Share of the scenarios, in [0, 1].

    Returns:
        "100" if the conclusion holds in every scenario, "$>$99" if it holds in at least 99.5% of them but
        not in all, otherwise the percentage rounded to an integer.
    """
    return "100" if v == 1 else "$>$99" if v >= 0.995 else f"{100 * v:.0f}"


def write_tables(out, base, n21, n5, grp, fails):
    """
    Write the two comparative tables of the sensitivity analysis into tables/.

    sensitivity.tex is the body of Table tab:sensitivity: one row per conclusion, with the share of
    scenarios in which it holds for each lambda (from the smallest move of the weights to arbitrary
    weights) and the condition under which it fails ("never" when it holds in every scenario, "not
    derived" if it fails but main() derived no condition for it). The wording of the conclusions is
    generated from the baseline: the territories at the top, the order of the groups, the peak year, the
    snapshots of highest Recovery.

    sensitivity_degrees.tex compares the degrees of the scenarios with the baseline, for each concept and
    lambda: the widest 5-95% band of the degree of a snapshot (how much the levels move) and the largest
    share of pairs of snapshots whose order is reversed (0 = the ranking is never reversed).

    Args:
        out: Results of main(), with the keys "shares" and "degrees".
        base: Degrees with the paper's weights, as in conclusions().
        n21: Names of the 2021 snapshots.
        n5: Names of the snapshots of Application 5.
        grp: Economic groups, as returned by groups().
        fails: {conclusion: LaTeX text of its failure condition}, for the conclusions that can fail.
    """
    es = base["2021"]["ES"][:, 0]
    top = [country(n21[i]) for i in np.flatnonzero(es >= es.max() - EPS)]

    def order(k):
        """
        Describe the order of the group means of a concept with the paper's weights.

        Args:
            k: Short name of the concept, "GTR" or "SEP".

        Returns:
            The text of the conclusion: the tied groups and the lowest group, e.g.
            "GTR: euro area $=$ other high income; middle income lowest".
        """
        m, g = [base["2021"][k][x, 0].mean() for x in grp.values()], list(grp)
        ties = [
            f"{g[i]} $=$ {g[j]}"
            for i, j in itertools.combinations(range(len(g)), 2)
            if abs(m[i] - m[j]) <= EPS
        ]
        return f"{k}: " + "; ".join(ties + [f"{g[int(np.argmin(m))]} lowest"])

    peaks = {}
    for idx in countries(n5).values():
        v = base["app5"]["ES"][idx, 0]
        if np.sum(v >= v.max() - EPS) == 1:
            peaks[country(n5[idx[0]])] = n5[idx[int(np.argmax(v))]].rsplit("_", 1)[1]
    years = sorted(set(peaks.values()))
    rec = base["app5"]["Rec"][:, 0]
    best = [n5[i] for i in np.flatnonzero(rec >= rec.max() - EPS)]
    ry = sorted({n.rsplit("_", 1)[1] for n in best})
    number = {2: "two", 3: "three", 4: "four", 5: "five"}
    rows = [
        (
            "1",
            f"{and_list(top)} have the highest ES, strictly above every other territory",
            "App1 ES: territories of highest degree",
        ),
        (
            "",
            "BSES $\\geq$ ES for every territory",
            "App1 BSES >= ES on every territory",
        ),
        ("3", order("GTR"), "App3 GTR: order of the group means"),
        ("", order("SEP"), "App3 SEP: order of the group means"),
        (
            "5",
            (
                f"ES peaks in {years[0]} in all {number.get(len(peaks), len(peaks))} countries"
                if len(years) == 1
                else "ES keeps the peak year of every country"
            ),
            "App5 ES: peak year of every country",
        ),
        (
            "",
            f"\\cpt{{Recovery}} maximal only for {and_list(country(n) for n in best)}, "
            + (ry[0] if len(ry) == 1 else f"{ry[0]}--{ry[-1]}"),
            "App5 Recovery: snapshots of highest degree",
        ),
    ]
    lines = [
        "\\begin{tabularx}{\\textwidth}{c>{\\raggedright\\arraybackslash\\hsize=1.1\\hsize}Xc"
        ">{\\raggedright\\arraybackslash\\hsize=0.9\\hsize}X}",
        "\\toprule",
        " & & \\textbf{Weights} & \\\\",
        "\\textbf{App.} & \\textbf{Conclusion stated in the paper} & \\boldmath$\\lambda="
        + "/".join(f"{x:g}" for x in LAMBDAS)
        + "$ & \\textbf{Fails when}\\\\",
    ]
    for app, text, key in rows:
        sh = [out["shares"][a][key] for a in LAMBDAS]
        lines += ["\\midrule"] * bool(app) + [
            f"{app} & {text} & {'/'.join(pct(v) for v in sh)} & "
            f"{'never' if min(sh) == 1 else fails.get(key, 'not derived')}\\\\"
        ]
    lines += ["\\bottomrule", "\\end{tabularx}"]
    deg = [
        "% degrees of the random scenarios compared with the baseline -- widest 5-95% band of a snapshot's degree and largest share (%) of pairs of snapshots reversed",
        "\\begin{tabularx}{\\textwidth}{llCCCCCC}",
        "\\toprule",
        " & & "
        + " & ".join(f"\\multicolumn{{2}}{{c}}{{$\\lambda={x:g}$}}" for x in LAMBDAS)
        + "\\\\",
        "\\cmidrule(lr){3-4}\\cmidrule(lr){5-6}\\cmidrule(lr){7-8}",
        "\\textbf{Concept} & \\textbf{Snapshots}"
        + " & band & rev.\\,(\\%)" * len(LAMBDAS)
        + "\\\\",
    ]
    for key, ks in REPORT.items():
        deg.append("\\midrule")
        for k in ks:
            cells = [
                f"{r['widest 5-95% band']:.3f} & "
                + (
                    "n/a"
                    if r["max reversed pairs"] is None
                    else f"{100 * r['max reversed pairs']:.1f}"
                )
                for r in (out["degrees"][f"{key} {k}"][a] for a in LAMBDAS)
            ]
            where = f"2021 ({len(n21)})" if key == "2021" else f"App.~5 ({len(n5)})"
            deg.append(f"{LABEL[k]} & {where} & " + " & ".join(cells) + "\\\\")
    deg += ["\\bottomrule", "\\end{tabularx}"]
    TABLES.mkdir(exist_ok=True)
    (TABLES / "sensitivity.tex").write_text("\n".join(lines) + "\n")
    (TABLES / "sensitivity_degrees.tex").write_text("\n".join(deg) + "\n")


def main():
    """
    Run the whole analysis on the reasoner and write results/sensitivity.json and the two tables.

    1. Build the scenarios: the paper's weights w0; N_DRAWS random weight vectors u per concept, uniform
       over all the vectors of non-negative weights summing to 1 (Dirichlet(1, ..., 1): independent
       exponential variables divided by their sum; dividing uniform or half-normal variables instead
       would favour weights close to each other); for each lambda, the scenarios
       w = (1 - lambda) w0 + lambda u, which keep a share 1 - lambda of every paper's weight and
       redistribute the rest at random. lambda = 1 gives arbitrary weights, e.g. (0.3, 0.5, 0.1, 0.1)
       for a vector whose paper's weights are (0.1, 0.2, 0.4, 0.3). The same vectors u serve every
       lambda, so that the columns of the tables differ only by the size of the move. Then leave-one-out
       (one component of a weighted sum at weight 0, the others rescaled to sum 1) and the weighted sums
       replaced by non-compensatory operators.
    2. Solve every scenario with the reasoner on the single-snapshot slice of each of the 31 + 39
       snapshots, in parallel (solve_snapshot()), and check that the baseline reproduces the degrees of
       the applications in results/app*.json.
    3. Derive from the degrees of the components, also returned by the reasoner, the conditions under which
       the conclusions can fail: the only stress component active in 2021 (BSES >= ES then holds iff the
       first OWA weight of BSES is at least the weight of that component in ES, and the territories of
       highest ES can only lose their lead when its weight is so small that their degrees coincide at the
       decimals of the reasoner's answers), the binding ratio of
       weights for the ES peaks (peak_thresholds()) and, for the order of the SEP group means, the exact
       linear condition with its approximation by a ratio of two weights.
    4. For each lambda, count the share of the draws in which each conclusion holds, check on every draw
       that the failure conditions are exact, and measure how far the degrees and the rankings move from
       the baseline; record the conclusions lost in each leave-one-out scenario and the largest degree of
       the stress concepts under the non-compensatory operators.
    """
    t0 = time.time()
    n21, n5 = snapshots("app1"), snapshots("app5")
    grp = groups(n21)
    spec = parse_definitions(
        (REPO / "work" / "app4" / "results" / "kb.fdl").read_text()
    )

    # 1. scenarios: weights written as the decimals the reasoner reads, and their values
    scenarios, kinds, used = [], [], []

    def add(kind, weights=None, ops=None):
        """
        Append a scenario: the paper's weights, replaced by the given ones, and optional operators.

        Args:
            kind: Label of the scenario: "baseline", a lambda, "<component> dropped from <concept>", or an
                operator.
            weights: {short name: weight vector} replacing the paper's weights of the given concepts.
            ops: {short name: operator} replacing the operator of the given weighted sums.
        """
        w = {k: spec[k]["weights"] for k in CONCEPTS} | (weights or {})
        strs = {k: written(v) for k, v in w.items()}
        scenarios.append({"weights": strs, "ops": ops or {}})
        kinds.append(kind)
        used.append({k: np.array(v, dtype=float) for k, v in strs.items()})

    add("baseline")
    rng = np.random.default_rng(SEED)
    u = {
        k: rng.dirichlet(np.ones(len(spec[k]["weights"])), size=N_DRAWS)
        for k in CONCEPTS
    }
    for lam in LAMBDAS:
        for i in range(N_DRAWS):
            add(
                lam,
                {k: (1 - lam) * spec[k]["weights"] + lam * u[k][i] for k in CONCEPTS},
            )
    for k in WSUMS:
        for j, comp in enumerate(spec[k]["components"]):
            w = np.where(
                np.arange(len(spec[k]["weights"])) == j, 0.0, spec[k]["weights"]
            )
            add(f"{comp} dropped from {k}", {k: w / w.sum()})
    for op in ("w-sum-zero", "l-and", "g-and"):
        add(op, ops={k: op for k in WSUMS})

    # 2. every scenario on the single-snapshot slice of every snapshot, solved by the reasoner
    tasks = [("2021", n, scenarios) for n in n21] + [("app5", n, scenarios) for n in n5]
    names = {"2021": n21, "app5": n5}
    deg = {
        key: {k: np.zeros((len(names[key]), len(scenarios))) for k in QUERIED[key]}
        for key in names
    }
    mu = {key: {} for key in names}
    no_answer = {}
    with multiprocessing.Pool(WORKERS) as pool:
        for done, (key, name, m, values) in enumerate(
            pool.imap_unordered(solve_snapshot, tasks, chunksize=1), 1
        ):
            row = names[key].index(name)
            for b, v in m.items():
                mu[key].setdefault(b, np.zeros(len(names[key])))[row] = v
            for s, vals in enumerate(values):
                for k, v in zip(QUERIED[key], vals):
                    if (
                        v is None
                    ):  # inconsistent KB: no positive degree entailed (as sdf_fuzzy.value)
                        no_answer[str(kinds[s])] = no_answer.get(str(kinds[s]), 0) + 1
                    deg[key][k][row, s] = v or 0.0
            print(
                f"{done}/{len(tasks)} {key} {name} ({time.time() - t0:.0f} s)",
                flush=True,
            )

    out = {
        "fuzzy-dl-owl2": importlib.metadata.version("fuzzy-dl-owl2"),
        "seed": SEED,
        "n_draws": N_DRAWS,
        "lambdas": list(LAMBDAS),
        "scenarios": len(scenarios),
        "queries without answer (inconsistent KB), by scenario": no_answer,
    }
    base = {key: {k: deg[key][k][:, [0]] for k in QUERIED[key]} for key in names}
    diffs = []
    for app, key in (
        ("app1", "2021"),
        ("app3", "2021"),
        ("app4", "2021"),
        ("app5", "app5"),
    ):
        short = {NAME[k]: k for k in QUERIED[key]}
        for r in results(app):
            q = r["query"].split()
            if q[2] == "instance" and q[4] in short and q[-1] == ">=":  # min-instance?
                diffs.append(
                    abs(base[key][short[q[4]]][names[key].index(q[1]), 0] - r["value"])
                )
    out["baseline_vs_applications"] = {"n": len(diffs), "max_abs_diff": max(diffs)}

    # 3. failure conditions, derived from the degrees of the components returned by the reasoner
    es, sep = spec["ES"]["components"], spec["SEP"]["components"]
    active = [
        c
        for c in sorted(set(es) | set(spec["BSES"]["components"]))
        if mu["2021"][c].max() > 0
    ]
    assert (
        len(active) == 1
    )  # then BSES = w1 * mu and ES = w_active * mu: BSES >= ES iff w1 >= w_active
    # the reasoner rounds its answers to NUMBER_DIGITS decimals, which fuzzy-dl-owl2 derives from the
    # epsilon of CONFIG.ini (|log10(epsilon) - 1|: 4 for epsilon = 0.001); since ES = w_active * mu in 2021,
    # the territories of highest ES can only lose their strict lead when w_active times the gap to the
    # next territory falls below that precision
    cfg = configparser.ConfigParser()
    cfg.read(REPO / "CONFIG.ini")
    digits = round(abs(math.log10(cfg.getfloat("DEFAULT", "epsilon")) - 1))
    m21 = mu["2021"][active[0]]
    top21 = m21 >= m21.max() - EPS
    t_top = 10.0**-digits / (m21.max() - m21[~top21].max())
    ((ratio, (t_peak, pair)),) = peak_thresholds(mu["app5"], n5, spec["ES"]).items()
    a, b = (es.index(c) for c in ratio.split(" / "))
    # the group with the lowest mean of SEP at baseline (middle income in the paper)
    sep_means = {g: base["2021"]["SEP"][rows, 0].mean() for g, rows in grp.items()}
    low = min(sep_means, key=sep_means.get)
    lin = {
        g: {
            c: float(mu["2021"][c][grp[low]].mean() - mu["2021"][c][grp[g]].mean())
            for c in sep
        }
        for g in grp
        if g != low
    }
    # the SEP order fails iff sum_c w_c lin[g][c] >= 0 for some g; approximated by the ratio of its two
    # dominant components, w_neg / w_pos <= lin[pos] / -lin[neg]
    approx = max(
        (
            lin[g][max(lin[g], key=lin[g].get)] / -lin[g][min(lin[g], key=lin[g].get)],
            min(lin[g], key=lin[g].get),
            max(lin[g], key=lin[g].get),
        )
        for g in lin
    )
    out["fails_when"] = {
        "App1 ES: territories of highest degree": f"only if weight of {active[0]} in ES < {t_top} "
        f"(degrees equal to {digits} decimals)",
        "App1 BSES >= ES on every territory": f"first OWA weight of BSES < weight of {active[0]} in ES",
        "App5 ES: peak year of every country": {
            "ratio": ratio,
            "at most": t_peak,
            "binding": pair,
        },
        "App3 SEP: order of the group means": {
            "lowest group": low,
            "fails iff sum_c w_c d_c >= 0 for some group, d": lin,
            "approximately": {
                "ratio": f"{approx[1]} / {approx[2]}",
                "at most": approx[0],
            },
        },
    }

    # 4. shares of the draws, exactness of the failure conditions, movement of degrees and rankings
    out["shares"], out["checks"], out["degrees"] = {}, {}, {}
    for lam in LAMBDAS:
        cols = [i for i, kind in enumerate(kinds) if kind == lam]
        d = {key: {k: deg[key][k][:, cols] for k in QUERIED[key]} for key in names}
        c = conclusions(base, d, grp, n5)
        out["shares"][lam] = {k: float(v.mean()) for k, v in c.items()}
        w = {k: np.array([used[i][k] for i in cols]) for k in CONCEPTS}
        wr = w["SEP"][:, sep.index(approx[1])] / w["SEP"][:, sep.index(approx[2])]
        out["checks"][lam] = {
            "ES top fails only below the precision threshold": bool(
                np.all(
                    w["ES"][
                        ~c["App1 ES: territories of highest degree"],
                        es.index(active[0]),
                    ]
                    < t_top
                )
            ),
            "BSES >= ES fails exactly as stated": bool(
                np.array_equal(
                    ~c["App1 BSES >= ES on every territory"],
                    w["BSES"][:, 0] < w["ES"][:, es.index(active[0])],
                )
            ),
            "ES peak fails exactly as stated": bool(
                np.array_equal(
                    ~c["App5 ES: peak year of every country"],
                    w["ES"][:, a] / w["ES"][:, b] <= t_peak,
                )
            ),
            "SEP order: share of draws misclassified by the approximate ratio": float(
                np.mean(~c["App3 SEP: order of the group means"] != (wr <= approx[0]))
            ),
        }
        for key, ks in REPORT.items():
            for k in ks:
                q05, q95 = np.quantile(d[key][k], [0.05, 0.95], axis=1)
                rev = reversed_pairs(base[key][k][:, 0], d[key][k])
                out["degrees"].setdefault(f"{key} {k}", {})[lam] = {
                    "widest 5-95% band": float((q95 - q05).max()),
                    "max reversed pairs": (
                        float(np.nanmax(rev)) if np.isfinite(rev).any() else None
                    ),
                }
    out["leave_one_out"] = {}
    out["non_compensatory_max_stress"] = {}
    for i, kind in enumerate(kinds):
        if not isinstance(kind, str) or kind == "baseline":
            continue
        d = {key: {k: deg[key][k][:, [i]] for k in QUERIED[key]} for key in names}
        if kind in ("w-sum-zero", "l-and", "g-and"):
            out["non_compensatory_max_stress"][kind] = max(
                float(d[key][k].max())
                for key in names
                for k in ("BNS", "ES", "SDS", "SA")
                if k in d[key]
            )
        elif failed := [
            x for x, v in conclusions(base, d, grp, n5).items() if not v[0]
        ]:
            out["leave_one_out"][kind] = failed
    out["seconds"] = round(time.time() - t0)

    (REPO / "results" / "sensitivity.json").write_text(json.dumps(out, indent=1))

    def sym(c):
        """
        LaTeX symbol of the weight of a component, as written in Table tab:sensitivity.

        Args:
            c: Component concept, a key of ABBR, e.g. "TerritoryWithHighUnemployment".

        Returns:
            E.g. "w_{\\mathrm{HU}}".
        """
        return f"w_{{\\mathrm{{{ABBR[c]}}}}}"

    # each condition followed, in brackets, by the value of the same quantities with the paper's weights
    w0 = {k: spec[k]["weights"] for k in CONCEPTS}
    i_sep = [sep.index(c) for c in approx[1:]]
    fails = {
        "App1 ES: territories of highest degree": f"only if ${sym(active[0])} < {t_top:.3f}$, "
        f"degrees tied at {digits} decimals (${w0['ES'][es.index(active[0])]:g}$)",
        "App1 BSES >= ES on every territory": f"first OWA weight of BSES $< {sym(active[0])}$ "
        f"(${w0['BSES'][0]:g}$, ${w0['ES'][es.index(active[0])]:g}$)",
        "App5 ES: peak year of every country": f"${sym(es[a])}/{sym(es[b])} \\leq {t_peak:.2f}$, "
        f"{country(pair.split(' vs ')[0])} (${w0['ES'][a] / w0['ES'][b]:.2f}$)",
        "App3 SEP: order of the group means": f"${sym(approx[1])}/{sym(approx[2])} \\lesssim {approx[0]:.2f}$ "
        f"(${w0['SEP'][i_sep[0]] / w0['SEP'][i_sep[1]]:.2f}$)",
    }
    write_tables(out, base, n21, n5, grp, fails)
    print(
        json.dumps(
            {
                k: out[k]
                for k in ("baseline_vs_applications", "shares", "checks", "seconds")
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
