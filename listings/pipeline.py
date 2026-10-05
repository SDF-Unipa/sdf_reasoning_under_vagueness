import os
import shutil

    def build_kb(individuals, workdir, axioms=""):
        """Slice OWL file -> fuzzyDL KB (+ analyst axioms in fuzzyDL syntax)."""
        shutil.copy(CODE / "CONFIG.ini", workdir / "CONFIG.ini")   # read from the cwd
        owl = workdir / "slice.owl"
        stats = build_slice(individuals, owl)    # schema modules + individuals + degrees (sdf_index.py)
        os.chdir(workdir)
        from fuzzy_dl_owl2.fuzzyowl2.fuzzyowl2_to_fuzzydl import \
            FuzzyOwl2ToFuzzyDL
        FuzzyOwl2ToFuzzyDL(str(owl), "kb.fdl", base_iri=BASE).translate_owl2ontology()
        kb = workdir / "results" / "kb.fdl"
        kb.write_text(kb.read_text() + "\n# ---- analyst axioms ----\n" + axioms + "\n")
        return kb, stats

    def solve(kb, queries, workdir):
        """Append the queries to the KB and answer them."""
        kbq = workdir / "kb_query.fdl"
        kbq.write_text(kb.read_text() + "\n# ---- queries ----\n" + "\n".join(queries) + "\n")
        from fuzzy_dl_owl2.fuzzydl.parser import DLParserFast
        kb_obj, qs = DLParserFast.get_kb(str(kbq))
        kb_obj.solve_kb()
        out = []
        for q in qs:
            sol = q.solve(kb_obj)                    # one MILP per query
            out.append({"query": str(q),
                        "value": sol.get_solution() if sol.is_consistent_kb() else None})
        return out

