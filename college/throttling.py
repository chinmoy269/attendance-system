"""Use the same per-minute counter across PostgreSQL-backed WSGI workers."""
import secrets

from django.db import connection
from django.utils.crypto import salted_hmac


def increment(key):
    bucket = salted_hmac("campus.window", key, algorithm="sha256").hexdigest()
    with connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO college_request_window AS w (bucket, expires, hits)
            VALUES (%s, statement_timestamp() + interval '60 seconds', 1)
            ON CONFLICT (bucket) DO UPDATE SET
                hits = CASE WHEN w.expires <= statement_timestamp() THEN 1 ELSE w.hits + 1 END,
                expires = CASE WHEN w.expires <= statement_timestamp() THEN EXCLUDED.expires ELSE w.expires END
            RETURNING hits
        """, [bucket])
        hits = cursor.fetchone()[0]
        if secrets.randbelow(128) == 0:
            cursor.execute("""
                DELETE FROM college_request_window WHERE bucket IN (
                    SELECT bucket FROM college_request_window WHERE expires <= statement_timestamp()
                    ORDER BY expires LIMIT 512 FOR UPDATE SKIP LOCKED
                )
            """)
    return hits
