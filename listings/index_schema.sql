CREATE TABLE modules(file TEXT PRIMARY KEY, role TEXT);      -- 'schema' | 'abox' | 'annotations'
CREATE TABLE individuals(iri TEXT PRIMARY KEY);              -- named individuals of the closure
CREATE TABLE stmt(s TEXT, p TEXT, o TEXT,                    -- statements whose subject is an
                  lit TEXT, dt TEXT, lang TEXT);             -- individual (object IRI or literal)
CREATE TABLE axiom_ann(s TEXT, p TEXT, o TEXT,               -- owl:Axiom reifications: the
                  prop TEXT, value TEXT);                    -- materialised membership degrees
CREATE INDEX stmt_s ON stmt(s);
CREATE INDEX stmt_p ON stmt(p);
CREATE INDEX axiom_ann_spo ON axiom_ann(s, p, o);
