# SDF reasoning under vagueness

Reproducible fuzzy-ontology reasoning pipeline over Sustainable Development Goal data, and the
five geopolitical applications of the companion paper (*Fuzzy Ontology Reasoning over
Sustainable Development Data*). Everything is plain Python; the only dependencies are
[`fuzzy-dl-owl2`](https://github.com/SDF-Unipa/fuzzy_dl_owl2) 1.0.30 (with `pyowl2` 1.0.9, the releases used in
the paper; 1.0.35 and 1.0.36 return the same answers), `rdflib`, and a MILP
solver supported by the library (Gurobi 13.0.2 in the reference runs).

## Ontology

The pipeline reasons over the import closure of the SDF fuzzy OWL 2 ontology, five RDF/XML
modules distributed separately (never through this repository):

| Module | Content |
| ------ | ------ |
| `SDF_ext.owl` | schema: TBox/RBox and the fuzzy layer (Fuzzy OWL 2 annotations) |
| `SDF_individuals.owl` | UNECE SDG observations |
| `SDF_territories.owl` | country-year snapshots with the six features and materialised degrees |
| `SDF_subjects.owl` | geopolitical layer: subjects, economies, distances |
| `SDF_fuzzy_annotated.owl` | documentation annotations (imports the other four) |

There are two ways to reproduce the results:

1. **From the ontology** — point the pipeline at the directory containing the five files with
   the `SDF_ONTOLOGY_DIR` environment variable (default: two directories above this one); the
   first run builds the SQLite index (`work/index.db`, ~5 minutes).
