"""Run:  python -m backend.worker   (consumes RabbitMQ `sms.jobs`)"""
import logging
from .config import Config
from .security import setup_logging
from .mq import run_rabbit_consumer
from .tasks import make_handler, make_dead_handler

if __name__ == "__main__":
    cfg = {k: getattr(Config, k) for k in dir(Config) if k.isupper()}
    setup_logging(cfg["LOG_DIR"])
    if not cfg["RABBITMQ_URL"]:
        raise SystemExit("Set RABBITMQ_URL first (see .env.example)")
    run_rabbit_consumer(cfg, make_handler(cfg), make_dead_handler(cfg))
