import copy
import json
import sqlite3
from contextlib import closing

from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.evaluation.experiments.common import SIDES, encode
from lunar_api.loop.storage.store import now


class ExperimentRepository:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS evaluation_experiments('
                       'id TEXT PRIMARY KEY,request_id TEXT UNIQUE NOT NULL,request_hash TEXT NOT NULL,'
                       'created_at TEXT NOT NULL,status TEXT NOT NULL,data TEXT NOT NULL)')

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def cached(self, request_id, request_hash):
        with closing(self.connect()) as db:
            return self._cached(db, request_id, request_hash)

    @staticmethod
    def _cached(db, request_id, request_hash):
        row = db.execute('SELECT request_hash,data FROM evaluation_experiments WHERE request_id=?', (request_id,)).fetchone()
        if row is None:
            return None
        if row[0] != request_hash:
            raise ServiceError(409, '请求编号已用于不同的评测配置。')
        return json.loads(row[1])

    def begin(self, run, request_hash):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            cached = self._cached(db, run['requestId'], request_hash)
            if cached is not None:
                return cached, False
            if db.execute("SELECT 1 FROM evaluation_experiments WHERE status IN ('queued','running') LIMIT 1").fetchone():
                raise ServiceError(409, '已有固定评测正在执行。')
            db.execute('INSERT INTO evaluation_experiments VALUES (?,?,?,?,?,?)',
                       (run['id'], run['requestId'], request_hash, run['createdAt'], run['status'], encode(run)))
            return copy.deepcopy(run), True

    def save(self, run):
        run['revision'] += 1
        with closing(self.connect()) as db, db:
            db.execute('UPDATE evaluation_experiments SET status=?,data=? WHERE id=?',
                       (run['status'], encode(run), run['id']))

    def detail(self, identifier):
        with closing(self.connect()) as db:
            row = db.execute('SELECT data FROM evaluation_experiments WHERE id=?', (identifier,)).fetchone()
            if row is None:
                raise ServiceError(404, '评测运行不存在。')
            return json.loads(row[0])

    def listing(self):
        with closing(self.connect()) as db:
            values = [json.loads(row[0]) for row in db.execute('SELECT data FROM evaluation_experiments ORDER BY created_at DESC,id LIMIT 30')]
        result = []
        for run in values:
            brief = {key: run[key] for key in ('id', 'requestId', 'revision', 'createdAt', 'status', 'stage', 'repetitions', 'budget', 'summary')}
            for key in ('startedAt', 'finishedAt', 'error'):
                if key in run:
                    brief[key] = run[key]
            brief['dataset'] = {key: run['dataset'][key] for key in ('id', 'title', 'version', 'hash')}
            for side in SIDES:
                brief[side] = {key: run[side][key] for key in ('modelId', 'strategyId', 'promptHash')}
            result.append(brief)
        return result

    def interrupt_pending(self, summarize):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            for row in db.execute("SELECT data FROM evaluation_experiments WHERE status IN ('queued','running')").fetchall():
                run = json.loads(row[0])
                interrupt_arms(run, 'interrupted')
                run.update(status='interrupted', finishedAt=now(), stage='服务重启，评测已中断',
                           error={'code': 'service-restarted', 'message': '已保存部分证据；不会自动重新调用模型。'})
                run['summary'] = summarize(run)
                run['revision'] += 1
                db.execute('UPDATE evaluation_experiments SET status=?,data=? WHERE id=?', ('interrupted', encode(run), run['id']))

    def reset(self, db):
        db.execute('DELETE FROM evaluation_experiments')


def interrupt_arms(run, status):
    for pair in run['pairs']:
        for side in SIDES:
            arm = pair[side]
            if arm['status'] == 'running':
                run['budget']['unknownCallUpperBound'] += arm['reservedCalls']
                run['budget']['reservedCalls'] -= arm['reservedCalls']
                arm['status'] = status
    if run['budget']['reservedCalls'] != 0:
        raise ValueError('Evaluation reservation accounting is inconsistent')
