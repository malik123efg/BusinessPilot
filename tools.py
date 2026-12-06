"""Business rules and allowlisted tools. The LLM cannot write SQL or confirm actions."""
import json
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path

import database as db

CONFIG = json.loads((Path(__file__).parent / "business_config.json").read_text(encoding="utf-8"))


class BusinessTools:
    def __init__(self, path, business, customer):
        self.path, self.business, self.customer = path, business, customer
        self.config = CONFIG[business]

    def _day(self, day):
        parsed = date.fromisoformat(day)
        if not db.now().date() <= parsed <= db.now().date() + timedelta(days=30):
            raise ValueError("Choose a date from today through the next 30 days.")
        return parsed.isoformat()

    def _slot(self, day, slot):
        day = self._day(day)
        parsed = time.fromisoformat(slot)
        start, end = self.config["hours"]
        if parsed.tzinfo or parsed.minute or parsed.second or parsed.microsecond or not start <= parsed.hour < end:
            raise ValueError("Choose an hourly slot within opening hours (HH:00).")
        slot = parsed.strftime("%H:%M")
        if datetime.combine(date.fromisoformat(day), parsed, db.TZ) <= db.now():
            raise ValueError("This time is in the past.")
        return day, slot

    def get_services(self):
        return {"business": self.config["name"], "services_pkr": self.config["services"],
                "hours": self.config["hours"], "policy": self.config["policy"]}

    def check_availability(self, day):
        day = self._day(day)
        with db.connect(self.path) as conn:
            booked = {r["slot"] for r in conn.execute("SELECT slot FROM bookings WHERE business=? AND day=? AND status='Confirmed'", (self.business,day))}
        available = []
        for hour in range(*self.config["hours"]):
            slot = f"{hour:02}:00"
            if slot not in booked and datetime.combine(date.fromisoformat(day), time(hour), db.TZ) > db.now():
                available.append(slot)
        return {"day": day, "available_slots": available, "timezone": "Asia/Karachi"}

    def get_customer_bookings(self):
        with db.connect(self.path) as conn:
            return {"bookings": db.rows(conn, "SELECT id,service,day,slot,price,status FROM bookings WHERE business=? AND customer=? ORDER BY id DESC", (self.business,self.customer))}

    def _owned(self, conn, booking_id):
        row = conn.execute("SELECT * FROM bookings WHERE id=? AND business=? AND customer=? AND status='Confirmed'", (booking_id,self.business,self.customer)).fetchone()
        if row is None:
            raise ValueError("No active booking with that ID belongs to this customer.")
        return row

    def _stage(self, action, payload):
        with db.connect(self.path) as conn:
            conn.execute("INSERT OR REPLACE INTO pending VALUES (?,?,?,?)", (self.business,self.customer,action,json.dumps(payload)))
        return {"status": "Awaiting customer confirmation", "action": action, **payload}

    def propose_booking(self, service, day, slot):
        if service not in self.config["services"]:
            raise ValueError("Select an exact service from get_services.")
        day, slot = self._slot(day, slot)
        if slot not in self.check_availability(day)["available_slots"]:
            raise ValueError("That slot is unavailable. Check availability for alternatives.")
        return self._stage("book", {"service": service, "day": day, "slot": slot, "price": self.config["services"][service]})

    def propose_reschedule(self, booking_id, day, slot):
        day, slot = self._slot(day, slot)
        with db.connect(self.path) as conn:
            row = self._owned(conn, booking_id)
            self._slot(row["day"], row["slot"])
        if slot not in self.check_availability(day)["available_slots"]:
            raise ValueError("New slot is unavailable (or already your current slot).")
        return self._stage("reschedule", {"booking_id": booking_id, "day": day, "slot": slot})

    def propose_cancel(self, booking_id):
        with db.connect(self.path) as conn:
            row = self._owned(conn, booking_id)
            self._slot(row["day"], row["slot"])
        return self._stage("cancel", {"booking_id": booking_id, "service": row["service"], "day": row["day"], "slot": row["slot"]})

    def escalate_to_human(self, reason):
        reason = reason.strip()[:500]
        if not reason:
            raise ValueError("A reason is required.")
        return self._stage("escalate", {"reason": reason})

    def pending(self):
        with db.connect(self.path) as conn:
            row = conn.execute("SELECT action,payload FROM pending WHERE business=? AND customer=?", (self.business,self.customer)).fetchone()
        return {"action": row["action"], **json.loads(row["payload"])} if row else None

    def discard(self):
        with db.connect(self.path) as conn:
            conn.execute("DELETE FROM pending WHERE business=? AND customer=?", (self.business,self.customer))

    def confirm(self):
        """Only UI confirmation calls this. Revalidate under a database write lock."""
        try:
            with db.connect(self.path) as conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT action,payload FROM pending WHERE business=? AND customer=?", (self.business,self.customer)).fetchone()
                if row is None:
                    return {"error": "No pending action."}
                action, p = row["action"], json.loads(row["payload"])
                if action == "book":
                    self._slot(p["day"], p["slot"])
                    price = self.config["services"][p["service"]]
                    if price != p["price"]:
                        raise ValueError("Price changed; request a fresh quote.")
                    cursor = conn.execute("INSERT INTO bookings(business,customer,service,day,slot,price,status) VALUES (?,?,?,?,?,?,'Confirmed')", (self.business,self.customer,p["service"],p["day"],p["slot"],price))
                    result = {"status": "Confirmed", "booking_id": cursor.lastrowid, **p}
                elif action == "reschedule":
                    existing = self._owned(conn,p["booking_id"])
                    self._slot(existing["day"],existing["slot"])
                    self._slot(p["day"],p["slot"])
                    conn.execute("UPDATE bookings SET day=?,slot=? WHERE id=?", (p["day"],p["slot"],p["booking_id"]))
                    result = {"status": "Rescheduled", **p}
                elif action == "cancel":
                    existing = self._owned(conn,p["booking_id"])
                    self._slot(existing["day"],existing["slot"])
                    conn.execute("UPDATE bookings SET status='Cancelled' WHERE id=?", (p["booking_id"],))
                    result = {"status": "Cancelled", **p}
                elif action == "escalate":
                    cursor = conn.execute("INSERT INTO tickets(business,customer,reason,created) VALUES (?,?,?,?)", (self.business,self.customer,p["reason"],db.now().isoformat(timespec="seconds")))
                    result = {"status": "Ticket recorded", "ticket_id": cursor.lastrowid}
                else:
                    raise ValueError("Unknown pending action.")
                conn.execute("DELETE FROM pending WHERE business=? AND customer=?", (self.business,self.customer))
                # Audit in the same transaction as the confirmed change.
                conn.execute("INSERT INTO logs(business,customer,action,result,created) VALUES (?,?,?,?,?)", (self.business,self.customer,"confirm_"+action,json.dumps(result),db.now().isoformat(timespec="seconds")))
                return result
        except (ValueError, sqlite3.IntegrityError, KeyError):
            # The context manager rolls back, so the old booking stays intact.
            result = {"error": "Action no longer valid or slot taken. Discard and request again."}
            db.log(self.path,self.business,self.customer,"confirmation_rejected",result)
            return result

    def execute(self, name, args):
        allowed = {n: getattr(self,n) for n in TOOL_NAMES}
        try:
            if name not in allowed or not isinstance(args,dict):
                raise ValueError("Unknown tool or invalid arguments.")
            result = allowed[name](**args)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            result = {"error": str(exc)[:200]}
        db.log(self.path,self.business,self.customer,name,result)
        return result


def schema(name, description, props=None):
    props = props or {}
    return {"type":"function","function":{"name":name,"description":description,
            "parameters":{"type":"object","properties":{k:{"type":t,"description":d} for k,(t,d) in props.items()},
                          "required":list(props),"additionalProperties":False}}}

DAY = ("string","Date in YYYY-MM-DD, local Pakistan time")
SLOT = ("string","Time in HH:00, 24-hour format")
ID = ("integer","Actual booking ID from get_customer_bookings")
TOOLS = [
    schema("get_services","Read exact business services, prices and policies"),
    schema("check_availability","Read available hourly slots", {"day":DAY}),
    schema("get_customer_bookings","List current customer's booking records"),
    schema("propose_booking","Stage a booking; never confirms it", {"service":("string","Exact service name"),"day":DAY,"slot":SLOT}),
    schema("propose_reschedule","Stage a change to an owned booking", {"booking_id":ID,"day":DAY,"slot":SLOT}),
    schema("propose_cancel","Stage cancellation of an owned booking", {"booking_id":ID}),
    schema("escalate_to_human","Stage a human support ticket; no notification is sent", {"reason":("string","Short description of request")}),
]
TOOL_NAMES = [t["function"]["name"] for t in TOOLS]
