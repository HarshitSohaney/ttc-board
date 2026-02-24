import time


def parse_iso(s):
    # "2026-02-23T14:30:00" -> epoch seconds
    date, t = s.split("T")
    year, month, day = [int(x) for x in date.split("-")]
    hour, minute, second = [int(x) for x in t.split(":")]
    return time.mktime((year, month, day, hour, minute, second, -1, -1, -1))


def format_iso(epoch):
    # epoch seconds -> "2026-02-23T14:30:00"
    t = time.localtime(epoch)
    def pad(n):
        return ("0" + str(n)) if n < 10 else str(n)
    return "{}-{}-{}T{}:{}:{}".format(
        t.tm_year, pad(t.tm_mon), pad(t.tm_mday),
        pad(t.tm_hour), pad(t.tm_min), pad(t.tm_sec)
    )


class Message:
    def __init__(self, msg_id, text, start_time, end_time):
        self.id = msg_id
        self.text = text
        self.start_time = start_time
        self.end_time = end_time

    def to_dict(self):
        return {
            "id": self.id,
            "text": self.text,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "start_iso": format_iso(self.start_time),
            "end_iso": format_iso(self.end_time),
        }


class MessageQueue:
    def __init__(self, path="/messages.json"):
        self.filepath = path
        self.messages = []
        self._next_id = 0
        self.force_message = None

        self._load()

    def _load(self):
        try:
            with open(self.filepath) as f:
                d = json.load(f)

                for m in d["messages"]:
                    self.messages.append(
                        Message(m["id"], m["text"], m["start_time"], m["end_time"])
                    )
                self._next_id = d["next_id"]
        except Exception as e:
            print("[message_q] exception when opening file", e)

    def _save(self):
        try:
            with open(self.filepath, "w") as f:
                json.dump({
                    "messages": [m.to_dict() for m in self.messages],
                    "next_id": self._next_id,
                }, f)
        except Exception as e:
            print("[message_q] exception when writing to file", e)

    """
    given a the new message's start and end - will it ever overlap with
    an existing message!

    returns the message it overlaps with
    """
    def find_overlap(self, start, end):
        for msg in self.messages:
            if start < msg.end_time and end > msg.start_time:
                return {"has_overlap": True, "message": msg}

        return {"has_overlap": False}

    def add(self, text, start_iso, end_iso):
        start = parse_iso(start_iso)
        end = parse_iso(end_iso)

        if end <= start:
            raise ValueError("end must be after start")
        if end <= time.time():
            raise ValueError("message is already in the past")

        overlap = self.find_overlap(start, end)
        if overlap["has_overlap"]:
            return None, overlap["message"].to_dict()

        msg = Message("msg_" + str(self._next_id), text, start, end)
        self._next_id += 1

        # insert sorted by start_time
        i = 0
        while i < len(self.messages) and self.messages[i].start_time < start:
            i += 1
        self.messages.insert(i, msg)

        self._save()
        return msg.to_dict(), None

    def delete(self, msg_id):
        for i, msg in enumerate(self.messages):
            if msg.id == msg_id:
                removed = self.messages.pop(i)
                self._save()
                return removed.to_dict()
        return None

    def get_all(self):
        now = time.time()
        result = []
        for msg in self.messages:
            d = msg.to_dict()
            d["status"] = "active" if msg.start_time <= now else "scheduled"
            result.append(d)
        return result

    def get_active(self, now):
        if self.force_message:
            if now < self.force_message.end_time:
                return self.force_message.to_dict()
            self.force_message = None

        # prune expired messages from the front
        while self.messages and self.messages[0].end_time <= now:
            self.messages.pop(0)
            self._save()

        if self.messages and self.messages[0].start_time <= now:
            return self.messages[0].to_dict()
        return None

    def force(self, text, duration):
        start = time.time()
        end = start + duration

        self.force_message = Message("f", text, start, end)

        return self.force_message.to_dict()