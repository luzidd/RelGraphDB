"""Regression tests for schema.sql.

Requires PostgreSQL 15+ and psycopg 3 (pip install "psycopg[binary]").
Connection settings come from the usual PG* environment variables
(PGHOST, PGPORT, PGUSER, PGPASSWORD). The suite needs CREATEDB rights. It
creates its own databases with random names (schema_test_<random>_<n>) and
only ever drops databases it created itself in the same run.

Usage:
  python3 tests/test_schema.py schema/schema.sql            # all tests
  python3 tests/test_schema.py schema/schema.sql --perf     # plus a 100k-message import timing
"""
import atexit, os, random, secrets, sys, threading, time, uuid
from datetime import datetime, timedelta, timezone

import psycopg

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from staging_digest import staging_digest

SCHEMA = sys.argv[1]
RUN_ID = secrets.token_hex(4)
created_dbs = []          # databases created by this run; the only ones it may drop
current_db = None
open_conns = []
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
U = lambda: str(uuid.uuid4())
results = []


# --- harness -------------------------------------------------------------------
def connect(db=None, **kw):
    conn = psycopg.connect(dbname=db or current_db, **kw)
    open_conns.append(conn)
    return conn


def drop_own_databases():
    for conn in open_conns:
        if not conn.closed:
            conn.close()
    open_conns.clear()
    with psycopg.connect(dbname="postgres", autocommit=True) as admin:
        for name in list(created_dbs):
            assert name.startswith(f"schema_test_{RUN_ID}_")      # never anything else
            admin.execute("select pg_terminate_backend(pid) from pg_stat_activity "
                          "where datname = %s and pid <> pg_backend_pid()", (name,))
            admin.execute(f'drop database if exists "{name}"')
            created_dbs.remove(name)


atexit.register(drop_own_databases)


def fresh():
    """A new, empty database for one test. CREATE DATABASE fails if the name
    exists, so an existing database is never reused or dropped."""
    global current_db
    drop_own_databases()
    current_db = f"schema_test_{RUN_ID}_{len(results)}"
    with psycopg.connect(dbname="postgres", autocommit=True) as admin:
        admin.execute(f'create database "{current_db}"')
    created_dbs.append(current_db)
    c = connect()
    c.execute(open(SCHEMA).read())
    c.execute("insert into nodes (id, type_id) values (1, 1), (2, 1)")   # user, assistant
    c.execute("select setval('nodes_id_seq', 100)")
    c.commit()
    fresh.clock = T0 + timedelta(days=1000)                               # export times, always later than test data
    return c


def q(c, sql, *args):
    return c.execute(sql, args).fetchone()[0]


def conv(n=4, branch=False, updated=T0, title="t"):
    cid, p, msgs = U(), None, []
    for k in range(n):
        m = U()
        msgs.append(dict(id=m, parent=p, role=("user", "assistant")[k % 2],
                         t=T0 + timedelta(minutes=k), content=f"message {k}"))
        p = m
    if branch:   # regenerated answer to the first message -> second leaf
        msgs.append(dict(id=U(), parent=msgs[0]["id"], role="assistant",
                         t=T0 + timedelta(minutes=50), content="alternative"))
    return dict(id=cid, title=title, updated=updated, current=p, msgs=msgs)


def rows(snap):
    convs = [(cv["id"], cv["title"], cv["updated"], cv["current"]) for cv in snap]
    msgs = [(cv["id"], m["id"], m["parent"], m["role"], m["t"], m["content"]) for cv in snap for m in cv["msgs"]]
    return convs, msgs


AUTO = object()


def begin(cur, conv_rows, msg_rows, *, snapshot_at=AUTO, reconcile=True, declared=None, digest=None):
    if snapshot_at is AUTO:
        fresh.clock += timedelta(days=1)
        snapshot_at = fresh.clock
    nc, nm = declared or (len(conv_rows), len(msg_rows))
    return cur.execute("select begin_import(1::smallint, 'file-sha', %s, %s, %s, %s, %s)",
                       (digest or staging_digest(conv_rows, msg_rows), nc, nm, snapshot_at, reconcile)
                       ).fetchone()[0]


def copy(cur, conv_rows, msg_rows):
    with cur.copy("copy stage_conversations (external_id, title, updated_at, current_node) from stdin") as cp:
        for r in conv_rows:
            cp.write_row(r)
    with cur.copy("copy stage_messages (conversation_ext, external_id, parent_ext, role, sent_at, content) from stdin") as cp:
        for r in msg_rows:
            cp.write_row(r)


