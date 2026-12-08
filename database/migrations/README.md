# Database migrations

Place incremental SQL migrations here, named so they sort in order:

```
0002_add_tags_to_documents.sql
0003_add_report_ratings.sql
```

`python scripts/update.py` applies every file not yet recorded in the
`schema_migrations` table, in filename order, and records it.
`schema.sql` is the baseline (version `0001`) and is applied on first launch.
