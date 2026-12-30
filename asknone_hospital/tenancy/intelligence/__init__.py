"""AskNone Intelligence: operational reports of ONE hospital, from its own records (ADR-027).

    periods   which days a report covers, in the hospital's time zone
    facts     the records, read by fixed SQL, and every request's history replayed from the audit log
    metrics   the metric catalogue and the calculations (REPORT_METRIC_CATALOG.md)
    engine    validates a report specification, limits it to what the person may see, runs it
    ask       a question in words -> a specification; wording of verified results
    export    PDF, Excel and CSV of a stored result
    service   what a signed-in employee can do; the only module the API calls

No model ever reaches a query: a question becomes a specification, and only `engine.validate` decides whether it runs.
"""