def load(c, snap, **kw):
    conv_rows, msg_rows = rows(snap)
    with c.cursor() as cur:
        imp = begin(cur, conv_rows, msg_rows, **kw)
        copy(cur, conv_rows, msg_rows)
        res = cur.execute("select * from import_snapshot(%s, 1, 2)", (imp,)).fetchone()
        cur.execute("set constraints all immediate")
    c.commit()
    return res


PROGRAMMING_ERRORS = (psycopg.errors.UndefinedFunction, psycopg.errors.UndefinedTable,
                      psycopg.errors.UndefinedColumn, psycopg.errors.UndefinedObject,
                      psycopg.errors.SyntaxError, psycopg.errors.WrongObjectType)


def refused(c, fn):
    """True if fn is rejected by the database (rolled back). Errors that only
    mean the schema lacks an object (e.g. a missing function) do not count."""
    try:
        fn()
        c.commit()
        return False, ""
    except PROGRAMMING_ERRORS:
        c.rollback()
        raise
    except psycopg.Error as e:
        c.rollback()
        return True, str(e).splitlines()[0][:90]


def test(name):
    def wrap(fn):
        try:
            ok, detail = fn()
        except Exception as e:                       # a crash is a failure, not an abort
            ok, detail = False, f"crashed: {type(e).__name__}: {str(e).splitlines()[0][:90]}"
        results.append((name, ok))
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
        return fn
    return wrap


def invariants(c, snap):
    """Structural checks after an import; returns a list of problems."""
    problems = []
    for cv in snap:
        got = dict(c.execute(
            "select m.external_id::text, p.external_id::text from messages m "
            "join conversations co on co.node_id = m.conversation_id "
            "left join messages p on p.node_id = m.parent_id where co.external_id = %s", (cv["id"],)).fetchall())
        for m in cv["msgs"]:
            if m["id"] not in got:
                problems.append(f"missing message {m['id'][:8]}")
            elif got[m["id"]] != m["parent"]:
                problems.append(f"wrong parent {m['id'][:8]}")
        active = c.execute("select m.external_id::text from conversations co join messages m on m.node_id = co.active_leaf "
                           "where co.external_id = %s", (cv["id"],)).fetchone()
        if not active or active[0] != cv["current"]:
            problems.append(f"active leaf of {cv['id'][:8]}")
    checks = {
        "branch with gaps": "select count(*) from (select branch_id from branch_messages group by branch_id "
                            "having max(position) <> count(*) or min(position) <> 1) x",
        "broken parent link in branch": "select count(*) from branch_messages a join branch_messages b "
                                        "on b.branch_id = a.branch_id and b.position = a.position + 1 "
                                        "join messages mb on mb.node_id = b.message_id where mb.parent_id is distinct from a.message_id",
        "position not consecutive in depth": "select count(*) from branch_messages a join branch_messages b "
                                             "on b.branch_id = a.branch_id and b.position = a.position + 1 "
                                             "join messages ma on ma.node_id = a.message_id join messages mb on mb.node_id = b.message_id "
                                             "where mb.depth <> ma.depth + 1",
        "branch starts below a live parent": "select count(*) from branch_messages bm join messages m on m.node_id = bm.message_id "
                                            "left join messages p on p.node_id = m.parent_id "
                                            "where bm.position = 1 and p.node_id is not null and p.deleted_in_source_at is null",
        "live leaves <> branches": "select abs((select count(*) from messages m where m.deleted_in_source_at is null "
                                   "and not exists (select 1 from messages ch where ch.parent_id = m.node_id "
                                   "and ch.deleted_in_source_at is null)) - (select count(*) from branches))",
        "soft-deleted message in a branch": "select count(*) from branch_messages bm join messages m on m.node_id = bm.message_id "
                                            "where m.deleted_in_source_at is not null",
        "orphan message nodes": "select count(*) from nodes n where n.type_id = 11 "
                                "and not exists (select 1 from messages where node_id = n.id)",
    }
    for name, sql in checks.items():
        n = q(c, sql)
        if n:
            problems.append(f"{name}: {n}")
    return problems


