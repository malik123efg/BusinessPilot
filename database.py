"""SQLite persistence. Every write is scoped to a business and customer."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "business.db"
TZ = ZoneInfo("Asia/Karachi")


def now():
    return datetime.now(TZ)


@contextmanager
def connect(path=DB_PATH):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize(path=DB_PATH):
    with connect(path) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS customers (
          business TEXT, customer TEXT, name TEXT NOT NULL,
          PRIMARY KEY(business, customer));
        CREATE TABLE IF NOT EXISTS bookings (
          id INTEGER PRIMARY KEY AUTOINCREMENT, business TEXT NOT NULL,
          customer TEXT NOT NULL, service TEXT NOT NULL, day TEXT NOT NULL,
          slot TEXT NOT NULL, price INTEGER NOT NULL CHECK(price >= 0),
          status TEXT NOT NULL CHECK(status IN ('Confirmed','Cancelled')),
          FOREIGN KEY(business,customer) REFERENCES customers(business,customer));
        CREATE UNIQUE INDEX IF NOT EXISTS occupied_slot
          ON bookings(business,day,slot) WHERE status='Confirmed';
        CREATE TABLE IF NOT EXISTS messages (
          id INTEGER PRIMARY KEY, business TEXT, customer TEXT,
          role TEXT CHECK(role IN ('user','assistant')), content TEXT, created TEXT);
        CREATE TABLE IF NOT EXISTS logs (
          id INTEGER PRIMARY KEY, business TEXT, customer TEXT,
          action TEXT, result TEXT, created TEXT);
        CREATE TABLE IF NOT EXISTS tickets (
          id INTEGER PRIMARY KEY, business TEXT, customer TEXT,
          reason TEXT, status TEXT DEFAULT 'Open', created TEXT);
        CREATE TABLE IF NOT EXISTS pending (
          business TEXT, customer TEXT, action TEXT, payload TEXT,
          PRIMARY KEY(business,customer));
        """)


def rows(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def register(path, business, customer, name):
    with connect(path) as conn:
        conn.execute("INSERT OR IGNORE INTO customers VALUES (?,?,?)", (business, customer, name))


def save_message(path, business, customer, role, content):
    with connect(path) as conn:
        conn.execute("INSERT INTO messages(business,customer,role,content,created) VALUES (?,?,?,?,?)",
                     (business, customer, role, content, now().isoformat(timespec="seconds")))


def history(path, business, customer, limit=100):
    with connect(path) as conn:
        return rows(conn, """SELECT role,content FROM (SELECT id,role,content FROM messages
                    WHERE business=? AND customer=? ORDER BY id DESC LIMIT ?) ORDER BY id""",
                    (business, customer, limit))


def log(path, business, customer, action, result):
    with connect(path) as conn:
        conn.execute("INSERT INTO logs(business,customer,action,result,created) VALUES (?,?,?,?,?)",
                     (business, customer, action, json.dumps(result, ensure_ascii=False), now().isoformat(timespec="seconds")))


def dashboard(path, business):
    with connect(path) as conn:
        return {
            "customers": rows(conn, "SELECT customer,name FROM customers WHERE business=? ORDER BY name", (business,)),
            "bookings": rows(conn, """SELECT b.id,c.name,b.service,b.day,b.slot,b.price,b.status
                FROM bookings b JOIN customers c ON b.business=c.business AND b.customer=c.customer
                WHERE b.business=? ORDER BY b.day,b.slot,b.id""", (business,)),
            "messages": rows(conn, "SELECT customer,role,content,created FROM messages WHERE business=? ORDER BY id DESC", (business,)),
            "logs": rows(conn, "SELECT customer,action,result,created FROM logs WHERE business=? ORDER BY id DESC", (business,)),
            "tickets": rows(conn, "SELECT id,customer,reason,status,created FROM tickets WHERE business=? ORDER BY id DESC", (business,)),
        }
