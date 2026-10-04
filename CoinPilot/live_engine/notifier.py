"""Telegram from a background thread: a slow or failed send never delays an
order. Failures are logged, never raised. HTML parse error -> resent as plain text."""

import logging
import queue
import re
import threading

import requests

log = logging.getLogger("live.notifier")


class NullNotifier:
    def send(self, text, channel="signals"):
        log.info("[%s] %s", channel, re.sub("<[^>]+>", "", text))

    def flush(self, timeout=5):
        pass


class TelegramNotifier:
    def __init__(self, token, signals_chat_id, alerts_chat_id=None):
        self.url = f"https://api.telegram.org/bot{token}/sendMessage"
        self.chats = {"signals": signals_chat_id, "alerts": alerts_chat_id or signals_chat_id}
        self.q = queue.Queue()
        threading.Thread(target=self._worker, name="telegram", daemon=True).start()

    def send(self, text, channel="signals"):
        self.q.put((self.chats.get(channel), text))

    def _post(self, chat, text, html=True):
        body = {"chat_id": chat, "text": text, "disable_web_page_preview": True}
        if html:
            body["parse_mode"] = "HTML"
        return requests.post(self.url, json=body, timeout=15)

    def _worker(self):
        while True:
            chat, text = self.q.get()
            try:
                r = self._post(chat, text)
                if r.status_code == 400 and "parse" in r.text.lower():
                    r = self._post(chat, re.sub("<[^>]+>", "", text), html=False)
                if not r.ok:
                    log.warning("telegram send failed %s: %s", r.status_code, r.text[:200])
            except Exception as e:
                log.warning("telegram send failed: %s", e)
            finally:
                self.q.task_done()

    def flush(self, timeout=5):
        done = threading.Event()
        threading.Thread(target=lambda: (self.q.join(), done.set()), daemon=True).start()
        done.wait(timeout)


def build_notifier(cfg_path=None):
    from config_files.project_config import TELEGRAM_CONFIG_PATH
    from shared.utils.state_manager import load_json
    c = load_json(cfg_path or TELEGRAM_CONFIG_PATH, {})
    if not c.get("bot_token") or "replace-me" in str(c.get("bot_token")):
        log.warning("telegram_config.json missing -- messages only go to the log")
        return NullNotifier()
    return TelegramNotifier(c["bot_token"], c.get("signals_chat_id"), c.get("alerts_chat_id"))