# --- A. import basics --------------------------------------------------------------
@test("A1 import, re-import, idempotent re-import keep all invariants")
def _():
    random.seed(7)
    c = fresh()

    def make(i):
        cv = conv(random.randint(4, 30), updated=T0 + timedelta(days=i))
        chain = [m["id"] for m in cv["msgs"]]
        for mid in chain[1:]:
            if random.random() < 0.1:
                p = next(m["parent"] for m in cv["msgs"] if m["id"] == mid)
                for _ in range(random.randint(1, 4)):
                    n = U(); cv["msgs"].append(dict(id=n, parent=p, role="assistant", t=T0, content="alt")); p = n
        return cv

    snap1 = [make(i) for i in range(30)]
    snap2 = [dict(cv, msgs=list(cv["msgs"])) for cv in snap1]
    for cv in snap2[:5]:                                     # continued chats
        p = cv["current"]
        for _ in range(4):
            n = U(); cv["msgs"].append(dict(id=n, parent=p, role="user", t=T0, content="new")); p = n
        cv.update(current=p, updated=cv["updated"] + timedelta(days=200))
    del snap2[6]                                             # deleted chat
    snap2 += [make(100), make(101)]                          # new chats
    problems = []
    r1 = load(c, snap1); problems += invariants(c, snap1)
    r2 = load(c, snap2); problems += invariants(c, snap2)
    r3 = load(c, snap2); problems += invariants(c, snap2)
    ok = not problems and r3 == (0, 0, 0, 0, 0, 0, len(snap2)) and r2[2] == 1
    return ok, f"{r1} -> {r2} -> {r3}" + (f"; {problems[:3]}" if problems else "")


@test("A2 reports conversations skipped by timestamp")
def _():
    c = fresh(); a, b = conv(), conv()
    load(c, [a, b])
    extra = dict(id=U(), parent=a["current"], role="user", t=T0, content="new")
    result = load(c, [dict(a, msgs=a["msgs"] + [extra]),
                      dict(b, updated=T0 + timedelta(days=1))],
                  snapshot_at=None, reconcile=False)
    logged = q(c, "select (result->>'skipped_conversations')::int from imports order by id desc limit 1")
    absent = q(c, "select count(*) from messages where external_id = %s", extra["id"]) == 0
    return result[6] == 1 and logged == 1 and absent, f"result {result[6]}, log {logged}"


# --- B. graph constraints ----------------------------------------------------------------
def graph_db():
    c = fresh()
    load(c, [conv()])
    note = q(c, "with n as (insert into nodes (type_id) values (2) returning id) "
                "insert into notes (node_id, body) select id, 'note' from n returning node_id")
    msg = q(c, "select min(node_id) from messages")
    c.commit()
    return c, note, msg


@test("B1 duplicate single edge rejected")
def _():
    c, note, msg = graph_db()
    q(c, "select add_edge('annotates', %s, %s)", note, msg); c.commit()
    return refused(c, lambda: q(c, "select add_edge('annotates', %s, %s)", note, msg))


@test("B2 edge between disallowed node types rejected")
def _():
    c, note, msg = graph_db()
    return refused(c, lambda: q(c, "select add_edge('annotates', %s, 1)", msg))


@test("B3 forged type copies on edges rejected")
def _():
    c, note, msg = graph_db()
    a = refused(c, lambda: c.execute("insert into edges (type_id, type_directed, type_multiple, src, src_type, dst, dst_type) "
                                     "values (2, true, true, %s, 2, %s, 11)", (note, msg)))
    b = refused(c, lambda: c.execute("insert into edges (type_id, type_directed, type_multiple, src, src_type, dst, dst_type) "
                                     "values (2, true, false, %s, 2, 1, 1)", (msg,)))
    return a[0] and b[0], f"{a[1][:40]} / {b[1][:40]}"


@test("B4 undirected single edge rejects the reverse duplicate")
def _():
    c, note, msg = graph_db()
    note2 = q(c, "with n as (insert into nodes (type_id) values (2) returning id) "
                 "insert into notes (node_id, body) select id, 'n2' from n returning node_id")
    t = q(c, "insert into edge_types (name, directed, multiple) values ('related_to', false, false) returning id")
    c.execute("insert into edge_type_endpoints values (%s, 2, 2)", (t,))
    q(c, "select add_edge('related_to', %s, %s)", note, note2); c.commit()
    return refused(c, lambda: q(c, "select add_edge('related_to', %s, %s)", note2, note))


