import argparse

from app.config import Settings
from app.engine import LiveEngine
from app.logging_setup import configure_logging


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=["run", "run-once", "status", "telegram-test"],
    )
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    settings = Settings.from_env()
    configure_logging(settings.log_level, settings.log_file)
    engine = LiveEngine(settings)

    command = "run-once" if args.once else args.command
    if command == "run":
        engine.run_forever()
    elif command == "run-once":
        engine.run_once()
    elif command == "status":
        engine.print_status()
    elif command == "telegram-test":
        engine.send_telegram_test()


if __name__ == "__main__":
    main()
