

def recorded_executions(repository):
    import json
    from contextlib import closing
    with closing(repository.connect()) as db:
        return [json.loads(row[0]) for row in db.execute('SELECT data FROM executions ORDER BY created_at,id')]