@test("B5 making an edge type single while duplicates exist is rejected")
def _():
    c, note, msg = graph_db()
    t = q(c, "insert into edge_types (name) values ('mentions') returning id")
    c.execute("insert into edge_type_endpoints values (%s, 2, 11)", (t,))
    q(c, "select add_edge('mentions', %s, %s)", note, msg)
    q(c, "select add_edge('mentions', %s, %s)", note, msg); c.commit()
    return refused(c, lambda: c.execute("update edge_types set multiple = false where name = 'mentions'"))


@test("B6 changing the type of a node with an extension row is rejected")
def _():
    c, note, msg = graph_db()
    return refused(c, lambda: c.execute("update nodes set type_id = 2 where id = %s", (msg,)))


@test("B7 user-defined node types get ids from 1000")
def _():
    c = fresh()
    i = q(c, "insert into node_types (name) values ('project') returning id")
    return i >= 1000, f"id {i}"


# --- C. first review ------------------------------------------------------------------------
@test("C1a conversation restored when it reappears")
def _():
    c = fresh(); a, b = conv(), conv()
    load(c, [a, b]); load(c, [a]); load(c, [a, b])
    return not q(c, "select deleted_in_source_at is not null from conversations where external_id = %s", b["id"]), ""


@test("C1b message restored when it reappears")
def _():
    c = fresh(); a = conv(5)
    load(c, [a])
    load(c, [dict(a, msgs=a["msgs"][:-1], current=a["msgs"][-2]["id"], updated=T0 + timedelta(days=1))])
    load(c, [dict(a, updated=T0 + timedelta(days=2))])
    return not q(c, "select deleted_in_source_at is not null from messages where external_id = %s", a["msgs"][-1]["id"]), ""


@test("C1c missing message detected without timestamp change")
def _():
    c = fresh(); a = conv(5)
    load(c, [a])
    load(c, [dict(a, msgs=a["msgs"][:-1], current=a["msgs"][-2]["id"])])
    return q(c, "select deleted_in_source_at is not null from messages where external_id = %s", a["msgs"][-1]["id"]), ""


@test("C2 conversation without updated_at still gets new messages")
def _():
    c = fresh(); a = conv(3, updated=None)
    load(c, [a])
    extra = dict(id=U(), parent=a["current"], role="user", t=T0 + timedelta(days=3), content="new")
    load(c, [dict(a, msgs=a["msgs"] + [extra], current=extra["id"])])
    n = q(c, "select count(*) from messages")
    return n == 4, f"{n}/4 messages"


@test("C3a parent in another conversation rejected")
def _():
    c = fresh(); a, b = conv(), conv()
    load(c, [a, b])
    root_a = q(c, "select m.node_id from messages m join conversations co on co.node_id = m.conversation_id "
                  "where co.external_id = %s and m.parent_id is null", a["id"])
    conv_b = q(c, "select node_id from conversations where external_id = %s", b["id"])

    def insert():
        nid = q(c, "insert into nodes (type_id) values (11) returning id")
        c.execute("insert into messages (node_id, conversation_id, parent_id, depth, parent_depth, role) "
                  "values (%s, %s, %s, 1, 0, 'user')", (nid, conv_b, root_a))
        c.execute("set constraints all immediate")
    return refused(c, insert)


@test("C3b cycle via update rejected (careless and with consistent depths)")
def _():
    c = fresh(); a = conv(4)
    load(c, [a])
    ids = [r[0] for r in c.execute("select node_id from messages order by depth")]
    r1 = refused(c, lambda: c.execute("update messages set parent_id = %s where node_id = %s", (ids[3], ids[0])))
    r2 = refused(c, lambda: c.execute("update messages set parent_id = %s, parent_depth = 3, depth = 4 where node_id = %s",
                                      (ids[3], ids[0])))
    r3 = refused(c, lambda: c.execute("update messages set depth = depth + 1, parent_depth = parent_depth + 1"))
    return r1[0] and r2[0] and r3[0], ""


@test("C3c cycle inside an export rejected")
def _():
    c = fresh(); a = conv(4)
    a["msgs"][0]["parent"] = a["msgs"][3]["id"]
    c.execute("set statement_timeout = '10s'"); c.commit()
    return refused(c, lambda: load(c, [a]))


@test("C4a delete_conversation leaves no orphans")
def _():
    c = fresh(); load(c, [conv(4)])
    q(c, "select delete_conversation((select node_id from conversations))"); c.commit()
    orphans = q(c, "select count(*) from nodes where type_id in (10, 11)")
    edges = q(c, "select count(*) from edges")
    return orphans == 0 and edges == 0, f"nodes {orphans}, edges {edges}"


