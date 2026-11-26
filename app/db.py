from collections.abc import Iterator

import psycopg
from psycopg.rows import dict_row

from app import config


def get_db() -> Iterator[psycopg.Connection]:
    # shortcut: one connection per request, fine for n8n's low call rate; switch to psycopg_pool if latency matters.
    # prepare_threshold=None keeps it compatible with Supabase's transaction pooler.
    with psycopg.connect(config.DATABASE_URL, row_factory=dict_row, prepare_threshold=None) as conn:
        yield conn  # commits on success, rolls back on error
