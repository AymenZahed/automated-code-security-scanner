
import worker.main as worker


# --------------------------------------------------
# Fake Redis pipeline for Retry and DLQ tests
# --------------------------------------------------

class FakePipeline:
    def __init__(self):
        self.commands = []

    def xadd(self, stream, data):
        self.commands.append(("xadd", stream, data))
        return self

    def xack(self, stream, group, message_id):
        self.commands.append(("xack", stream, group, message_id))
        return self

    def execute(self):
        return self.commands


class FakeRedis:
    def __init__(self):
        self.pipe = FakePipeline()

    def pipeline(self, transaction=True):
        return self.pipe


# --------------------------------------------------
# Test 1: Retry
# --------------------------------------------------

def test_failed_job_is_retried():
    client = FakeRedis()

    data = {
        "scan_id": "123",
        "object_name": "123.zip",
        "attempts": "0",
    }

    worker.handle_failed_job(
        client,
        "message-1",
        data,
        RuntimeError("Test error"),
    )

    commands = client.pipe.commands

    assert commands[0][0] == "xadd"
    assert commands[0][1] == worker.QUEUE_NAME
    assert commands[0][2]["attempts"] == "1"

    assert commands[1] == (
        "xack",
        worker.QUEUE_NAME,
        worker.GROUP_NAME,
        "message-1",
    )


# --------------------------------------------------
# Test 2: Dead Letter Queue
# --------------------------------------------------

def test_exhausted_job_is_moved_to_dlq(monkeypatch):
    client = FakeRedis()
    marked_scans = []

    monkeypatch.setattr(
        worker,
        "mark_scan_failed",
        lambda scan_id: marked_scans.append(scan_id),
    )

    data = {
        "scan_id": "123",
        "object_name": "123.zip",
        "attempts": str(worker.MAX_RETRIES),
    }

    worker.handle_failed_job(
        client,
        "message-2",
        data,
        RuntimeError("Permanent test error"),
    )

    commands = client.pipe.commands

    assert commands[0][0] == "xadd"
    assert commands[0][1] == worker.DLQ_NAME
    assert commands[0][2]["attempts"] == str(worker.MAX_RETRIES)
    assert commands[0][2]["error"] == "Permanent test error"

    assert commands[1] == (
        "xack",
        worker.QUEUE_NAME,
        worker.GROUP_NAME,
        "message-2",
    )

    assert marked_scans == ["123"]


# --------------------------------------------------
# Fake Redis client for main() tests
# --------------------------------------------------

class StopWorker(BaseException):
    pass


class FakeMainRedis:
    def __init__(self, message):
        self.message = message
        self.claim_calls = []
        self.ack_calls = []
        self.close_called = False
        self.iterations = 0

    def xgroup_create(self, *args, **kwargs):
        pass

    def xautoclaim(self, *args, **kwargs):
        self.claim_calls.append((args, kwargs))
        self.iterations += 1

        if self.iterations == 1:
            return ["0-0", [self.message], []]

        raise StopWorker()

    def xack(self, *args):
        self.ack_calls.append(args)

    def close(self):
        self.close_called = True


# --------------------------------------------------
# Test 3: Recover pending jobs with XAUTOCLAIM
# --------------------------------------------------

def test_main_recovers_pending_job_with_xautoclaim(monkeypatch):
    message = (
        "message-1",
        {"scan_id": "123", "object_name": "123.zip"},
    )

    client = FakeMainRedis(message)
    processed = []

    monkeypatch.setattr(
        worker,
        "get_redis_client",
        lambda: client,
    )

    monkeypatch.setattr(
        worker,
        "process_scan",
        lambda scan_id, object_name: processed.append(
            (scan_id, object_name)
        ),
    )

    try:
        worker.main()
    except StopWorker:
        pass

    assert len(client.claim_calls) == 2

    args, kwargs = client.claim_calls[0]

    assert args == (
        worker.QUEUE_NAME,
        worker.GROUP_NAME,
        worker.CONSUMER_NAME,
    )

    assert kwargs["min_idle_time"] == worker.PENDING_MIN_IDLE_TIME

    assert processed == [("123", "123.zip")]
    assert client.close_called


# --------------------------------------------------
# Test 4: Acknowledge successful jobs
# --------------------------------------------------

def test_main_acknowledges_job_after_success(monkeypatch):
    message = (
        "message-2",
        {"scan_id": "123", "object_name": "123.zip"},
    )

    client = FakeMainRedis(message)

    monkeypatch.setattr(
        worker,
        "get_redis_client",
        lambda: client,
    )

    monkeypatch.setattr(
        worker,
        "process_scan",
        lambda *args: None,
    )

    try:
        worker.main()
    except StopWorker:
        pass

    assert client.ack_calls == [
        (
            worker.QUEUE_NAME,
            worker.GROUP_NAME,
            "message-2",
        )
    ]


# --------------------------------------------------
# Test 5: Failed jobs are handled without direct XACK
# --------------------------------------------------

def test_main_does_not_acknowledge_failed_job_directly(monkeypatch):
    message = (
        "message-3",
        {"scan_id": "123", "object_name": "123.zip"},
    )

    client = FakeMainRedis(message)
    handled = []

    monkeypatch.setattr(
        worker,
        "get_redis_client",
        lambda: client,
    )

    def fail_processing(*args):
        raise RuntimeError("Processing failed")

    monkeypatch.setattr(
        worker,
        "process_scan",
        fail_processing,
    )

    monkeypatch.setattr(
        worker,
        "handle_failed_job",
        lambda *args: handled.append(args),
    )

    try:
        worker.main()
    except StopWorker:
        pass

    assert client.ack_calls == []
    assert len(handled) == 1
    assert handled[0][1] == "message-3"
    assert isinstance(handled[0][3], RuntimeError)