@test("C4b deleting only the conversation node fails instead of orphaning")
def _():
    c = fresh(); load(c, [conv(4)])
    r = refused(c, lambda: (c.execute("delete from nodes where id = (select node_id from conversations)"),
                            c.execute("set constraints all immediate")))
    return r[0] and q(c, "select count(*) from messages") == 4, r[1]


@test("C5a concurrent import waits for the staging lock")
def _():
    c = fresh(); a = conv()
    load(c, [a])
    s1, s2 = connect(), connect(autocommit=True)
    s2.execute("set lock_timeout = '1s'")
    conv_rows, msg_rows = rows([a])
    with s1.cursor() as cur:
        begin(cur, conv_rows, msg_rows)
    blocked = refused(s2, lambda: begin(s2.cursor(), conv_rows, msg_rows))[0]
    s1.rollback(); s1.close(); s2.close()
    return blocked, ""


@test("C5b import_snapshot from another transaction refused")
def _():
    c = fresh(); a = conv()
    load(c, [a])
    conv_rows, msg_rows = rows([a])
    with c.cursor() as cur:
        imp = begin(cur, conv_rows, msg_rows)
        copy(cur, conv_rows, msg_rows)
    c.commit()
    return refused(c, lambda: c.execute("select * from import_snapshot(%s, 1, 2)", (imp,)))


# --- D. second review ------------------------------------------------------------------------
@test("D1 delete_conversation(person id) refused, person kept")
def _():
    c = fresh(); load(c, [conv()])
    r = refused(c, lambda: c.execute("select delete_conversation(1)"))
    return r[0] and q(c, "select count(*) from nodes where id = 1") == 1, r[1]


@test("D2a import on stale staging (only locked) refused")
def _():
    c = fresh(); load(c, [conv(), conv()])
    return refused(c, lambda: (c.execute("lock table stage_conversations, stage_messages in access exclusive mode"),
                               c.execute("select * from import_snapshot((select max(id) from imports), 1, 2)")))


@test("D2b incomplete load refused")
def _():
    c = fresh(); a = conv()
    load(c, [a])
    conv_rows, msg_rows = rows([a])

    def partial():
        with c.cursor() as cur:
            imp = begin(cur, conv_rows, msg_rows)
            copy(cur, conv_rows, [])
            cur.execute("select * from import_snapshot(%s, 1, 2)", (imp,))
    r = refused(c, partial)
    return r[0] and q(c, "select count(*) from messages where deleted_in_source_at is not null") == 0, r[1]


@test("D2d older snapshot refused (import log)")
def _():
    c = fresh(); a = conv()
    load(c, [a], snapshot_at=T0 + timedelta(days=10))
    return refused(c, lambda: load(c, [a], snapshot_at=T0 + timedelta(days=5)))


@test("D3 staged messages of a conversation absent from the snapshot rejected")
def _():
    c = fresh(); a, b = conv(), conv()
    load(c, [a, b])
    load(c, [a, dict(b, msgs=b["msgs"][:-1], current=b["msgs"][-2]["id"], updated=T0 + timedelta(days=1))])
    conv_rows, _ = rows([a])
    _, msg_rows = rows([a, b])                               # includes b's messages without b

    def orphan():
        with c.cursor() as cur:
            imp = begin(cur, conv_rows, msg_rows)
            copy(cur, conv_rows, msg_rows)
            cur.execute("select * from import_snapshot(%s, 1, 2)", (imp,))
    r = refused(c, orphan)
    still_deleted = q(c, "select deleted_in_source_at is not null from messages where external_id = %s", b["msgs"][-1]["id"])
    return r[0] and still_deleted, r[1]


@test("D4a no branch rebuild when only the title/timestamp changed")
def _():
    c = fresh(); a = conv(branch=True); load(c, [a])
    before = sorted(r[0] for r in c.execute("select id from branches"))
    load(c, [dict(a, title="renamed", updated=T0 + timedelta(days=1))])
    after = sorted(r[0] for r in c.execute("select id from branches"))
    return before == after, f"{before} -> {after}"


