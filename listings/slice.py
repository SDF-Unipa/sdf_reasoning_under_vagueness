def build_slice(individuals, out):
    """Slice of the closure for the selected individuals, written to the OWL file `out`."""
    c = sdf_index.connect()  # the SQLite index, built on first use
    g = rdflib.Graph()
    schema = [f for (f,) in c.execute("SELECT file FROM modules WHERE role = 'schema'")]
    for f in schema:  # full TBox/RBox of the schema modules
        g.parse(ROOT / f, format="xml")
    sanitise(g)  # drop owl:imports; rdf:PlainLiteral -> xsd:string;
    # "Class(IRI)" in fuzzy labels -> local names
    queue, seen = list(individuals), set()
    while queue:  # selected individuals + 1-hop neighbourhood
        iri = queue.pop()
        if iri in seen:
            continue
        seen.add(iri)
        for p, o, lit, dt, lang in c.execute(
            "SELECT p,o,lit,dt,lang FROM stmt WHERE s=?", (iri,)
        ):
            add_statement(g, iri, p, o, lit, dt, lang)
            if o and iri in individuals and is_individual(c, o):
                queue.append(o)  # only the selected pull their neighbours
            copy_degree_annotations(
                g, c, iri, p, o
            )  # owl:Axiom with the materialised degree
    rename_unsafe_local_names(g)  # FuzzyDL identifiers only (fdl_safe)
    g.serialize(destination=str(out), format="xml")
