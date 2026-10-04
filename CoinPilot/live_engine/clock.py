import datetime as dt
import time


class RealClock:
    def now(self):
        return dt.datetime.now(dt.timezone.utc)

    def sleep(self, seconds):
        time.sleep(max(0.0, seconds))