@test("D4b active-branch switch updates flags without rebuild")
def _():
    c = fresh(); a = conv(branch=True); load(c, [a])
    before = sorted(r[0] for r in c.execute("select id from branches"))
    other = a["msgs"][-1]["id"]
    load(c, [dict(a, current=other, updated=T0 + timedelta(days=1))])
    after = sorted(r[0] for r in c.execute("select id from branches"))
    flags = q(c, "select bool_and(is_active = (m.external_id = %s)) from branches b join messages m on m.node_id = b.leaf_id", other)
    return before == after and flags, f"{before} -> {after}, flags ok: {flags}"


# --- E. third review ------------------------------------------------------------------------
@test("E1 reconciling import without export time refused")
def _():
    c = fresh()
    return refused(c, lambda: load(c, [conv()], snapshot_at=None))


@test("E2 additive import (no export time) adds but never soft-deletes or restores")
def _():
    c = fresh(); a, b, x = conv(), conv(), conv()
    load(c, [a, b])
    load(c, [a])                                             # b soft-deleted by a reconciling import
    load(c, [x], snapshot_at=None, reconcile=False)          # additive: x added, a untouched, b stays deleted
    deleted = {r[0] for r in c.execute("select external_id::text from conversations where deleted_in_source_at is not null")}
    added = q(c, "select count(*) from conversations where external_id = %s", x["id"])
    return deleted == {b["id"]} and added == 1, f"deleted {len(deleted)}, added {added}"


@test("E3 older export without timestamp cannot soft-delete newer data")
def _():
    c = fresh(); a, b = conv(), conv(updated=T0 + timedelta(days=5))
    load(c, [a, b], snapshot_at=T0 + timedelta(days=6))
    r1 = refused(c, lambda: load(c, [a], snapshot_at=None))                     # reviewer's case
    load(c, [a], snapshot_at=None, reconcile=False)                             # allowed, but additive
    gone = q(c, "select count(*) from conversations where deleted_in_source_at is not null")
    return r1[0] and gone == 0, f"soft-deleted {gone}"


@test("E4 older snapshot refused by stored data even without a logged export time")
def _():
    c = fresh(); a, b = conv(), conv(updated=T0 + timedelta(days=5))
    load(c, [a, b], snapshot_at=None, reconcile=False)       # newer data, imported additively
    return refused(c, lambda: load(c, [a], snapshot_at=T0 + timedelta(days=3)))


@test("E5 export time earlier than the data it contains refused")
def _():
    c = fresh()
    return refused(c, lambda: load(c, [conv(updated=T0 + timedelta(days=5))], snapshot_at=T0 + timedelta(days=1)))


@test("E6 different export with the same counts refused (staging digest)")
def _():
    c = fresh(); a, b = conv(), conv()
    load(c, [a, b])
    declared_rows = rows([a, b])
    actual_rows = rows([conv(), conv()])                     # same shape, other export

    def mixup():
        with c.cursor() as cur:
            imp = begin(cur, *declared_rows)
            copy(cur, *actual_rows)
            cur.execute("select * from import_snapshot(%s, 1, 2)", (imp,))
    r = refused(c, mixup)
    return r[0] and q(c, "select count(*) from conversations where deleted_in_source_at is not null") == 0, r[1]


@test("E7 Python and SQL staging_digest agree on tricky data")
def _():
    c = fresh()
    cid = U().upper()                                        # uppercase input must normalise
    conv_rows = [(cid, None, datetime(2026, 3, 1, 12, 0, 0, 123456, tzinfo=timezone.utc), None),
                 (U(), "Tab\there\nnewline ünïcödé 🙂", None, None)]
    msg_rows = [(cid, U(), None, "user", datetime(2026, 3, 1, 11, 59, 59, 999999, tzinfo=timezone(timedelta(hours=5))), None),
                (cid, U(), None, "assistant", None, "line1\nline2\t\\ 'quote' \"dq\" ü 🙂")]
    with c.cursor() as cur:
        cur.execute("truncate stage_conversations, stage_messages")
        copy(cur, conv_rows, msg_rows)
        db = cur.execute("select staging_digest()").fetchone()[0]
    c.rollback()
    py = staging_digest(conv_rows, msg_rows)
    return db == py, f"db {db[:12]}… py {py[:12]}…"


