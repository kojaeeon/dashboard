"""PC-only, text-only records for completed AI Chat exchanges."""
import json

MAX_CONTEXT = 1_000_000
PAGE = 20


def pack_context(newest_first, budget=MAX_CONTEXT):
    """Encode the latest contiguous suffix of complete pairs."""
    parts = []
    used = 2
    for question, answer in newest_first:
        part = json.dumps([question, answer], ensure_ascii=False,
                          separators=(',', ':')).encode('utf-8')
        size = len(part) + bool(parts)
        if used + size > min(budget, MAX_CONTEXT):
            break
        parts.append(part)
        used += size
    return b'[' + b','.join(reversed(parts)) + b']' if parts else b'', len(parts)


class History:
    def __init__(self, db):
        self.db = db
        with db.connect() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS ai_chat_threads(
                    id INTEGER PRIMARY KEY, title TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS ai_chat_turns(
                    id INTEGER PRIMARY KEY, thread_id INTEGER NOT NULL
                        REFERENCES ai_chat_threads(id),
                    question TEXT NOT NULL, answer TEXT NOT NULL, model TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS ai_chat_turns_by_thread
                    ON ai_chat_turns(thread_id, id);
            """)

    def threads(self, limit=None):
        # A newly appended turn always sorts to the top, even when two
        # conversations were continued within the same wall-clock second.
        sql = '''SELECT t.id, t.title FROM ai_chat_threads t
            ORDER BY (SELECT id FROM ai_chat_turns WHERE thread_id=t.id
                      ORDER BY id DESC LIMIT 1) DESC, t.id DESC'''
        with self.db.connect() as con:
            rows = con.execute(sql) if limit is None else con.execute(sql + ' LIMIT ?', (limit,))
            return {row['id']: row['title'] for row in rows}

    def title(self, thread):
        if thread is None:
            return None
        with self.db.connect() as con:
            row = con.execute('SELECT title FROM ai_chat_threads WHERE id=?', (thread,)).fetchone()
            return row['title'] if row else None

    def append(self, thread, question, answer, model):
        with self.db.connect() as con:
            if thread is None:
                title = ' '.join(question.split())[:64] or '새 대화'
                thread = con.execute(
                    'INSERT INTO ai_chat_threads(title) VALUES (?)', (title,)).lastrowid
            con.execute('UPDATE ai_chat_threads SET updated_at=CURRENT_TIMESTAMP WHERE id=?', (thread,))
            con.execute('INSERT INTO ai_chat_turns(thread_id,question,answer,model) VALUES (?,?,?,?)',
                        (thread, question, answer, model))
        return thread

    def page(self, thread, before=None, limit=PAGE):
        if thread is None:
            return []
        with self.db.connect() as con:
            args = (thread, limit) if before is None else (thread, before, limit)
            condition = '' if before is None else ' AND id<?'
            return list(con.execute(
                'SELECT id,question,answer,model FROM ai_chat_turns WHERE thread_id=?'
                + condition + ' ORDER BY id DESC LIMIT ?', args))

    def newer(self, thread, after, limit=PAGE):
        with self.db.connect() as con:
            rows = con.execute(
                'SELECT id,question,answer,model FROM ai_chat_turns '
                'WHERE thread_id=? AND id>? ORDER BY id ASC LIMIT ?',
                (thread, after, limit),
            ).fetchall()
        return rows[::-1]

    def context(self, thread, budget=MAX_CONTEXT):
        if thread is None:
            return b'', 0
        with self.db.connect() as con:
            rows = con.execute('SELECT question,answer FROM ai_chat_turns WHERE thread_id=? ORDER BY id DESC',
                               (thread,))
            return pack_context(rows, budget)