2. **From the prebuilt index** — download `index.db.zst` from the latest release on the
   [releases page](https://github.com/SDF-Unipa/sdf_reasoning_under_vagueness/releases) and
   unpack it into `work/`:

   ```sh
   zstd -d index.db.zst -o work/index.db
   ```

   The index embeds the schema module, so the whole pipeline runs from it alone, with no
   ontology file on disk.

Index versions:

| Release | Index | Content |
| ------ | ------ | ------ |
| v1.0.0 | `index.db.zst` | Ontology of 4 September 2026 (first submission of the paper). |
| v1.0.1 | `index_v101.db.zst` | Ontology of 28 September 2026 (second submission of the paper). |
| v1.0.2 | `index.db.zst` | Ontology of 24 September 2026 (revised submission): declared `referenceYear`, real distance values with the crisp `sharesBorder` flag, trapezoidal distance concepts. |

## Layout

| File | Role |
| ------ | ------ |
| `sdf_index.py` | Builds `work/index.db`, the SQLite index of the import closure. |
| `sdf_fuzzy.py` | The pipeline: snapshot selection, slice extraction, OWL 2 → fuzzyDL translation, query solving, shared driver. |
| `app1_profiling.py` … `app5_trajectories.py` | The five applications; one self-contained script each. |
| `sensitivity.py` | The weight-sensitivity analysis of the paper (Section 5.6), computed by the reasoner; run after the applications. |
| `CONFIG.ini` | Settings read by `fuzzy-dl-owl2` from the working directory (copied next to every generated KB). |
| `work/` | Generated (git-ignored): the index, the per-application working directories (`slice.owl`, `results/kb.fdl`, `kb_query.fdl`) and those of the sensitivity analysis (`work/sens/`). |
| `results/` | One JSON report per application, and `sensitivity.json` — the reference values of the paper (rerunning overwrites them). |
| `tables/` | The LaTeX tables of the paper, written by the applications and by `sensitivity.py` (rerunning overwrites them). |
| `listings/` | The listings of the paper (fuzzyDL, configuration, SQL and Python excerpts). |

## The SQLite index (`sdf_index.py`)

Parsing the whole closure with `rdflib` (4.5 M triples, ~1 GB of RDF/XML) takes minutes, so it is
done once: `sdf_index.build()` parses the five modules and writes four tables:

- `modules(file, role)` — role of each module, derived from its declarations:
  `schema` (classes/properties/datatypes, no individual), `abox` (declares individuals),
  `annotations` (neither);
- `individuals(iri)` — the 420,067 named individuals;
- `stmt(s, p, o, lit, dt, lang)` — the 4.2 M statements whose subject is a named individual
  (object IRI, or literal value with datatype and language);
- `axiom_ann(s, p, o, prop, value)` — the 56,944 `owl:Axiom` reifications, i.e. the materialised
  membership degrees of the graded assertions;
- `schema_files(file, xml)` — the RDF/XML source of the schema modules, embedded so that slice
  extraction works from the index alone.

The database (`work/index.db`, ~2.4 GB) is created on first use (`sdf_index.connect()`); building
it takes about five minutes on a laptop. Delete the file to force a rebuild after the ontology
changes.

## The pipeline (`sdf_fuzzy.py`)

1. **Selection** — `select_snapshots(year)` returns the country--year `TerritorialSystem`
   snapshots that carry all six features (poverty, unemployment, growth, food insecurity,
   digital access, clean-energy access): one SQL `GROUP BY` on `stmt`. `snapshot(name)` and
   `country(name)` build full IRIs.
2. **Slice** — `build_slice(individuals, out)` writes a self-contained OWL 2 file: the schema
   modules parsed in full (with three sanitisations: `owl:imports` removed,
   `rdf:PlainLiteral` ranges → `xsd:string`, `Class(IRI)` inside Fuzzy OWL 2 labels → local
   names), plus every statement of the selected individuals and of the individuals they
   reference (one hop — only *selected* individuals pull their neighbours), plus the
   `owl:Axiom` annotations carrying the degrees (without them the translator would assert
   degree 1.0). Local names that are not valid fuzzyDL identifiers are renamed (`fdl_safe`,
   reversible map in the returned stats). Serialised as plain RDF/XML (`pretty-xml` may
   duplicate RDF list cells).
3. **Translation** — `build_kb(individuals, workdir, axioms, patches=(), prune=False)` runs
   `build_slice`, then `FuzzyOwl2ToFuzzyDL` on the slice (this dominates the running time), and
   appends the analyst `axioms` (a string in fuzzyDL syntax) to `results/kb.fdl`.
   `patches` are `(old, new)` text substitutions applied to the translated KB (a general
   mechanism, not used by the applications); `prune=True` calls `prune_slice`, which drops the
   `Cluster_*` membership records and `isElementOf` links (24–35 k triples) that selected
   countries would otherwise bring along, multiplying the translation time. The materialised
   degrees are kept in the KB: they pin the answers of the bridge-class and composite concepts
   queried by the applications (for defined concepts the reasoner's own expansion can return
   0.0 — see the notes below).
4. **Solving** — `solve(kb, queries, workdir)` appends the query lines to a copy of the KB
   (`kb_query.fdl`), parses it once with `DLParserFast`, calls `solve_kb()`, then solves each
   query (one MILP each). `solve` pins the MILP big-M to 10⁶: with the provider default kept
   by fuzzy-dl-owl2 1.0.30 (~2.1·10¹²) the coefficient `M + n` loses ~10⁻⁴ of precision and a
   graded assertion equal to the exact degree (e.g. 0.8 for right-shoulder(2, 5) at 4.4) makes
   the whole KB inconsistent; on these KBs the values actually constrained are the
   datatype-restriction thresholds and the fuzzy-function breakpoints (max 1000, the
   `LongDistance` threshold), so 10⁶ is ample — the value fuzzy-dl-owl2 >= 1.0.35 derives by
   itself (`KnowledgeBase.adapt_big_m`: 10·1000 = 10⁴, floored at 10⁶). Returns one record per
   query: `{"query", "value", "seconds"}`; `value` is `None` when the KB is inconsistent for
   that query (read it as "no positive degree entailed": `value(results, i)` maps it to 0.0).
5. **Driver** — `run(name, individuals, axioms, queries, …)` chains the steps, saves
   `results/<name>.json` (slice/translation statistics and per-query values and times), writes
   the LaTeX tables into `tables/` in the repository root, and prints a summary.

`CONFIG.ini` keys: `epsilon` (rounding of query answers), `milpProvider` (`gurobi`),
`owlAnnotationLabel = fuzzyLabel` (the Fuzzy OWL 2 annotation property of the SDF schema),
`maxIndividuals = -1`, `debugPrint = False`.

## The applications

Every script has the same structure: docstring with the question, constants (countries, analyst
axioms in fuzzyDL syntax, queried concepts), a `main()` that selects the individuals, calls
`sdf_fuzzy.run(...)`, and generates the LaTeX tables directly from the results.

| Script | Question | Specifics |
| -------- | ---------- | ----------- |
| `app1_profiling.py` | Socio-economic stress of the 2021 snapshots under four aggregation policies (BNS, ES, SDS, BSES). | Reference slice: 31 snapshots, no analyst axiom. |
| `app2_borders.py` | Stress across land borders (direct neighbours vs land-reachable). | Selects the complete 2021 snapshots, the 2021 snapshots (also incomplete) of their neighbouring countries and all these countries, and reads the `Distance` individuals from the index (`border_pairs`, filtered on the crisp data property `sharesBorder` — since the index of 24 September 2026 the subjects module contains a `Distance` individual for every pair of countries) to assert one crisp `borders` link per bordering pair. The neighbourhood concepts are guarded by `Year2021`, a crisp concept defined as the datatype restriction `(= referenceYear 2021)` (the `referenceYear` data property is part of the schema since the index of 24 September 2026; earlier releases asserted it crisp on the 2021 snapshots), because `isLocationOf` reaches the snapshots of every year; `LandReachableStress` uses the transitive `hasDistance` of the schema; the trapezoidal distance concepts are queried through wrapper concepts (`ShortDistanceCheck`, `MidDistanceCheck`, `LongDistanceCheck`), since instance queries do not accept concrete concepts; `prune=True`. |
| `app3_groups.py` | Euro-area vs high-income vs middle-income readiness and performance. | Crisp group concepts asserted on the `Economy` nodes (`EuroArea`, `HighIncome`, `MiddleIncome`); countries selected for their object links; `prune=True`. |
| `app4_analyst.py` | Analyst-defined concepts, the hedge `very`, OWA at query time, graded TBox checks. | Mixes `min-instance?`, `min-subs?` and `max-sat?` in one batch. |
| `app5_trajectories.py` | Trajectories 2015–2023 of five southern-European countries. | Selects the complete snapshots of every year; `Recovery = SEP ⊓ ¬ES`. |

## The sensitivity analysis (`sensitivity.py`)

Section 5.6 and Tables `tab:sensitivity` and `tab:sensitivity_degrees` of the paper: how the conclusions
of the applications depend on the aggregation weights. All the degrees are computed by the reasoner. A
scenario gives new weights to the eight weight vectors of the applications (the weighted sums of
BasicNeedsStress, EconomicStress, StructuralDevelopmentStress, GreenTransitionReadiness,
SustainableEconomicPerformance and InclusiveRebound; the OWA vectors of BroadSocioEconomicStress and
SocialAlarm). For every scenario and every snapshot:

1. the single-snapshot slice of the snapshot is translated by the pipeline (`build_kb`), with the
   analyst axioms of Application 4 (2021 snapshots) or 5;
2. the new weights replace the paper's weights in the definitions of these concepts in the fuzzyDL
   knowledge base (all eight on the 2021 slices; the slices of Application 5 do not contain
   InclusiveRebound and SocialAlarm), and the degrees of these concepts materialised in the ontology are
   removed (the reasoner would return them as floors; the degrees of the bridge classes, which do not
   depend on the weights, stay);
3. `solve` asks `min-instance?` for the concepts on the snapshot.

None of these concepts traverses a role, so single-snapshot slices give the same degrees as the
31-snapshot slice at a fraction of the cost (a few hundredths of a second per query instead of half a
second). With the paper's weights the procedure reproduces all the 396 degrees of these concepts reported
by the applications. The weights are written with the shortest decimals that read back as the drawn
floats, the last one as 1 minus the others, because fuzzy-dl-owl2 checks that the weights of an OWA
operator sum exactly to 1 and those of a weighted sum to at most 1.

The scenarios are the paper's weights w0; for every vector, 500 random weight vectors u, uniform over all
the vectors of non-negative weights summing to 1 (Dirichlet(1, ..., 1): independent exponential variables
divided by their sum; seed `20260923`), and for lambda = 0.25, 0.5 and 1 the weights
w = (1 - lambda) w0 + lambda u, which keep a share 1 - lambda of every weight of the paper and redistribute
the rest at random (lambda = 1: arbitrary weights; the same u for every lambda);
one scenario for every component of a weighted sum set to 0 (leave-one-out); the weighted sums replaced
by `w-sum-zero`, Łukasiewicz and Gödel conjunctions — 1,526 scenarios, solved on the 31 complete 2021
snapshots (Applications 1, 3 and 4) and on the 39 snapshots of Application 5 by 8 parallel processes.

The conclusions of the paper that depend on the weights are tested as properties of the baseline that a
scenario must preserve, not as lists of territories: the snapshots of highest EconomicStress in 2021,
BSES >= ES on every territory, the order of the group means of GreenTransitionReadiness and
SustainableEconomicPerformance (lowest group, ties), the peak year of EconomicStress of every country of
Application 5, the snapshots of highest Recovery. The conditions under which they fail are derived from
the degrees of the components (also asked to the reasoner) and checked on every draw. The reasoner
answers with four decimals (fuzzy-dl-owl2 derives them from `epsilon = 0.001` in `CONFIG.ini`), so with
very small weights different degrees can come out equal: rankings are therefore compared by the share of
pairs of snapshots whose order is reversed, which rounding cannot create, and the lead of the territories
of highest EconomicStress in 2021 can only be lost to such a tie, when the weight of HighUnemployment is
below 10^-4 divided by the gap to the next territory.

Outputs: `results/sensitivity.json` (shares of the draws per conclusion and lambda, failure conditions and
their checks, leave-one-out, non-compensatory operators, degree bands and reversed pairs, queries left
without answer), and the two tables of the paper, `tables/sensitivity.tex` (Table `tab:sensitivity`) and
`tables/sensitivity_degrees.tex` (Table `tab:sensitivity_degrees`). With fuzzy-dl-owl2 1.0.30, 222 of the
365 queries of the `w-sum-zero` scenario get an inconsistent KB (see the notes), so the paper reports the
non-compensatory result for the Łukasiewicz and Gödel conjunctions only.

## Running

```sh
python3 app1_profiling.py        # first run builds work/index.db (~5 min), then ~4 min
python3 sensitivity.py           # after the applications: it reads results/app{1,3,4,5}.json and work/app4/results/kb.fdl
```

No arguments. Approximate times on an Apple-silicon laptop (after the index exists): app1 ~4 min,
app2 ~12 min, app3 ~7 min, app4 ~4 min, app5 ~5 min — the OWL 2 → fuzzyDL translation and the
MILPs dominate — and about 2 h for `sensitivity.py` with 8 processes (2 h 06 min in the reference run, on a shared machine). Outputs: `results/<name>.json`
and the generated `.tex` tables.

## Notes

- All returned degrees are **lower bounds** (`min-instance?` semantics); a missing feature
  contributes 0 to a weighted sum. The applications therefore use only snapshots carrying all
  six features.
- The 2021 reference slice contains 31 snapshots (248 individuals, 12,171 triples, 2,952
  fuzzyDL statements, index of 24 September 2026).
- The paper's numbers were computed with fuzzy-dl-owl2 1.0.30 and pyowl2 1.0.9 (big-M pinned by
  `solve`); 1.0.35 and 1.0.36 return the same values on all 860 queries of the applications.
  Releases before 1.0.30 crash or return trivial bounds when several queries are answered on the
  same knowledge base, mis-handle `q-owa` concepts, and make the KB inconsistent when a feature
  appears in an equivalence with an interval of datatype restrictions. Issues of 1.0.30 fixed later, none of
  which changes an answer of the applications: wrong degrees on the falling edge of trapezoidal
  functions (1.0.31); an inconsistent KB for `min-instance?` on a `w-sum-zero` concept (1.0.32;
  222 of the 365 queries of the `w-sum-zero` scenario of `sensitivity.py`); the provider big-M of ~2.1·10¹² (up to
  1.0.32), which 1.0.33 replaces with `KnowledgeBase.adapt_big_m`, effective on these KBs since
  1.0.35 (so the pin is harmless there).
- The materialised degrees pin the answers of the bridge-class and composite concepts queried by the
  applications (for defined concepts the reasoner's own expansion can return 0.0). `not(= f n)` and
  the 0.0-expansion of a defined concept nested inside another defined concept — the `Recovery` case
  of `app5` — were fixed in 1.0.34 and do not affect the answers of the applications with 1.0.30;
  `(min-subs? EconomicStress StructuralLockInRisk)` = 1.0 in `app4` is correct: `StructuralLockInRisk` is the minimum of four
  conjuncts and `EconomicStress` is a weighted sum of three of them with weights totalling one, so the
  inclusion holds identically in every model (the other `min-subs?` answers of the same batch, 0.75 and
  0.45, close with the same formula).
- `sdf_fuzzy.value()` maps an inconsistent-KB answer to 0.0 and emits a warning, so that such
  answers are never taken silently as degrees.