def concurrent_older_import(isolation):
    c = fresh(); a, b = conv(), conv(updated=T0 + timedelta(days=5))
    load(c, [a], snapshot_at=T0 + timedelta(days=1))
    A = connect()                                            # newer import, holds the staging lock
    newer = rows([a, b])
    with A.cursor() as cur:
        imp = begin(cur, *newer, snapshot_at=T0 + timedelta(days=6))
        copy(cur, *newer)
        cur.execute("select * from import_snapshot(%s, 1, 2)", (imp,))
    outcome = {}

    def older():                                             # older import starts and waits for the lock
        B = connect()
        try:
            B.execute(f"set transaction isolation level {isolation}")
            older_rows = rows([a])
            with B.cursor() as cur:
                imp = begin(cur, *older_rows, snapshot_at=T0 + timedelta(days=3))
                copy(cur, *older_rows)
                cur.execute("select * from import_snapshot(%s, 1, 2)", (imp,))
            B.commit(); outcome["ran"] = True
        except psycopg.Error as e:
            B.rollback(); outcome["ran"] = False; outcome["err"] = str(e).splitlines()[0][:70]
        B.close()

    t = threading.Thread(target=older); t.start()
    time.sleep(1.5); A.commit(); A.close(); t.join(30)
    gone = q(c, "select count(*) from conversations where deleted_in_source_at is not null")
    return not outcome.get("ran") and gone == 0, outcome.get("err", "import ran")


@test("E8 waiting older import refused (READ COMMITTED)")
def _():
    return concurrent_older_import("read committed")


@test("E9 waiting older import refused (REPEATABLE READ)")
def _():
    return concurrent_older_import("repeatable read")


@test("E10 waiting older import refused (SERIALIZABLE)")
def _():
    return concurrent_older_import("serializable")


@test("E11 active branch exists after the active message's child was deleted; restore brings it back")
def _():
    c = fresh(); a = conv(4)
    load(c, [a])
    a2 = dict(a, msgs=a["msgs"][:-1], current=a["msgs"][-2]["id"], updated=T0 + timedelta(days=2))
    load(c, [a2])
    after_delete = q(c, "select count(*) from branches where is_active")
    p1 = invariants(c, [a2])
    load(c, [dict(a, updated=T0 + timedelta(days=3))])
    after_restore = q(c, "select count(*) from branches b join messages m on m.node_id = b.leaf_id "
                         "where b.is_active and m.external_id = %s", a["current"])
    p2 = invariants(c, [a])
    return after_delete == 1 and after_restore == 1 and not p1 and not p2, \
        f"active after delete {after_delete}, after restore {after_restore}" + (f"; {(p1 + p2)[:2]}" if p1 or p2 else "")


# --- F. performance (optional) -------------------------------------------------------------
if "--perf" in sys.argv:
    @test("F1 100k-message import timing")
    def _():
        random.seed(1)
        c = fresh()
        snap = []
        while sum(len(cv["msgs"]) for cv in snap) < 100_000:
            cv = conv(random.randint(10, 70), updated=T0 + timedelta(hours=len(snap)))
            for m in cv["msgs"]:
                m["content"] = "lorem " * 180
            snap.append(cv)
        t = time.perf_counter(); load(c, snap); first = time.perf_counter() - t
        t = time.perf_counter(); r = load(c, snap); again = time.perf_counter() - t
        for cv in snap[:20]:
            p = cv["current"]
            for _ in range(6):
                n = U(); cv["msgs"].append(dict(id=n, parent=p, role="user", t=T0, content="new")); p = n
            cv.update(current=p, updated=cv["updated"] + timedelta(days=300))
        t = time.perf_counter(); r2 = load(c, snap); cont = time.perf_counter() - t
        return r == (0, 0, 0, 0, 0, 0, len(snap)) and r2[1] == 120, \
            f"first {first:.1f}s, unchanged {again:.1f}s, 20 continued {cont:.1f}s"


# --- G. fourth review --------------------------------------------------------------------
@test("G2 deleted middle message: never in a branch, live part below starts a new branch")
def _():
    c = fresh(); a = conv(4)                                # a0 -> a1 -> a2 -> a3
    load(c, [a])
    gap = dict(a, msgs=[m for m in a["msgs"] if m is not a["msgs"][1]], updated=T0 + timedelta(days=2))
    load(c, [gap])                                          # a1 missing, a2/a3 still present
    branches = sorted(
        [r[0] for r in c.execute("select array_agg(m.external_id::text order by bm.position) from branch_messages bm "
                                 "join messages m on m.node_id = bm.message_id group by bm.branch_id")])
    ids = [m["id"] for m in a["msgs"]]
    expected = sorted([[ids[0]], [ids[2], ids[3]]])
    active = q(c, "select array_agg(m.external_id::text order by bm.position) from branches b "
                  "join branch_messages bm on bm.branch_id = b.id join messages m on m.node_id = bm.message_id where b.is_active")
    p1 = invariants(c, [gap])
    load(c, [dict(a, updated=T0 + timedelta(days=3))])      # a1 back: one branch again
    restored = [r[0] for r in c.execute("select array_agg(m.external_id::text order by bm.position) from branch_messages bm "
                                        "join messages m on m.node_id = bm.message_id group by bm.branch_id")]
    p2 = invariants(c, [a])
    ok = branches == expected and active == [ids[2], ids[3]] and restored == [ids] and not p1 and not p2
    return ok, f"{len(branches)} branches with gap, {len(restored)} after restore" + (f"; {(p1 + p2)[:2]}" if p1 or p2 else "")


