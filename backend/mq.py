"""Message broker: RabbitMQ (topic exchange + Dead Letter Exchange) with a local-queue fallback."""
import json
import logging
import queue
import threading
import time

log = logging.getLogger("norsam.mq")
EXCHANGE, QUEUE = "norsam.events", "sms.jobs"
DLX, DLQ, DLQ_KEY = "norsam.dlx", "sms.dlq", "sms.failed"


def declare_topology(ch):
    ch.exchange_declare(EXCHANGE, "topic", durable=True)
    ch.exchange_declare(DLX, "direct", durable=True)
    ch.queue_declare(DLQ, durable=True)
    ch.queue_bind(DLQ, DLX, DLQ_KEY)
    ch.queue_declare(QUEUE, durable=True, arguments={"x-dead-letter-exchange": DLX, "x-dead-letter-routing-key": DLQ_KEY})
    for pattern in ("booking.*", "payment.*", "rental.*", "gps.*"):
        ch.queue_bind(QUEUE, EXCHANGE, pattern)


class LocalBroker:
    mode = "local"

    def __init__(self, handler, on_dead, max_retries=3, sync=False):
        self.handler, self.on_dead, self.max, self.sync = handler, on_dead, max_retries, sync
        self.q = queue.Queue()
        if not sync:
            threading.Thread(target=self._loop, daemon=True, name="local-worker").start()

    def publish(self, routing_key, body):
        item = {"rk": routing_key, "body": body}
        self._process(item) if self.sync else self.q.put(item)

    def _loop(self):
        while True:
            self._process(self.q.get())

    def _process(self, item):
        for attempt in range(1, self.max + 1):
            try:
                self.handler(item["body"])
                return
            except Exception as e:  # noqa
                log.warning("job failed (attempt %s/%s): %s", attempt, self.max, e)
                if attempt == self.max:
                    self.on_dead(item["rk"], item["body"], str(e), attempt)
                elif not self.sync:
                    time.sleep(2 ** attempt * 0.25)


class RabbitBroker:
    mode = "rabbitmq"

    def __init__(self, url):
        import pika
        self.pika, self.params = pika, pika.URLParameters(url)
        conn = pika.BlockingConnection(self.params)  # fail fast if unreachable
        declare_topology(conn.channel())
        conn.close()

    def publish(self, routing_key, body):
        conn = self.pika.BlockingConnection(self.params)
        try:
            ch = conn.channel()
            declare_topology(ch)
            ch.basic_publish(EXCHANGE, routing_key, json.dumps(body),
                             self.pika.BasicProperties(delivery_mode=2, content_type="application/json", headers={"x-retry": 0}))
        finally:
            conn.close()


def make_broker(cfg, handler, on_dead):
    if cfg["BROKER_MODE"] == "sync":
        return LocalBroker(handler, on_dead, cfg["MAX_RETRIES"], sync=True)
    if cfg["RABBITMQ_URL"]:
        try:
            return RabbitBroker(cfg["RABBITMQ_URL"])
        except Exception as e:  # noqa
            log.warning("RabbitMQ unavailable (%s); using local queue", type(e).__name__)
    return LocalBroker(handler, on_dead, cfg["MAX_RETRIES"])


def run_rabbit_consumer(cfg, handler, on_dead):
    """Blocking consumer used by `python -m backend.worker`. Retries up to MAX_RETRIES, then nack -> DLQ."""
    import pika
    conn = pika.BlockingConnection(pika.URLParameters(cfg["RABBITMQ_URL"]))
    ch = conn.channel()
    declare_topology(ch)
    ch.basic_qos(prefetch_count=5)

    def on_message(ch, method, props, raw):
        body = json.loads(raw)
        retry = (props.headers or {}).get("x-retry", 0)
        try:
            handler(body)
            ch.basic_ack(method.delivery_tag)
        except Exception as e:  # noqa
            if retry + 1 < cfg["MAX_RETRIES"]:
                log.warning("job failed (attempt %s): %s", retry + 1, e)
                time.sleep(0.5 * 2 ** retry)
                ch.basic_publish(EXCHANGE, method.routing_key, raw,
                                 pika.BasicProperties(delivery_mode=2, headers={"x-retry": retry + 1}))
                ch.basic_ack(method.delivery_tag)
            else:
                on_dead(method.routing_key, body, str(e), retry + 1)
                ch.basic_nack(method.delivery_tag, requeue=False)  # -> dead-letter exchange -> sms.dlq

    ch.basic_consume(QUEUE, on_message)
    log.info("Worker waiting for messages on %s", QUEUE)
    ch.start_consuming()
