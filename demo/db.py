import os

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from langgraph.checkpoint.postgres import PostgresSaver

from demo.git import ROOT
from demo.knowledge import ingest


def connect(**kwargs):
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, **kwargs)


def record(conn, run, kind, data):
    conn.execute("INSERT INTO events(run_id,kind,data) VALUES (%s,%s,%s)", (run, kind, Jsonb(data)))


def setup():
    with connect() as conn:
        conn.execute((ROOT / "database/schema.sql").read_text())
    with PostgresSaver.from_conn_string(os.environ["DATABASE_URL"]) as saver:
        saver.setup()
    ingest()


if __name__ == "__main__":
    setup()