@test("G3 additive import never overwrites state it cannot order")
def _():
    c = fresh(); a = conv(4, updated=None, title="current")
    load(c, [a])
    older = dict(a, title="old", current=a["msgs"][1]["id"], msgs=a["msgs"][:2])
    extra = dict(id=U(), parent=a["msgs"][0]["id"], role="assistant", t=T0, content="alt")
    older["msgs"] = older["msgs"] + [extra]                 # also brings one new message
    load(c, [older], snapshot_at=None, reconcile=False)
    title, leaf = c.execute("select c.title, m.external_id::text from conversations c "
                            "join messages m on m.node_id = c.active_leaf").fetchone()
    inserted = q(c, "select count(*) from messages where external_id = %s", extra["id"])
    return title == "current" and leaf == a["current"] and inserted == 1, \
        f"title '{title}', active leaf kept: {leaf == a['current']}, new message inserted: {inserted}"


@test("G3b additive import updates a conversation whose newer timestamp proves the order")
def _():
    c = fresh(); a = conv(4, updated=T0, title="old")
    load(c, [a])
    extra = dict(id=U(), parent=a["current"], role="user", t=T0, content="new")
    newer = dict(a, title="new", updated=T0 + timedelta(days=1), current=extra["id"], msgs=a["msgs"] + [extra])
    load(c, [newer], snapshot_at=None, reconcile=False)
    title, leaf = c.execute("select c.title, m.external_id::text from conversations c "
                            "join messages m on m.node_id = c.active_leaf").fetchone()
    return title == "new" and leaf == extra["id"], f"title '{title}', leaf is new message: {leaf == extra['id']}"


@test("G4 NULL and empty text give different digests, Python and SQL agree")
def _():
    c = fresh()
    cid, mid = U(), U()
    variants = {
        "title null":    ([(cid, None, None, None)], []),
        "title empty":   ([(cid, "", None, None)], []),
        "content null":  ([(cid, "t", None, None)], [(cid, mid, None, "user", None, None)]),
        "content empty": ([(cid, "t", None, None)], [(cid, mid, None, "user", None, "")]),
    }
    py, db = {}, {}
    with c.cursor() as cur:
        for name, (cr, mr) in variants.items():
            cur.execute("truncate stage_conversations, stage_messages")
            copy(cur, cr, mr)
            db[name] = cur.execute("select staging_digest()").fetchone()[0]
            py[name] = staging_digest(cr, mr)
    c.rollback()
    agree = py == db
    distinct = py["title null"] != py["title empty"] and py["content null"] != py["content empty"]
    return agree and distinct, f"python == sql: {agree}, null != empty: {distinct}"


# --- run-level check: the suite never touches databases it did not create ----------------
SENTINEL = "schema_test"
with psycopg.connect(dbname="postgres", autocommit=True) as admin:
    sentinel_existed = admin.execute("select 1 from pg_database where datname = %s", (SENTINEL,)).fetchone()
drop_own_databases()
with psycopg.connect(dbname="postgres", autocommit=True) as admin:
    survived = admin.execute("select 1 from pg_database where datname = %s", (SENTINEL,)).fetchone()
    leftovers = [r[0] for r in admin.execute("select datname from pg_database where datname like %s",
                                             (f"schema_test_{RUN_ID}_%",))]

passed = sum(ok for _, ok in results)
print(f"\n{passed}/{len(results)} passed"
      + (f"; database '{SENTINEL}' {'still exists' if survived else 'MISSING'}" if sentinel_existed else "")
      + (f"; leftover test databases: {leftovers}" if leftovers else "; all test databases dropped"))
sys.exit(0 if passed == len(results) and not leftovers and (survived or not sentinel_existed) else 1)
